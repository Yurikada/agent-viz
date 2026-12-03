import hashlib
import json
import sqlite3

import pytest

from agentviz.research_resume import evidence
from agentviz.research_resume_io import ResourceReader, canonical, parse_edition


def test_archive_digest_does_not_self_attest_resource_version(tmp_path):
    body = {"details": "archive marker"}
    encoded = canonical(body)
    envelope = {
        "schema": "research-reference-envelope/v1",
        "document_json": encoded,
        "document_sha256": hashlib.sha256(encoded.encode("utf-8")).hexdigest(),
    }
    path = tmp_path / "archive.json"
    path.write_text(json.dumps(envelope), encoding="utf-8")
    source = {
        "project": "agentviz", "resource_id": "a" * 32, "schema": envelope["schema"],
        "digest": hashlib.sha256(canonical(envelope).encode("utf-8")).hexdigest(),
        "version": 3, "document_sha256": envelope["document_sha256"], "archive_path": path.name,
        "archive_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
    }
    entry = {"edition": 1, "observed_at": "2025-01-03T15:15:00+09:00",
             "summary": "summary", "next_condition": "next", "facts": [],
             "evidence": {"archive": {"source": source, "pointer": "/details"}}}
    catalog = {"schema": "agentviz-research-resume-catalog/v1", "issues": {"DEMO-1": [entry]}}
    from_archive = ResourceReader(catalog, archive=tmp_path)
    resource = from_archive(source["project"], source["resource_id"])
    assert "version" not in resource
    direct = evidence(catalog, "DEMO-1", "archive", from_archive, edition=1)
    assert direct["status"] == "ok"
    assert direct["source"]["version_verification"] == "immutable_id_digest_only"
    assert direct["value"] == "archive marker"

    copy_dir = tmp_path / "fixed"
    copy_dir.mkdir()
    (copy_dir / f"{source['resource_id']}.json").write_text(
        json.dumps({**resource, "version": 3, "resource_version": 3}), encoding="utf-8",
    )
    from_copy = ResourceReader(catalog, fixed_dir=copy_dir)
    copied = evidence(catalog, "DEMO-1", "archive", from_copy, edition=1)
    assert direct == copied


@pytest.mark.parametrize("value", ["0", "-1", "01", "１", "1_0", "+1"])
def test_edition_requires_canonical_decimal(value):
    with pytest.raises(ValueError):
        parse_edition(value)


def test_checkpointed_snapshot_verifies_version_and_stays_read_only(tmp_path):
    path = tmp_path / "snapshot.db"
    resource_id = "a" * 32
    payload = {"reading": 17}
    digest = hashlib.sha256(canonical(payload).encode("utf-8")).hexdigest()
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE resources (id, project, schema, digest, payload)")
        db.execute("CREATE TABLE events (project, kind, data, seq)")
        db.execute("CREATE TABLE items (project, kind, data)")
        db.execute("INSERT INTO resources VALUES (?, ?, ?, ?, ?)",
                   (resource_id, "demo", "sample/v1", digest, canonical(payload)))
        db.execute("INSERT INTO events VALUES (?, ?, ?, ?)", (
            "demo", "resource.publish", canonical({"resource_id": resource_id, "version": 2}), 1,
        ))
    db.close()
    snapshot = path.read_bytes()
    source = {"project": "demo", "resource_id": resource_id, "schema": "sample/v1",
              "version": 2, "digest": digest}
    entry = {"edition": 1, "observed_at": "2025-01-01T00:00:00Z",
             "summary": "Synthetic snapshot", "next_condition": "Repeat check", "facts": [],
             "evidence": {"reading": {"source": source, "pointer": "/reading"}}}
    catalog = {"schema": "agentviz-research-resume-catalog/v1", "issues": {"DEMO-1": [entry]}}
    result = evidence(catalog, "DEMO-1", "reading", ResourceReader(catalog, db=path))
    assert result["value"] == 17 and result["source"]["version_verification"] == "matched"
    source["version"] = 3
    mismatch = evidence(catalog, "DEMO-1", "reading", ResourceReader(catalog, db=path))
    assert mismatch["reason"]["code"] == "source_version_mismatch"
    assert path.read_bytes() == snapshot
    assert list(tmp_path.iterdir()) == [path]
