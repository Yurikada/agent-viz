"""Read a pinned research proposal and navigate to experiment candidates."""

from __future__ import annotations

import hashlib
import json
import re


SCHEMA = "research-candidate-routes-proposal/v1"
PILOT_STATUS = "isolated_navigation_pilot"
RESOURCE_ID = re.compile(r"[0-9a-f]{32}")
DIGEST = re.compile(r"[0-9a-f]{64}")
STABLE_ID = re.compile(r"[a-z0-9][a-z0-9_-]{0,119}")
START_TYPES = {"current_state": "observation", "idea": "idea", "goal": "goal"}
NODE_STATUSES = {
    "observation": {"observed"},
    "idea": {"proposed"},
    "goal": {"open"},
    "gate": {"open", "passed", "blocked"},
}
EDGE_SPECS = {
    "motivates": {("observation", "candidate"), ("idea", "candidate")},
    "requires": {("goal", "gate"), ("candidate", "gate")},
    "test_with": {("gate", "candidate")},
}


def _require(valid, message):
    if not valid:
        raise ValueError(message)


def _object(value, name):
    _require(isinstance(value, dict), f"{name}はJSONオブジェクトで指定してください")
    return value


def _strings(record, fields, name):
    for field in fields:
        value = record.get(field)
        _require(isinstance(value, str) and value.strip(), f"{name}.{field}を指定してください")


def _stable_ids(mapping, name):
    for key in mapping:
        _require(isinstance(key, str) and STABLE_ID.fullmatch(key), f"{name}のIDが不正です: {key}")


def _pin(reference, name):
    _require(isinstance(reference.get("id"), str) and RESOURCE_ID.fullmatch(reference["id"]),
             f"{name}の資料IDが不正です")
    version = reference.get("version")
    _require(type(version) is int and version >= 1, f"{name}の資料の版が不正です")
    _require(isinstance(reference.get("digest"), str) and DIGEST.fullmatch(reference["digest"]),
             f"{name}のハッシュが不正です")


class CandidateRoutes:
    """Validate the route vocabulary and expose proposals through typed paths."""

    def __init__(self, resource, *, version, digest):
        resource = _object(resource, "資料")
        _require(resource.get("schema") == SCHEMA, "研究候補の資料スキーマが一致しません")
        _pin(resource, "固定資料")
        _require(type(version) is int and version >= 1 and resource["version"] == version,
                 "資料の版が指定と一致しません")
        _require(isinstance(digest, str) and DIGEST.fullmatch(digest) and resource["digest"] == digest,
                 "資料のハッシュが指定と一致しません")
        payload = _object(resource.get("payload"), "payload")
        raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, allow_nan=False).encode("utf-8")
        _require(hashlib.sha256(raw).hexdigest() == digest, "固定資料の内容がハッシュと一致しません")
        _require(type(payload.get("schema_version")) is int and payload["schema_version"] == 1,
                 "研究候補のデータ版が一致しません")
        _require(payload.get("status") == PILOT_STATUS, "研究候補の運用状態が一致しません")
        self.source = {key: resource[key] for key in ("id", "version", "digest", "schema")}
        self.entries = _object(payload.get("entrypoints"), "entrypoints")
        self.references = _object(payload.get("references"), "references")
        self.nodes = _object(payload.get("nodes"), "nodes")
        self.registry = _object(payload.get("candidates"), "candidates")
        self.criteria = payload.get("comparison_criteria", [])
        _require(isinstance(self.criteria, list) and
                 all(isinstance(item, str) and item.strip() for item in self.criteria),
                 "comparison_criteriaは空欄のない文字列の配列で指定してください")
        _require(set(self.entries) == set(START_TYPES), "3種類の入口を指定してください")
        for kind, entry in self.entries.items():
            _strings(_object(entry, kind), ("label", "question", "action", "expected_input"), kind)
        for field, mapping in (("references", self.references), ("nodes", self.nodes), ("candidates", self.registry)):
            _stable_ids(mapping, field)
        _require(not (self.nodes.keys() & self.registry.keys()), "ノードと実験候補のIDが重複しています")
        for key, ref in self.references.items():
            ref = _object(ref, key)
            _pin(ref, key)
            _strings(ref, ("schema", "project"), key)
        for key, node in self.nodes.items():
            node = _object(node, key)
            _strings(node, ("kind", "title", "detail", "study", "status"), key)
            _require(isinstance(node.get("research_record"), str), f"{key}.research_recordは文字列で指定してください")
            _require(node["kind"] in NODE_STATUSES and node["status"] in NODE_STATUSES[node["kind"]],
                     f"ノードの型と状態が一致しません: {key}")
            self._check_references(key, node)
        for key, candidate in self.registry.items():
            candidate = _object(candidate, key)
            _strings(candidate, ("title", "study", "status", "test", "decision_rule", "cost_status", "linear_issue"), key)
            _require(candidate["status"] == "proposed" and candidate["cost_status"] == "unestimated",
                     f"実験候補の状態が一致しません: {key}")
            self._check_references(key, candidate)
        self.edges = self._validate_edges(payload.get("edges"))

    def _check_references(self, key, item):
        refs = item.get("reference_ids")
        _require(isinstance(refs, list) and all(isinstance(ref, str) for ref in refs),
                 f"参照資料を配列で指定してください: {key}")
        _require(len(set(refs)) == len(refs) and set(refs) <= self.references.keys(),
                 f"参照資料が未登録、または重複しています: {key}")

    def _kind(self, key):
        return self.nodes[key]["kind"] if key in self.nodes else "candidate"

    def _validate_edges(self, edges):
        _require(isinstance(edges, list), "研究関係を配列で指定してください")
        targets = self.nodes | self.registry
        keys = set()
        for item in edges:
            item = _object(item, "edge")
            _strings(item, ("from", "to", "type"), "edge")
            left, right, relation = (item[field] for field in ("from", "to", "type"))
            _require(left in targets and right in targets and left != right,
                     f"研究関係の端点が不正です: {left} → {right}")
            _require(relation in EDGE_SPECS and (self._kind(left), self._kind(right)) in EDGE_SPECS[relation],
                     f"研究関係の型と方向が一致しません: {left} → {right}")
            _require(targets[left]["study"] == targets[right]["study"], f"研究の範囲が一致しません: {left} → {right}")
            edge = (left, right, relation)
            _require(edge not in keys, f"研究関係が重複しています: {left} → {right}")
            keys.add(edge)
        return tuple(sorted(keys))

    def _target_ids(self, source, relation):
        return [dest for left, dest, kind in self.edges if left == source and kind == relation]

    def _starts(self, perspective, node_id=None):
        _require(perspective in START_TYPES, f"研究候補の入口が不正です: {perspective}")
        node_ids = sorted(key for key, node in self.nodes.items() if node["kind"] == START_TYPES[perspective])
        if node_id is None:
            return node_ids
        _require(node_id in node_ids, f"指定した入口から使える起点が見つかりません: {node_id}")
        return [node_id]

    def _paths(self, perspective, node_id=None, *, include_passed=False):
        paths = []
        for start in self._starts(perspective, node_id):
            if perspective == "goal":
                for gate in self._target_ids(start, "requires"):
                    if include_passed or self.nodes[gate]["status"] != "passed":
                        paths.extend((start, gate, key) for key in self._target_ids(gate, "test_with"))
            else:
                paths.extend((start, key) for key in self._target_ids(start, "motivates"))
        return paths

    def _node(self, key):
        return {**self.nodes[key], "id": key}

    def _ret(self, **values):
        return {"source": self.source, "status": PILOT_STATUS, "comparison_criteria": self.criteria,
                **values, "execution_authorized": False}

    def _candidate(self, key, route_paths):
        requirements = [self._node(gate) for gate in self._target_ids(key, "requires")]
        entry_routes = {}
        refs = set(self.registry[key]["reference_ids"])
        for perspective, paths in route_paths.items():
            entries = []
            for path in paths:
                nodes = [self._node(node_id) for node_id in path[:-1]]
                for node in nodes:
                    refs.update(node["reference_ids"])
                entry = {"nodes": nodes}
                if perspective == "goal":
                    entry["gate_open"] = nodes[-1]["status"] != "passed"
                entries.append(entry)
            if entries:
                entry_routes[perspective] = entries
        for gate in requirements:
            refs.update(gate["reference_ids"])
        return {**self.registry[key], "id": key, "routes": entry_routes,
                "prerequisites": requirements,
                "unmet_prerequisite_ids": [gate["id"] for gate in requirements if gate["status"] != "passed"],
                "references": {alias: self.references[alias] for alias in sorted(refs)}}

    def actions(self):
        entries = [{**self.entries[perspective], "start": perspective,
                    "available_starts": [self._node(key) for key in self._starts(perspective)],
                    "command": "candidates"} for perspective in START_TYPES]
        return self._ret(entrypoints=entries, candidate_detail_action={
            "command": "explain", "action": "候補の両方の経路と未成立の前提を確認する",
            "expected_input": "実験候補のID"})

    def candidates(self, perspective, node_id=None):
        paths_by_candidate = {}
        for path in self._paths(perspective, node_id):
            paths_by_candidate.setdefault(path[-1], []).append(path)
        starts = self._starts(perspective, node_id)
        unlinked_starts, unlinked_gates = [], []
        if perspective == "goal":
            for goal in starts:
                for gate in self._target_ids(goal, "requires"):
                    if self.nodes[gate]["status"] != "passed" and not self._target_ids(gate, "test_with"):
                        unlinked_gates.append({"goal": self._node(goal), "gate": self._node(gate),
                                               "next_action": {
                                                   "action": "この未成立の条件を確かめる実験案を下書きする",
                                                   "expected_input": "未成立の条件・比較する条件・判定に使う観測量",
                                               }})
        else:
            for start in starts:
                if not self._target_ids(start, "motivates"):
                    unlinked_starts.append({"start": self._node(start), "next_action": {
                        "action": "この起点を確かめる実験案を下書きする",
                        "expected_input": "確かめたい問い・基準ケース・識別できる観測量",
                    }})
        return self._ret(start=perspective, start_id=node_id,
                         candidates=[self._candidate(key, {perspective: paths_by_candidate[key]})
                                     for key in sorted(paths_by_candidate)],
                         unlinked_starts=unlinked_starts, unlinked_goal_gates=unlinked_gates)

    def explain(self, key):
        _require(key in self.registry, f"実験候補が見つかりません: {key}")
        paths = {perspective: [path for path in self._paths(perspective, include_passed=True) if path[-1] == key]
                 for perspective in START_TYPES}
        return self._ret(candidate=self._candidate(key, paths))
