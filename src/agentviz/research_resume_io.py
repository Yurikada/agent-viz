"""Explicit local readers and the CLI for fixed research records."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import sqlite3
from contextlib import closing

from . import research_resume as core
from .research_candidate_routes import CandidateRoutes
from .research_resume_logs import compact_log


def parse_edition(value):
    if not re.fullmatch(r"[1-9][0-9]{0,8}", value):
        raise ValueError("版は半角の正の整数で指定してください")
    return int(value)

MAX_READ = 8_000_000


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)


def parse_json(raw):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("固定資料に重複キーがあります")
            result[key] = value
        return result
    return json.loads(raw, object_pairs_hook=unique)


def read_bytes(path):
    with path.open("rb") as stream:
        raw = stream.read(MAX_READ + 1)
    if len(raw) > MAX_READ:
        raise ValueError("固定資料の読取り上限を超えました")
    return raw


def load_json(path):
    return parse_json(read_bytes(path).decode("utf-8-sig"))


def _source_registry(catalog):
    """Only catalog-listed resources can be read from any transport."""
    registry = {}
    for editions in core.catalog_issues(catalog).values():
        if not isinstance(editions, list):
            raise ValueError("固定版の一覧を指定してください")
        for edition in editions:
            if not isinstance(edition, dict) or not isinstance(edition.get("evidence"), dict):
                raise ValueError("固定版の根拠の形式が不正です")
            for reference in edition["evidence"].values():
                core._validate_reference(reference)
                source = reference["source"]
                key = source["project"], source["resource_id"]
                known = registry.setdefault(key, source)
                if known != source:
                    raise ValueError("同じ資料IDに異なる固定条件があります")
    return registry


class ResourceReader:
    def __init__(self, catalog, *, db=None, archive=None, fixed_dir=None):
        self.registry = _source_registry(catalog)
        if fixed_dir is not None and (db is not None or archive is not None):
            raise ValueError("--fixed-dir と --db または --archive は同時に指定できません")
        if fixed_dir is None and db is None and archive is None:
            raise ValueError("--fixed-dir、--db、--archive のいずれかを指定してください")
        self.db = Path(db).resolve() if db is not None else None
        self.archive = Path(archive).resolve() if archive is not None else None
        self.fixed_dir = Path(fixed_dir).resolve() if fixed_dir is not None else None
        if any(root is not None and not root.is_dir() for root in (self.archive, self.fixed_dir)):
            raise ValueError("固定資料の入力ディレクトリを確認してください")
        if self.db is not None and not self.db.is_file():
            raise ValueError("SQLiteスナップショットを確認してください")

    def __call__(self, project, resource_id):
        source = self.registry.get((project, resource_id))
        if not source or not re.fullmatch(r"[a-f0-9]{32}", resource_id):
            return None
        if self.fixed_dir is not None:
            target = (self.fixed_dir / f"{resource_id}.json").resolve()
            if target.parent != self.fixed_dir:
                raise ValueError("固定資料のディレクトリを越えています")
            data = load_json(target)
            if source.get("archive_path") and isinstance(data, dict):
                # A copied archive has no independently recorded AgentViz publication version.
                data = {key: value for key, value in data.items() if key not in ("version", "resource_version")}
            return data
        relative = source.get("archive_path")
        if relative:
            if self.archive is None:
                return None
            target = (self.archive / relative).resolve()
            if Path(relative).is_absolute() or not target.is_relative_to(self.archive):
                raise ValueError("保存済み資料が読取り範囲外です")
            raw = read_bytes(target)
            if hashlib.sha256(raw).hexdigest() != source["archive_sha256"]:
                raise ValueError("保存書き出しのバイトが固定ハッシュと一致しません")
            payload = parse_json(raw.decode("utf-8-sig"))
            return {
                "id": resource_id, "project": project, "schema": payload["schema"],
                "digest": hashlib.sha256(canonical(payload).encode("utf-8")).hexdigest(),
                "payload": payload,
            }
        return self._sqlite_resource(project, resource_id) if self.db is not None else None

    def _sqlite_resource(self, project, resource_id):
        # --db is a closed, checkpointed snapshot. Immutable mode avoids creating sidecars.
        with closing(sqlite3.connect(self.db.as_uri() + "?mode=ro&immutable=1", uri=True)) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA query_only = ON")
            row = conn.execute(
                "SELECT * FROM resources WHERE project=? AND id=?", (project, resource_id),
            ).fetchone()
            if row is None:
                return None
            metadata = conn.execute(
                "SELECT data FROM events WHERE project=? AND kind='resource.publish' "
                "AND json_extract(data, '$.resource_id')=? ORDER BY seq LIMIT 1",
                (project, resource_id),
            ).fetchone()
            if metadata is None:
                metadata = conn.execute(
                    "SELECT data FROM items WHERE project=? AND kind='resource' "
                    "AND json_extract(data, '$.resource_id')=? LIMIT 1",
                    (project, resource_id),
                ).fetchone()
            result = dict(row)
            payload = result["payload"]
            if len(payload.encode("utf-8")) > MAX_READ:
                raise ValueError("固定資料の読取り上限を超えました")
            result["payload"] = parse_json(payload)
            if metadata is not None:
                item = parse_json(metadata[0])
                version = item.get("resource_version", item.get("version"))
                if type(version) is int:
                    result["version"] = version
            return result


def resume_view(catalog, issue, reader, *, edition=None):
    """Use the same pinned summary plus existing candidate-route logic across transports."""
    cache = {}

    def once(project, resource_id):
        key = project, resource_id
        if key not in cache:
            cache[key] = reader(*key)
        return cache[key]

    result = core.resume(catalog, issue, once, edition=edition)
    if result["status"] != "ok":
        return result
    entry = next(item for item in catalog["issues"][issue] if item["edition"] == result["edition"])
    route = entry.get("candidate_route")
    if route is None:
        return result
    key = route["evidence_key"]
    pin = entry["evidence"][key]["source"]
    try:
        record = once(pin["project"], pin["resource_id"])
        query = CandidateRoutes(record, version=pin["version"], digest=pin["digest"])
        candidates = query.candidates(route["start"], route["id"])
        result["candidates"] = {
            "status": "ok", "evidence_key": key, "execution_authorized": False,
            "items": [{**{name: row[name] for name in ("id", "title", "decision_rule", "status")},
                       "evidence_key": next((ref_key for ref_key, ref in entry["evidence"].items()
                                             if ref["source"] == pin and
                                             ref["pointer"] == f"/candidates/{row['id']}/decision_rule"), None)}
                      for row in candidates["candidates"]],
        }
    except (KeyError, TypeError, ValueError):
        result["candidates"] = {"status": "held", "evidence_key": key, "execution_authorized": False}
    return result


def add_reader_options(parser):
    parser.add_argument("--catalog", type=Path, help="explicit research-resume catalog JSON")
    parser.add_argument("--db", type=Path, help="read a closed, checkpointed Workspace SQLite snapshot")
    parser.add_argument("--archive", type=Path, help="read pinned archive JSON files under this directory")
    parser.add_argument("--fixed-dir", type=Path, help="read only pinned JSON resource copies in this directory")


def read_settings(args):
    if args.catalog is None:
        raise ValueError("--catalog にカタログJSONを指定してください")
    catalog = load_json(args.catalog)
    return catalog, ResourceReader(catalog, db=args.db, archive=args.archive, fixed_dir=args.fixed_dir)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="agentviz-research", description=__doc__)
    add_reader_options(parser)
    ops = parser.add_subparsers(dest="operation", required=True)
    first = ops.add_parser("summary")
    second = ops.add_parser("evidence")
    for operation in (first, second):
        operation.add_argument("issue")
        operation.add_argument("--edition", type=parse_edition)
    second.add_argument("key")
    for verb in ("export-history", "verify-history"):
        history = ops.add_parser(verb)
        history.add_argument("issue")
        history.add_argument("directory", type=Path)
    compact = ops.add_parser("compact-log")
    compact.add_argument("input", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.operation == "compact-log":
            print(canonical(compact_log(load_json(args.input))))
            return 0
        catalog, read_resource = read_settings(args)
        if args.operation in {"export-history", "verify-history"}:
            from .research_resume_obsidian import export_history, verify_history
            operation = export_history if args.operation == "export-history" else verify_history
            result = operation(catalog, args.issue, read_resource, args.directory)
            print(canonical(result))
            return 0
        if args.operation == "summary":
            result = resume_view(catalog, args.issue, read_resource, edition=args.edition)
        else:
            result = core.evidence(catalog, args.issue, args.key, read_resource, edition=args.edition)
    except (KeyError, OSError, sqlite3.Error, ValueError) as exc:
        parser.exit(2, f"agentviz-research: {exc}\n")
    print(canonical(result))
    return 0 if result.get("status") == "ok" else 2


if __name__ == "__main__":
    raise SystemExit(main())
