"""Summarize explicitly routine records while retaining exact source pointers."""
import hashlib
import json
from datetime import datetime

SCHEMA = "agentviz-research-log/v1"
ROUTINE = {"progress", "repeated_warning"}


def compact_log(document):
    if not isinstance(document, dict) or document.get("schema") != SCHEMA:
        raise ValueError("研究ログの形式が不正です")
    digest = hashlib.sha256(json.dumps(
        document, ensure_ascii=False, sort_keys=True, allow_nan=False,
    ).encode("utf-8")).hexdigest()
    raw_events = document.get("events")
    source = document.get("source")
    if not isinstance(raw_events, list) or not isinstance(source, dict):
        raise ValueError("原記録への参照とイベントを指定してください")
    groups = []
    previous_at = None
    for i, event in enumerate(raw_events):
        if (not isinstance(event, dict) or not all(isinstance(event.get(k), str) and event[k]
                                                   for k in ("kind", "at", "scope", "summary"))):
            raise ValueError(f"イベント {i + 1} の必須項目が不正です")
        timestamp = datetime.fromisoformat(event["at"].replace("Z", "+00:00"))
        if timestamp.utcoffset() is None or (previous_at is not None and timestamp < previous_at):
            raise ValueError("イベントの時刻と順序を確認してください")
        previous_at = timestamp
        pointer = f"/events/{i}"
        key = (event["kind"], event["scope"], event["summary"])
        preceding = groups[-1] if groups else None
        if event["kind"] in ROUTINE and preceding and preceding[0] == key:
            bucket = preceding[1]
            bucket["count"] += 1
            bucket["last_at"] = event["at"]
            bucket["last_pointer"] = pointer
            continue
        groups.append((key, {
            "kind": event["kind"], "scope": event["scope"], "summary": event["summary"],
            "count": 1, "first_at": event["at"], "last_at": event["at"],
            "first_pointer": pointer, "last_pointer": pointer,
        }))
    return {
        "schema": "agentviz-research-compact-log/v1",
        "source": source, "canonical_log_sha256": digest, "event_count": len(raw_events),
        "rows": [entry for _, entry in groups],
    }
