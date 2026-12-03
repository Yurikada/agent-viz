from copy import deepcopy

import pytest

from agentviz.research_resume_logs import compact_log


@pytest.fixture
def log():
    def event(hour, kind, note, scope="demo-1-v2"):
        return {"at": f"2025-01-03T{hour:02d}:00:00+09:00",
                "kind": kind, "scope": scope, "summary": note}

    return {"schema": "agentviz-research-log/v1", "source": {"path": "run-log.json"}, "events": [
        event(1, "progress", "待機中"), event(2, "progress", "待機中"),
        event(3, "stop", "保存ファイルが欠落"),
        event(4, "progress", "待機中"),
        event(5, "progress", "待機中", "other-version"),
        event(6, "scope_correction", "適用範囲を訂正"),
        event(7, "scope_correction", "適用範囲を訂正"),
    ]}


def test_routine_compaction_preserves_exceptions_and_scope(log):
    before = deepcopy(log)
    compact = compact_log(log)
    assert log == before
    assert compact["event_count"] == 7
    assert [row["count"] for row in compact["rows"]] == [2, 1, 1, 1, 1, 1]
    row = compact["rows"][0]
    assert row["first_pointer"] == "/events/0"
    assert row["last_pointer"] == "/events/1"
    assert compact["rows"][1]["last_pointer"] == "/events/2"
    assert compact["rows"][-1]["last_pointer"] == "/events/6"
    assert len(compact["canonical_log_sha256"]) == 64


def test_mixed_or_undated_logs_fail(log):
    log["events"][0]["at"] = "2025-01-03T01:00:00"
    with pytest.raises(ValueError, match="時刻"):
        compact_log(log)
