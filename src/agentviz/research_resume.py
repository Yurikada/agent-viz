"""Resolve a fixed research resumption record without mutating its sources."""

from copy import deepcopy
from datetime import datetime
import hashlib
import json
import re


CATALOG_SCHEMA = "agentviz-research-resume-catalog/v1"
CLAIM_TO_EVIDENCE = "claim_to_evidence"
_SHA = re.compile(r"[0-9a-f]{64}")
_RESOURCE_ID = re.compile(r"[0-9a-f]{32}")
_ISSUE = re.compile(r"[A-Z][A-Z0-9]*-[1-9][0-9]*")
_KEY = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}")
_FACT_KINDS = {"observation", "inference", "unconfirmed", "decision"}
_CANDIDATE_STARTS = {"current_state", "idea", "goal"}
_SOURCE_FIELDS = {"project", "resource_id", "schema", "version", "digest"}
_ARCHIVE_FIELDS = {"archive_path", "archive_sha256"}
_MAX_DOCUMENT_BYTES = 8_000_000


class _Held(ValueError):
    def __init__(self, code, message):
        super().__init__(message)
        self.reason = {"code": code, "message": message}


def _need(condition, code, message):
    if not condition:
        raise _Held(code, message)


def _object(value, required, optional=()):
    return isinstance(value, dict) and set(required) <= value.keys() <= set(required) | set(optional)


def _matches(value, pattern):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _edition_number(value):
    return type(value) is int and value >= 1


def _dated(value):
    if not isinstance(value, str) or len(value) > 64 or "T" not in value:
        return False
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).utcoffset() is not None
    except ValueError:
        return False


def _canonical_digest(data):
    raw = json.dumps(data, ensure_ascii=False, sort_keys=True, allow_nan=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _pointer_tokens(pointer):
    valid = isinstance(pointer, str) and len(pointer) <= 2048 and (not pointer or pointer.startswith("/"))
    _need(valid and not re.search(r"~(?![01])", pointer), "invalid_catalog", "根拠のJSON Pointerが不正です。")
    if not pointer:
        return []
    return [part.replace("~1", "/").replace("~0", "~") for part in pointer[1:].split("/")]


def _pointer_value(document, pointer):
    for key in _pointer_tokens(pointer):
        if isinstance(document, dict) and key in document:
            document = document[key]
        elif isinstance(document, list) and len(key) <= 12 and re.fullmatch(r"0|[1-9][0-9]*", key) and int(key) < len(document):
            document = document[int(key)]
        else:
            raise _Held("pointer_missing", "固定資料に指定した箇所がありません。")
    return document


def _validate_reference(item):
    _need(_object(item, {"source", "pointer"}, {"relationship"}), "invalid_catalog", "根拠の項目が不正です。")
    source = item["source"]
    _need(_object(source, _SOURCE_FIELDS, _ARCHIVE_FIELDS | {"document_sha256"}) and
          _matches(source["project"], _KEY) and _matches(source["resource_id"], _RESOURCE_ID) and
          _matches(source["digest"], _SHA) and _edition_number(source["version"]) and _text(source["schema"]),
          "invalid_catalog", "固定資料の識別子、版、SHA-256が不正です。")
    if "document_sha256" in source:
        _need(_matches(source["document_sha256"], _SHA), "invalid_catalog", "固定文書のSHA-256が不正です。")
    if _ARCHIVE_FIELDS.intersection(source):
        _need(_ARCHIVE_FIELDS <= source.keys() and _text(source["archive_path"]) and
              _matches(source["archive_sha256"], _SHA), "invalid_catalog", "アーカイブの参照が不正です。")
    _pointer_tokens(item["pointer"])
    if "relationship" in item:
        edge = item["relationship"]
        _need(_object(edge, {"from", "to", "relation", "pointer"}, {"id", "reference_direction"}) and
              ("id" not in edge or _matches(edge["id"], _KEY)) and
              all(_matches(edge[field], _KEY) for field in ("from", "to", "relation")),
              "invalid_catalog", "根拠の関係の指定が不正です。")
        if "reference_direction" in edge:
            _need(edge["reference_direction"] == CLAIM_TO_EVIDENCE and edge["relation"] in {"supports", "challenges"},
                  "invalid_catalog", "根拠の関係の方向規約が不正です。")
        _pointer_tokens(edge["pointer"])


def catalog_issues(catalog):
    _need(_object(catalog, {"schema", "issues"}) and catalog["schema"] == CATALOG_SCHEMA and
          isinstance(catalog["issues"], dict) and all(_matches(key, _ISSUE) for key in catalog["issues"]),
          "invalid_catalog", "研究再開カタログの形式が不正です。")
    return catalog["issues"]


def _select(catalog, issue, edition, result):
    issues = catalog_issues(catalog)
    _need(_matches(issue, _ISSUE) and issue in issues,
          "issue_unavailable", "指定した課題の固定記録がありません。")
    options = issues[issue]
    _need(isinstance(options, list) and options, "edition_unavailable", "指定した課題に使える固定版がありません。")
    by_edition = {}
    required = {"edition", "observed_at", "summary", "next_condition", "facts", "evidence"}
    for entry in options:
        _need(_object(entry, required, {"previous_edition", "candidate_route"}) and _edition_number(entry["edition"]) and
              _dated(entry["observed_at"]), "invalid_catalog", "固定版と観測時刻の指定が不正です。")
        _need(entry["edition"] not in by_edition, "ambiguous_edition", "同じ固定版が複数あります。")
        by_edition[entry["edition"]] = entry
    result["editions"] = [{"edition": number, "observed_at": by_edition[number]["observed_at"]}
                          for number in sorted(by_edition)]
    if edition is None:
        edition = max(by_edition)
    _need(_edition_number(edition) and edition in by_edition, "edition_unavailable", "指定した固定版がありません。")
    entry = by_edition[edition]
    previous = entry.get("previous_edition")
    _need(previous is None or (_edition_number(previous) and previous < edition and previous in by_edition),
          "invalid_catalog", "この固定版が参照する旧版を確認できません。")
    _need(_text(entry["summary"]) and _text(entry["next_condition"]) and
          isinstance(entry["evidence"], dict) and isinstance(entry["facts"], list),
          "invalid_catalog", "固定版の要約、次の条件、事実、根拠の形式が不正です。")
    for key, item in entry["evidence"].items():
        _need(_matches(key, _KEY), "invalid_catalog", "根拠のキーが不正です。")
        _validate_reference(item)
    if "candidate_route" in entry:
        route = entry["candidate_route"]
        _need(_object(route, {"evidence_key", "start", "id"}) and _matches(route["evidence_key"], _KEY) and
              route["evidence_key"] in entry["evidence"] and isinstance(route["start"], str) and
              route["start"] in _CANDIDATE_STARTS and _matches(route["id"], _KEY),
              "invalid_catalog", "既存の候補選択への参照が不正です。")
    for fact in entry["facts"]:
        _need(_object(fact, {"kind", "text", "evidence"}) and isinstance(fact["kind"], str) and
              fact["kind"] in _FACT_KINDS and _text(fact["text"]) and isinstance(fact["evidence"], list),
              "invalid_catalog", "事実の区分、本文、根拠の形式が不正です。")
        keys = fact["evidence"]
        _need(all(_matches(key, _KEY) and key in entry["evidence"] for key in keys) and
              len(set(keys)) == len(keys) and (keys or fact["kind"] == "unconfirmed"),
              "invalid_catalog", "事実に重複または存在しない根拠キーがあります。")
    try:
        result.update(edition=edition, observed_at=entry["observed_at"], previous_edition=previous,
                      catalog_digest=_canonical_digest(catalog), edition_digest=_canonical_digest(entry))
    except (TypeError, ValueError, RecursionError) as error:
        raise _Held("invalid_catalog", "カタログを固定JSONとして照合できません。") from error
    return entry


def _unique_fields(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate key")
        result[key] = value
    return result


def _invalid_json_number(_value):
    raise ValueError("non-finite number")


def _public_source(source):
    return {field: source[field] for field in (*sorted(_SOURCE_FIELDS), "document_sha256") if field in source}


def _document(payload, expected_digest):
    raw = payload.get("document_json")
    _need(isinstance(raw, str) and payload.get("document_sha256") == expected_digest,
          "document_mismatch", "固定文書の識別子が一致しません。")
    try:
        encoded = raw.encode("utf-8")
        _need(len(encoded) <= _MAX_DOCUMENT_BYTES and hashlib.sha256(encoded).hexdigest() == expected_digest,
              "document_mismatch", "固定文書のSHA-256が一致しません。")
        document = json.loads(raw, object_pairs_hook=_unique_fields, parse_constant=_invalid_json_number)
        # Python also parses overflowing exponent notation as a non-finite number.
        _canonical_digest(document)
    except _Held:
        raise
    except (TypeError, ValueError, RecursionError) as error:
        raise _Held("document_mismatch", "固定文書を安全なJSONとして読み取れません。") from error
    _need(isinstance(document, dict), "document_mismatch", "固定文書の形式が不正です。")
    return document


def _load_source(source, read_resource, cache):
    key = source["project"], source["resource_id"]
    if key not in cache:
        try:
            cache[key] = read_resource(*key)
        except Exception:
            # A reader can use a database or a fixed archive. Do not leak its local path or error text.
            cache[key] = None
    stored = cache[key]
    _need(isinstance(stored, dict), "source_unavailable", "指定した固定資料を読めません。")
    _need((stored.get("project"), stored.get("id"), stored.get("schema"), stored.get("digest")) ==
          (*key, source["schema"], source["digest"]), "source_mismatch", "資料のID、スキーマ、SHA-256が一致しません。")
    versions = [stored[field] for field in ("version", "resource_version") if field in stored]
    _need(all(_edition_number(value) and value == source["version"] for value in versions),
          "source_version_mismatch", "保存された資料の版が一致しません。")
    payload = stored.get("payload")
    try:
        matches = isinstance(payload, dict) and _canonical_digest(payload) == source["digest"]
    except (TypeError, ValueError, RecursionError):
        matches = False
    _need(matches, "source_mismatch", "固定資料の内容とSHA-256が一致しません。")
    if "document_sha256" in source:
        payload = _document(payload, source["document_sha256"])
    return payload, "matched" if versions else "immutable_id_digest_only"


def _relationship(document, expected):
    actual = _pointer_value(document, expected["pointer"])
    # The catalog declares the projection convention. The pinned document supplies the raw edge.
    _need(isinstance(actual, dict) and all(actual.get(key) == value for key, value in expected.items()
                                           if key not in {"pointer", "reference_direction"}),
          "relationship_mismatch", "固定版の関係のID、向き、種類が一致しません。")
    return {**expected, **{key: actual[key] for key in ("id", "label", "rationale") if _text(actual.get(key))}}


def _resolve(item, read_resource, cache):
    source = item["source"]
    public = _public_source(source)
    result = {"source": public, "pointer": item["pointer"]}
    try:
        document, verification = _load_source(source, read_resource, cache)
        public["version_verification"] = verification
        relation = _relationship(document, item["relationship"]) if "relationship" in item else None
        value = _pointer_value(document, item["pointer"])
    except _Held as error:
        return {**result, "status": "held", "reason": error.reason}
    if relation:
        result["relationship"] = relation
    return {**result, "status": "ok", "value": deepcopy(value)}


def _selection(issue, edition):
    return {"issue": issue, "edition": edition, "editions": []}


def resume(catalog, issue, read_resource, *, edition=None):
    """Return a fixed edition's resume facts and the status of each evidence link."""
    result = _selection(issue, edition)
    try:
        entry = _select(catalog, issue, edition, result)
    except _Held as error:
        return {**result, "status": "held", "reason": error.reason, "facts": [], "evidence": {}}

    cache = {}
    references = {}
    for key, item in entry["evidence"].items():
        link = _resolve(item, read_resource, cache)
        link.pop("value", None)
        references[key] = link
    facts = []
    for fact in entry["facts"]:
        if any(references[key]["status"] != "ok" for key in fact["evidence"]):
            status = "held"
        else:
            status = "unconfirmed" if fact["kind"] == "unconfirmed" else "verified"
        facts.append({**deepcopy(fact), "status": status})
    result.update(summary=entry["summary"], next_condition=entry["next_condition"], facts=facts, evidence=references)
    if any(link["status"] != "ok" for link in references.values()):
        return {**result, "status": "held", "reason": {"code": "evidence_held", "message": "一部の根拠を固定版で確認できません。"}}
    return {**result, "status": "ok"}


def evidence(catalog, issue, evidence_key, read_resource, *, edition=None):
    """Read and verify one exact registered pointer in a fixed evidence source."""
    result = {**_selection(issue, edition), "evidence_key": evidence_key}
    try:
        entry = _select(catalog, issue, edition, result)
        _need(_matches(evidence_key, _KEY) and evidence_key in entry["evidence"],
              "evidence_unavailable", "この固定版には指定した根拠がありません。")
    except _Held as error:
        return {**result, "status": "held", "reason": error.reason}
    linked_facts = [deepcopy(fact) for fact in entry["facts"] if evidence_key in fact["evidence"]]
    return {**result, **_resolve(entry["evidence"][evidence_key], read_resource, {}), "related_facts": linked_facts}
