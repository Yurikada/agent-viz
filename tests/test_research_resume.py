from copy import deepcopy
import hashlib
import json

import pytest

from agentviz.research_resume import CATALOG_SCHEMA, evidence, resume


ISSUE = "DEMO-1"
RESOURCE = "a" * 32
OLD_RESOURCE = "b" * 32


def sha(raw):
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def digest(value):
    return sha(json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False))


def pin(payload, *, id=RESOURCE, version=2, schema="stored-result/v1", document_sha256=None):
    row = {"project": "demo", "id": id, "version": version, "schema": schema,
           "digest": digest(payload), "payload": payload}
    citation = {"project": row["project"], "resource_id": id, "version": version,
                "schema": schema, "digest": row["digest"]}
    if document_sha256:
        citation["document_sha256"] = document_sha256
    return citation, row


@pytest.fixture
def study():
    latest, new_row = pin({"records": [{"x/y~z": "今回の値"}], "edge": {
        "from": "claim", "to": "evidence", "relation": "supports", "label": "支持", "id": "claim--supports--evidence",
    }})
    historical, old_row = pin({"records": [{"x/y~z": "当時の値"}]}, id=OLD_RESOURCE, version=1)
    old = {
        "edition": 1, "previous_edition": None, "observed_at": "2025-01-02T06:00:00Z",
        "summary": "初版", "next_condition": "次の条件",
        "facts": [{"kind": "observation", "text": "保存時の観測", "evidence": ["run"]}],
        "evidence": {"run": {"source": historical, "pointer": "/records/0/x~1y~0z"}},
    }
    new = {
        "edition": 2, "previous_edition": 1, "observed_at": "2025-01-03T15:00:00+09:00",
        "summary": "改訂版", "next_condition": "切り分け用の条件",
        "facts": [{"kind": "inference", "text": "限定した推定", "evidence": ["run", "edge"]},
                  {"kind": "unconfirmed", "text": "未確認", "evidence": []}],
        "evidence": {
            "run": {"source": latest, "pointer": "/records/0/x~1y~0z"},
            "edge": {"source": latest, "pointer": "/edge/label", "relationship": {
                "from": "claim", "to": "evidence", "relation": "supports", "pointer": "/edge",
                "id": "claim--supports--evidence",
            }},
        },
    }
    catalog = {"schema": CATALOG_SCHEMA, "issues": {ISSUE: [new, old]}}
    return catalog, {RESOURCE: new_row, OLD_RESOURCE: old_row}


class Reader:
    def __init__(self, data):
        self.data = data
        self.calls = []

    def __call__(self, project, resource_id):
        self.calls.append((project, resource_id))
        return self.data[resource_id]


@pytest.mark.parametrize("direction", ["forward", "evidence_to_claim", None])
def test_direction_convention_must_be_explicit_opt_in(study, direction):
    catalog, rows = study
    entry = catalog["issues"][ISSUE][0]
    entry["evidence"]["edge"]["relationship"]["reference_direction"] = direction
    reader = Reader(rows)
    assert resume(catalog, ISSUE, reader)["reason"]["code"] == "invalid_catalog"
    assert reader.calls == []


def test_resume_shares_one_verified_source_without_writing(study):
    catalog, rows = study
    original = deepcopy((catalog, rows))
    reader = Reader(rows)
    answer = resume(catalog, ISSUE, reader)

    assert answer["status"] == "ok"
    assert answer["edition"] == 2 and answer["previous_edition"] == 1
    assert [x["edition"] for x in answer["editions"]] == [1, 2]
    assert [x["status"] for x in answer["facts"]] == ["verified", "unconfirmed"]
    assert "value" not in answer["evidence"]["run"]
    assert answer["evidence"]["edge"]["relationship"]["from"] == "claim"
    assert answer["evidence"]["edge"]["relationship"]["id"] == "claim--supports--evidence"
    assert reader.calls == [("demo", RESOURCE)]
    answer["facts"][0]["evidence"].clear()
    assert (catalog, rows) == original


def test_old_editions_are_exact_and_never_fall_back(study):
    catalog, rows = study
    reader = Reader(rows)
    old = evidence(catalog, ISSUE, "run", reader, edition=1)
    assert old["value"] == "当時の値"
    assert [fact["kind"] for fact in old["related_facts"]] == ["observation"]
    assert old["source"]["resource_id"] == OLD_RESOURCE
    assert old["source"]["version_verification"] == "matched"
    assert evidence(catalog, ISSUE, "edge", reader, edition=1)["reason"]["code"] == "evidence_unavailable"
    assert evidence(catalog, ISSUE, "run", reader, edition=3)["reason"]["code"] == "edition_unavailable"
    assert reader.calls == [("demo", OLD_RESOURCE)]


def test_duplicate_edition_is_held_before_any_read(study):
    catalog, rows = study
    catalog["issues"][ISSUE].append(deepcopy(catalog["issues"][ISSUE][0]))
    reader = Reader(rows)
    assert resume(catalog, ISSUE, reader)["reason"]["code"] == "ambiguous_edition"
    assert not reader.calls


def test_candidate_route_can_reference_evidence_in_the_same_edition(study):
    catalog, rows = study
    entry = catalog["issues"][ISSUE][0]
    entry["candidate_route"] = {"evidence_key": "run", "start": "current_state", "id": "current-evidence"}
    assert resume(catalog, ISSUE, Reader(rows))["status"] == "ok"
    entry["candidate_route"]["evidence_key"] = "unknown"
    assert resume(catalog, ISSUE, Reader(rows))["reason"]["code"] == "invalid_catalog"


def test_missing_source_cannot_be_replaced_by_old_source(study):
    catalog, rows = study
    reader = Reader({OLD_RESOURCE: rows[OLD_RESOURCE]})
    answer = resume(catalog, ISSUE, reader)
    assert answer["status"] == "held" and answer["edition"] == 2
    assert answer["facts"][0]["status"] == "held"
    assert answer["facts"][1]["status"] == "unconfirmed"
    assert answer["evidence"]["run"]["reason"]["code"] == "source_unavailable"
    assert reader.calls == [("demo", RESOURCE)]


def test_pinned_source_payload_and_version_are_checked_separately(study):
    catalog, rows = study
    row = rows[RESOURCE]
    row["version"] = 3
    assert evidence(catalog, ISSUE, "run", Reader(rows))["reason"]["code"] == "source_version_mismatch"
    del row["version"]
    assert evidence(catalog, ISSUE, "run", Reader(rows))["source"]["version_verification"] == "immutable_id_digest_only"
    row["payload"]["records"][0]["x/y~z"] = "Modified without changing the stored digest"
    assert evidence(catalog, ISSUE, "run", Reader(rows))["reason"]["code"] == "source_mismatch"


def test_missing_and_malformed_pointer_hold_exact_locator(study):
    catalog, rows = study
    item = catalog["issues"][ISSUE][0]["evidence"]["run"]
    item["pointer"] = "/records/00/x~1y~0z"
    reader = Reader(rows)
    assert evidence(catalog, ISSUE, "run", reader)["reason"]["code"] == "pointer_missing"
    item["pointer"] = "/records/0/x~2y"
    assert evidence(catalog, ISSUE, "run", reader)["reason"]["code"] == "invalid_catalog"
    assert reader.calls == [("demo", RESOURCE)]


def test_opposite_relationship_is_held_without_hiding_independent_evidence(study):
    catalog, rows = study
    relation = catalog["issues"][ISSUE][0]["evidence"]["edge"]["relationship"]
    relation["from"], relation["to"] = relation["to"], relation["from"]
    reader = Reader(rows)
    answer = resume(catalog, ISSUE, reader)
    assert answer["status"] == "held"
    assert answer["evidence"]["run"]["status"] == "ok"
    assert answer["evidence"]["edge"]["reason"]["code"] == "relationship_mismatch"
    assert "value" not in evidence(catalog, ISSUE, "edge", reader)


def test_replaced_edge_id_is_held_even_with_the_same_type_and_endpoints(study):
    catalog, rows = study
    edge = catalog["issues"][ISSUE][0]["evidence"]["edge"]["relationship"]
    edge["id"] = "different-edge"
    result = evidence(catalog, ISSUE, "edge", Reader(rows))
    assert result["status"] == "held"
    assert result["reason"]["code"] == "relationship_mismatch"


def test_envelope_uses_exact_utf8_document_and_rejects_duplicate_keys(study):
    catalog, rows = study
    item = catalog["issues"][ISSUE][0]["evidence"]["run"]
    for raw, expected in (("{\"note\": \"日本語\"}\n", "ok"), ("{\"note\":2,\"note\":3}", "held")):
        doc_sha = sha(raw)
        citation, row = pin({"document_json": raw, "document_sha256": doc_sha}, document_sha256=doc_sha)
        rows[RESOURCE] = row
        item.update(source=citation, pointer="/note")
        result = evidence(catalog, ISSUE, "run", Reader(rows))
        assert result["status"] == expected
    item["source"]["document_sha256"] = "0" * 64
    assert evidence(catalog, ISSUE, "run", Reader(rows))["reason"]["code"] == "document_mismatch"
