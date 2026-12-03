"""Project a verified resume history into an isolated Obsidian-compatible folder."""

from hashlib import sha256
import json
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from .research_resume import CLAIM_TO_EVIDENCE, resume


_NAMESPACE = uuid5(NAMESPACE_URL, "urn:agentviz:research-resume:obsidian:v1")
_NODE_TYPE = "node_agentviz_resume_endpoint"
_REFERENCE_RELATIONS = {
    "supports": ("支持する", "支持される"),
    "challenges": ("予測を支持しない", "予測が支持されない"),
}


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n"


def _uuid(*values):
    return str(uuid5(_NAMESPACE, _json(values)))


def _frontmatter(fields):
    body = "\n".join(f"{key}: {json.dumps(value, ensure_ascii=False)}" for key, value in fields.items())
    return f"---\n{body}\n---\n\n"


def _edition_note(issue, edition):
    return f"{issue}-v{edition}.md"


def _collection(catalog, issue, reader):
    current = resume(catalog, issue, reader)
    if current["status"] != "ok":
        raise ValueError(f"現版の根拠を確認できません: {current['reason']['code']}")
    records = [current]
    while (previous := records[-1]["previous_edition"]) is not None:
        old = resume(catalog, issue, reader, edition=previous)
        if old["status"] != "ok" or old["edition"] != previous:
            detail = old.get("reason", {}).get("code", "edition_mismatch")
            raise ValueError(f"旧版 v{previous} の根拠を確認できません: {detail}")
        if old["catalog_digest"] != current["catalog_digest"]:
            raise ValueError("読取り中に再開カタログの内容が変わりました")
        records.append(old)
    return list(reversed(records))


def _pin_text(source, pointer):
    lines = [
        f"プロジェクト `{source['project']}` · 資料ID `{source['resource_id']}` · v{source['version']}",
        f"版の照合 `{source['version_verification']}` · スキーマ `{source['schema']}`",
        f"資料SHA-256 `{source['digest']}`",
    ]
    if pointer:
        lines[-1] += f" · JSON Pointer `{pointer}`"
    if "document_sha256" in source:
        lines.append(f"固定文書SHA-256 `{source['document_sha256']}`")
    return "\n\n".join(lines)


def _edition_markdown(issue, record, *, previous=None, following=None, current):
    heading = f"# {issue} 研究再開 v{record['edition']}"
    links = []
    if previous is not None:
        links.append(f"[旧版 v{previous}]({_edition_note(issue, previous)})")
    if following is not None:
        label = "現版" if following == current else "次版"
        links.append(f"[{label} v{following}]({_edition_note(issue, following)})")
    tags = {"observation": "観測", "inference": "推定", "decision": "判断", "unconfirmed": "未判定"}
    facts = [f"- **{tags[fact['kind']]}**　{fact['text']}" +
             ("（" + "、".join(f"[{key}](#{key})" for key in fact["evidence"]) + "）" if fact["evidence"] else "")
             for fact in record["facts"]]
    evidence = []
    for key, ref in sorted(record["evidence"].items()):
        evidence.extend((f"### {key}", _pin_text(ref["source"], ref["pointer"])))
        edge = ref.get("relationship")
        if edge:
            evidence.append(f"関係 `{edge['from']}` → `{edge['to']}` · 種類 `{edge['relation']}` · 辺の箇所 `{edge['pointer']}`")
    sections = [heading, " · ".join(links), f"観測時刻 {record['observed_at']}", record["summary"],
                "## 記録", "\n".join(facts), "## 判断を更新する条件", record["next_condition"],
                "## 固定した根拠", *evidence]
    return "\n\n".join(part for part in sections if part) + "\n"


def _relation_rows(records):
    rows = {}
    for record in records:
        for key, evidence in sorted(record["evidence"].items()):
            edge = evidence.get("relationship")
            if not edge:
                continue
            source = evidence["source"]
            anchor = (source["project"], source["resource_id"], source["digest"])
            relation_id = _uuid("edge", *anchor, edge["pointer"], edge["from"], edge["to"], edge["relation"])
            row = rows.setdefault(relation_id, {
                "id": relation_id, "source": source, "edge": edge, "citations": [],
                "source_node": _uuid("node", *anchor, edge["from"]),
                "destination_node": _uuid("node", *anchor, edge["to"]),
                "type_id": "relation_resume_" + _uuid("type", edge["relation"]).replace("-", ""),
            })
            if row["edge"].get("reference_direction") != edge.get("reference_direction"):
                raise ValueError("同じ固定関係に異なる方向規約が指定されています")
            related = {other for fact in record["facts"] if key in fact["evidence"] for other in fact["evidence"] if other != key}
            row["citations"].append({
                "edition": record["edition"], "evidence_key": key, "pointer": evidence["pointer"],
                "related_evidence": [{"key": other, "source": record["evidence"][other]["source"],
                                      "pointer": record["evidence"][other]["pointer"]} for other in sorted(related)],
            })
    for row in rows.values():
        kind = row["edge"]["relation"]
        labels = _REFERENCE_RELATIONS.get(kind, (kind, f"{kind}（逆参照）"))
        reverse = row["edge"].get("reference_direction") == CLAIM_TO_EVIDENCE
        if reverse:
            origin, target = row["destination_node"], row["source_node"]
        else:
            origin, target = row["source_node"], row["destination_node"]
        row["discourse"] = {"source": origin, "destination": target, "label": labels[0], "complement": labels[1],
                            "direction": "reverse-reference" if reverse else "same"}
    return list(rows.values())


def _canvas_node(identifier, file, x, y, *, width=360, height=240):
    return {"id": identifier, "type": "file", "file": file, "x": x, "y": y, "width": width, "height": height}


def _canvas_arrow(identifier, origin, target, label):
    return {"id": identifier, "fromNode": origin, "fromSide": "right", "fromEnd": "none",
            "toNode": target, "toSide": "left", "toEnd": "arrow", "label": label}


def _discourse_projection(issue, rows):
    notes, endpoints, instances, relations, types = {}, {}, {}, {}, {}
    for row in rows:
        edge, source = row["edge"], row["source"]
        for endpoint, node in ((edge["from"], row["source_node"]), (edge["to"], row["destination_node"])):
            item = endpoints.setdefault(node, {"endpoint": endpoint, "source": source, "rows": {}})
            item["rows"][row["id"]] = row
        relation_id, type_id = row["id"], row["type_id"]
        semantic = row["discourse"]
        relations[relation_id] = {"id": relation_id, "type": type_id, "source": semantic["source"],
                                  "destination": semantic["destination"], "created": 0}
        types.setdefault(type_id, {"id": type_id, "label": semantic["label"], "complement": semantic["complement"]})
    for node, item in endpoints.items():
        path = f"Discourse/Endpoint-{node}.md"
        source, endpoint = item["source"], item["endpoint"]
        fields = {"nodeInstanceId": node, "nodeTypeId": _NODE_TYPE, "agentviz_issue": issue,
                  "agentviz_graph_node": endpoint, "agentviz_resource_id": source["resource_id"],
                  "agentviz_resource_digest": source["digest"], "agentviz_resource_version": source["version"],
                  "agentviz_version_verification": source["version_verification"],
                  "agentviz_edge_pointers": [row["edge"]["pointer"] for row in item["rows"].values()],
                  "agentviz_fixed_edges": [{**row["edge"], "projection_id": row["id"]} for row in item["rows"].values()]}
        if "document_sha256" in source:
            fields["agentviz_document_sha256"] = source["document_sha256"]
        links = []
        for row in item["rows"].values():
            edge = row["edge"]
            citations = ", ".join(f"[v{ref['edition']} {ref['evidence_key']}](../{_edition_note(issue, ref['edition'])}#{ref['evidence_key']})"
                                  for ref in row["citations"])
            semantic = row["discourse"]
            label = semantic["label"] if node == semantic["source"] else semantic["complement"]
            line = (f"- `{edge['from']}` → `{edge['to']}` · `{edge['relation']}` · `{edge['pointer']}` · {citations}\n"
                    f"  Discourseのこの端点では「{label}」")
            others = [f"[v{ref['edition']} {other['key']}](../{_edition_note(issue, ref['edition'])}#{other['key']})"
                      for ref in row["citations"] for other in ref["related_evidence"]]
            if others:
                line += "\n  同じ記録が参照する根拠 " + "、".join(dict.fromkeys(others))
            links.append(line)
        notes[path] = (_frontmatter(fields) + f"# 研究関係の端点 {endpoint}\n\n" + _pin_text(source, "") +
                       "\n\n## 固定関係\n\n" + "\n".join(links) + "\n")
        instances[node] = path
    schema = {
        "nodeTypes": [{"id": _NODE_TYPE, "name": "Research endpoint", "format": "Endpoint-{content}"}],
        "relationTypes": list(types.values()),
        "discourseRelations": [{"id": "rel3_" + definition["id"], "sourceId": _NODE_TYPE,
                                "destinationId": _NODE_TYPE, "relationshipTypeId": definition["id"]}
                               for definition in types.values()],
        "syncModeEnabled": False, "webPublishingEnabled": False,
    }
    notes.update({"relations.json": _json({"version": 1, "lastModified": 0, "relations": relations}),
                  "discourse-schema.json": _json(schema)})
    return notes, instances


def history_projection(catalog, issue, reader):
    """Build deterministic texts for the current edition and its explicit ancestry."""
    records = _collection(catalog, issue, reader)
    editions = [record["edition"] for record in records]
    current = records[-1]
    current_no = current["edition"]
    rows = _relation_rows(records)
    files, instances = _discourse_projection(issue, rows)
    paths = [_edition_note(issue, number) for number in editions]
    for index, (record, path) in enumerate(zip(records, paths)):
        following = editions[index + 1] if index + 1 < len(editions) else None
        files[path] = _edition_markdown(issue, record, previous=record["previous_edition"],
                                        following=following, current=current_no)

    canvas_nodes = [_canvas_node(f"edition-{number}", path, index * 680, 0, width=520, height=330)
                    for index, (number, path) in enumerate(zip(editions, paths))]
    canvas_nodes.extend(_canvas_node(node, path, (index % 3) * 450, 490 + (index // 3) * 310)
                        for index, (node, path) in enumerate(instances.items()))
    canvas_edges = [_canvas_arrow(_uuid("navigation", issue, old, new), f"edition-{old}", f"edition-{new}",
                                  "版の移動（画面リンク）") for old, new in zip(editions, editions[1:])]
    navigation_ids = [edge["id"] for edge in canvas_edges]
    canvas_edges.extend(_canvas_arrow(row["id"], row["source_node"], row["destination_node"], row["edge"]["relation"])
                        for row in rows)
    canvas_file = f"{issue}-history.canvas"
    files[canvas_file] = _json({"nodes": canvas_nodes, "edges": canvas_edges})
    index = {
        "schema": "agentviz-research-resume-obsidian/v1", "issue": issue,
        "catalog_digest": current["catalog_digest"],
        "editions": [{"edition": record["edition"], "observed_at": record["observed_at"],
                      "edition_digest": record["edition_digest"], "note": path,
                      "evidence": record["evidence"]} for record, path in zip(records, paths)],
        "relations": rows, "canvas": canvas_file, "navigation_edges": navigation_ids,
    }
    files["projection.json"] = _json(index)
    edition_links = [f"[{'現版 ' if number == current_no else '旧版 '}v{number}]({path})" for number, path in zip(editions, paths)]
    files["README.md"] = (
        f"# {issue} 研究再開の隔離表示\n\n"
        + " · ".join(edition_links + [f"[履歴Canvas]({canvas_file})"]) + "\n\n"
        "`projection.json` に固定版と関係の照合先があります。Canvasの「版の移動」は画面の移動です。"
        "Canvasの研究関係は固定資料の参照方向を表示します。Discourseでは明示された主張→根拠の参照だけを反転します。"
        "`projection.json` と端点ノートに固定資料の元の端点・種類を保持します。\n\n"
        "`discourse-schema.json` と `Discourse` は型設定を確認するための投影です。"
        "プラグイン設定の取込み、同期、実機の表示確認はこの出力操作の範囲外です。\n"
    )
    return files


def _verify_files(files, destination):
    pins = {}
    for relative, text in sorted(files.items()):
        path = (destination / relative).resolve()
        if path != destination / relative or not path.is_file():
            raise ValueError(f"投影ファイルが欠損または別の場所を参照しています: {relative}")
        data = path.read_bytes()
        if data != text.encode("utf-8"):
            raise ValueError(f"投影ファイルの内容が固定資料と一致しません: {relative}")
        pins[relative] = {"sha256": sha256(data).hexdigest(), "bytes": len(data)}
    index = json.loads(files["projection.json"])
    return {"status": "verified", "destination": str(destination), "issue": index["issue"],
            "editions": [row["edition"] for row in index["editions"]],
            "relation_count": len(index["relations"]), "files": pins}


def verify_history(catalog, issue, reader, destination):
    """Verify a projection's exact file bytes against its selected fixed editions."""
    return _verify_files(history_projection(catalog, issue, reader), Path(destination).resolve())


def _new_destination(destination):
    requested = Path(destination).absolute()
    root = requested.resolve()
    if requested.is_symlink() or root.exists() or not root.parent.is_dir():
        raise ValueError("既存の親フォルダー内で未作成の投影先を指定してください")
    if any(any(ancestor.glob(".obsidian*")) for ancestor in root.parents):
        raise ValueError("既存のObsidian Vaultの外に投影先を指定してください")
    return root


def export_history(catalog, issue, reader, destination):
    """Write a new isolated projection and return a verified file receipt."""
    root = _new_destination(destination)
    files = history_projection(catalog, issue, reader)
    root.mkdir(exist_ok=False)
    # Write the index last. An interrupted export has no completed projection index.
    for relative in sorted(files, key=lambda name: (name == "projection.json", name)):
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as stream:
            stream.write(files[relative].encode("utf-8"))
    return _verify_files(files, root)
