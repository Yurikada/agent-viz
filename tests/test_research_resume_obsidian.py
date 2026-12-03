from copy import deepcopy
from hashlib import sha256
import json

import pytest

from agentviz.research_resume import CATALOG_SCHEMA
from agentviz.research_resume_obsidian import export_history, history_projection, verify_history


def _fixed_records():
    rows = {}

    def entry(edition, origin, target, relation):
        resource_id = str(edition) * 32
        document = {"edge": {"from": origin, "to": target, "relation": relation}}
        digest = sha256(json.dumps(document, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        source = {"project": "research", "resource_id": resource_id, "schema": "fixed/v1",
                  "version": 1, "digest": digest}
        rows[resource_id] = {"project": "research", "id": resource_id, "schema": "fixed/v1",
                             "version": 1, "digest": digest, "payload": document}
        return {"edition": edition, "previous_edition": edition - 1 or None,
                "observed_at": f"2025-01-0{edition}T15:00:00+09:00", "summary": "固定要約", "next_condition": "次の判定",
                "facts": [{"kind": "observation", "text": "保存記録", "evidence": ["known"]}],
                "evidence": {"known": {"source": source, "pointer": "/edge/relation", "relationship": {
                    "pointer": "/edge", "from": origin, "to": target, "relation": relation,
                }}}}

    records = [entry(1, "old-evidence", "old-claim", "argues-against"),
               entry(2, "revised-question", "saved-evidence", "related")]
    return {"schema": CATALOG_SCHEMA, "issues": {"DEMO-1": records}}, rows


def test_history_projects_exact_arcs_and_bidirectional_edition_links(tmp_path):
    catalog, rows = _fixed_records()
    reader = lambda project, resource: rows[resource]
    root = tmp_path / "preview"
    receipt = export_history(catalog, "DEMO-1", reader, root)
    assert receipt == verify_history(catalog, "DEMO-1", reader, root)
    assert receipt["editions"] == [1, 2] and receipt["relation_count"] == 2
    assert "[現版 v2](DEMO-1-v2.md)" in (root / "DEMO-1-v1.md").read_text(encoding="utf-8")
    assert "[旧版 v1](DEMO-1-v1.md)" in (root / "DEMO-1-v2.md").read_text(encoding="utf-8")
    assert not (root / ".obsidian").exists()

    index = json.loads((root / "projection.json").read_text(encoding="utf-8"))
    graph = json.loads((root / index["canvas"]).read_text(encoding="utf-8"))
    discourse = json.loads((root / "relations.json").read_text(encoding="utf-8"))["relations"]
    edges = {edge["id"]: edge for edge in graph["edges"]}
    endpoints = {node["id"]: (root / node["file"]).read_text(encoding="utf-8") for node in graph["nodes"]}

    assert set(edges) - set(discourse) == set(index["navigation_edges"])
    assert all("画面リンク" in edges[key]["label"] for key in index["navigation_edges"])
    for row in index["relations"]:
        rendered, stored = edges[row["id"]], discourse[row["id"]]
        assert rendered["label"] == row["edge"]["relation"]
        assert rendered["fromNode"] == stored["source"] and rendered["toNode"] == stored["destination"]
        assert stored["type"] == row["type_id"]
        assert f'agentviz_graph_node: "{row["edge"]["from"]}"' in endpoints[stored["source"]]
        assert f'agentviz_graph_node: "{row["edge"]["to"]}"' in endpoints[stored["destination"]]
    assert history_projection(catalog, "DEMO-1", reader) == history_projection(catalog, "DEMO-1", reader)


def test_readback_rejects_a_reversed_projected_relationship(tmp_path):
    catalog, rows = _fixed_records()
    reader = lambda project, resource: rows[resource]
    root = tmp_path / "preview"
    export_history(catalog, "DEMO-1", reader, root)
    path = root / "relations.json"
    document = json.loads(path.read_text(encoding="utf-8"))
    edge = next(iter(document["relations"].values()))
    edge["source"], edge["destination"] = edge["destination"], edge["source"]
    path.write_text(json.dumps(document), encoding="utf-8")
    with pytest.raises(ValueError, match="relations.json"):
        verify_history(catalog, "DEMO-1", reader, root)


def test_export_leaves_existing_vault_and_existing_target_untouched(tmp_path):
    catalog, rows = _fixed_records()
    reader = lambda project, resource: rows[resource]
    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / ".obsidian").mkdir()
    target = vault / "preview"
    with pytest.raises(ValueError, match="Obsidian Vault"):
        export_history(catalog, "DEMO-1", reader, target)
    assert not target.exists()
    with pytest.raises(ValueError, match="未作成"):
        export_history(catalog, "DEMO-1", reader, tmp_path)


def test_export_does_not_write_when_an_earlier_edition_is_unavailable(tmp_path):
    catalog, rows = _fixed_records()
    rows.pop("1" * 32)
    target = tmp_path / "incomplete"
    with pytest.raises(ValueError, match="旧版"):
        export_history(catalog, "DEMO-1", lambda project, resource: rows[resource], target)
    assert not target.exists()


def test_three_editions_have_only_adjacent_navigation_and_shared_edges_once(tmp_path):
    catalog, rows = _fixed_records()
    editions = catalog["issues"]["DEMO-1"]
    current = deepcopy(editions[-1])
    current.update(edition=3, previous_edition=2, observed_at="2025-01-03T15:00:00+09:00")
    editions.append(current)
    reader = lambda project, resource: rows[resource]
    root = tmp_path / "preview"

    receipt = export_history(catalog, "DEMO-1", reader, root)
    assert receipt["editions"] == [1, 2, 3] and receipt["relation_count"] == 2
    assert "[次版 v2](DEMO-1-v2.md)" in (root / "DEMO-1-v1.md").read_text(encoding="utf-8")
    middle = (root / "DEMO-1-v2.md").read_text(encoding="utf-8")
    assert "[旧版 v1](DEMO-1-v1.md)" in middle and "[現版 v3](DEMO-1-v3.md)" in middle
    assert "[旧版 v2](DEMO-1-v2.md)" in (root / "DEMO-1-v3.md").read_text(encoding="utf-8")
    index = json.loads((root / "projection.json").read_text(encoding="utf-8"))
    graph = json.loads((root / index["canvas"]).read_text(encoding="utf-8"))
    navigation = [(edge["fromNode"], edge["toNode"]) for edge in graph["edges"]
                  if edge["id"] in index["navigation_edges"]]
    assert navigation == [("edition-1", "edition-2"), ("edition-2", "edition-3")]
    repeated = next(row for row in index["relations"] if row["edge"]["relation"] == "related")
    assert [ref["edition"] for ref in repeated["citations"]] == [2, 3]
    assert verify_history(catalog, "DEMO-1", reader, root) == receipt


@pytest.mark.parametrize("opt_in", [False, True])
def test_support_and_challenge_follow_the_declared_direction(tmp_path, opt_in):
    catalog, rows = _fixed_records()
    test_id = "c" * 32
    result = {"comparison": {"sample_count": 9, "difference_count": 2}}
    digest = sha256(json.dumps(result, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    rows[test_id] = {"project": "research", "id": test_id, "schema": "result/v1",
                     "version": 1, "digest": digest, "payload": result}
    pin = {"project": "research", "resource_id": test_id, "schema": "result/v1", "version": 1, "digest": digest}
    editions = catalog["issues"]["DEMO-1"]
    decisions = (("robustness", "supports"), ("uniformity", "challenges"))
    for edition, (claim, relation) in zip(editions, decisions):
        evidence = edition["evidence"]
        item = evidence["known"]
        origin, target = (claim, "step") if opt_in else ("step", claim)
        edge = {"id": f"{claim}--{relation}--step", "from": origin, "to": target, "relation": relation}
        doc = {"edge": edge}
        checksum = sha256(json.dumps(doc, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        rows[item["source"]["resource_id"]].update(digest=checksum, payload=doc)
        item["source"]["digest"] = checksum
        item["relationship"] = {**edge, "pointer": "/edge"}
        if opt_in:
            item["relationship"]["reference_direction"] = "claim_to_evidence"
        evidence["step"] = {"source": pin, "pointer": "/comparison"}
        edition["facts"][0]["evidence"].append("step")

    root = tmp_path / "preview"
    reader = lambda project, resource: rows[resource]
    export_history(catalog, "DEMO-1", reader, root)
    index = json.loads((root / "projection.json").read_text(encoding="utf-8"))
    canvas = json.loads((root / index["canvas"]).read_text(encoding="utf-8"))
    raw_relations = json.loads((root / "relations.json").read_text(encoding="utf-8"))
    relation_types = json.loads((root / "discourse-schema.json").read_text(encoding="utf-8"))["relationTypes"]
    assert [(kind["label"], kind["complement"]) for kind in relation_types] == [
        ("支持する", "支持される"), ("予測を支持しない", "予測が支持されない"),
    ]

    arrows = {edge["id"]: edge for edge in canvas["edges"]}
    notes = {node["id"]: node["file"] for node in canvas["nodes"]}
    for row in index["relations"]:
        arrow = arrows[row["id"]]
        relation = raw_relations["relations"][row["id"]]
        legacy = row["edge"]
        assert arrow["label"] == legacy["relation"]
        original = (arrow["fromNode"], arrow["toNode"])
        assert (relation["source"], relation["destination"]) == (original[::-1] if opt_in else original)
        assert 'agentviz_graph_node: "step"' in (root / notes[relation["source"]]).read_text(encoding="utf-8")
        edition = row["citations"][0]["edition"]
        fixed = editions[edition - 1]["evidence"]["known"]["source"]
        assert row["source"] == {**fixed, "version_verification": "matched"}
        assert row["citations"][0]["related_evidence"][0]["source"]["resource_id"] == test_id
        assert row["citations"][0]["related_evidence"][0]["pointer"] == "/comparison"
        for endpoint, endpoint_id in (("from", arrow["fromNode"]), ("to", arrow["toNode"])):
            note = (root / notes[endpoint_id]).read_text(encoding="utf-8")
            assert f'agentviz_graph_node: "{legacy[endpoint]}"' in note
            fixed_line = next(line.partition(": ")[2] for line in note.splitlines() if line.startswith("agentviz_fixed_edges:"))
            assert json.loads(fixed_line) == [{**legacy, "projection_id": row["id"]}]
            assert f"[v{edition} step](../DEMO-1-v{edition}.md#step)" in note

    row_id = index["relations"][0]["id"]
    rel = raw_relations["relations"][row_id]
    rel["source"], rel["destination"] = rel["destination"], rel["source"]
    (root / "relations.json").write_text(json.dumps(raw_relations), encoding="utf-8")
    with pytest.raises(ValueError, match="relations.json"):
        verify_history(catalog, "DEMO-1", reader, root)


def test_history_refuses_conflicting_conventions_for_one_fixed_edge(tmp_path):
    catalog, rows = _fixed_records()
    original = catalog["issues"]["DEMO-1"][0]
    row = rows["1" * 32]
    row["payload"]["edge"]["relation"] = "supports"
    row["digest"] = sha256(json.dumps(row["payload"], sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    ref = original["evidence"]["known"]
    ref["source"]["digest"] = row["digest"]
    ref["relationship"]["relation"] = "supports"
    revised = deepcopy(original)
    revised.update(edition=2, previous_edition=1)
    revised["evidence"]["known"]["relationship"]["reference_direction"] = "claim_to_evidence"
    catalog["issues"]["DEMO-1"] = [original, revised]
    output = tmp_path / "preview"
    with pytest.raises(ValueError, match="同じ固定関係"):
        export_history(catalog, "DEMO-1", lambda project, resource: rows[resource], output)
    assert not output.exists()
