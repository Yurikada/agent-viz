"""人間→エージェントの層別フィードバックの正本ストア。

「このseed群/fold/期間が弱いから方針を変えろ」という層別指摘を
構造化して永続化する。追記専用JSONL（イベントソーシング）:
  {"event": "add", "id": ..., "project": ..., "trials": [...], "cases": [...],
   "instruction": ..., "priority": ..., "ts": ...}
  {"event": "resolve", "id": ..., "resolution": ..., "ts": ...}
人間はパネル(panel.py)から書き、エージェントはこのAPI（またはパネルのMCPツール）で
読み・resolveで閉じる。追記専用なので単一ユーザー環境ではロック不要。
"""

from __future__ import annotations

import json
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from .ledger import DEFAULT_STORE

FEEDBACK_FILE = "feedback.jsonl"
PRIORITIES = ("low", "normal", "high")


@dataclass
class Feedback:
    id: str
    project: str
    instruction: str
    trials: list = field(default_factory=list)
    cases: list = field(default_factory=list)
    priority: str = "normal"
    created_at: str = ""
    status: str = "open"  # open | resolved
    resolution: str = ""
    resolved_at: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class FeedbackStore:
    def __init__(self, store_dir: str | Path | None = None):
        store = Path(store_dir) if store_dir else DEFAULT_STORE
        store.mkdir(parents=True, exist_ok=True)
        self.path = store / FEEDBACK_FILE

    def add(
        self,
        project: str,
        instruction: str,
        trials: list | None = None,
        cases: list | None = None,
        priority: str = "normal",
    ) -> Feedback:
        if not project or not instruction.strip():
            raise ValueError("project and instruction are required")
        if priority not in PRIORITIES:
            raise ValueError(f"priority must be one of {PRIORITIES}")
        fb = Feedback(
            id=uuid.uuid4().hex[:8],
            project=project,
            instruction=instruction.strip(),
            trials=list(trials or []),
            cases=list(cases or []),
            priority=priority,
            created_at=_now(),
        )
        self._append({"event": "add", **fb.to_dict()})
        return fb

    def resolve(self, feedback_id: str, resolution: str) -> Feedback:
        items = {f.id: f for f in self.list()}
        if feedback_id not in items:
            raise KeyError(f"unknown feedback id {feedback_id!r}")
        if items[feedback_id].status == "resolved":
            raise ValueError(f"feedback {feedback_id!r} is already resolved")
        self._append(
            {"event": "resolve", "id": feedback_id, "resolution": resolution,
             "ts": _now()}
        )
        return next(f for f in self.list() if f.id == feedback_id)

    def list(self, project: str | None = None, status: str | None = None) -> list[Feedback]:
        """イベント列を畳み込んで現在状態を返す（古い順）。"""
        items: dict[str, Feedback] = {}
        if self.path.exists():
            for line in self.path.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                ev = json.loads(line)
                if ev.get("event") == "add":
                    d = {k: v for k, v in ev.items() if k != "event"}
                    items[d["id"]] = Feedback(**d)
                elif ev.get("event") == "resolve" and ev.get("id") in items:
                    fb = items[ev["id"]]
                    fb.status = "resolved"
                    fb.resolution = ev.get("resolution", "")
                    fb.resolved_at = ev.get("ts", "")
        out = list(items.values())
        if project is not None:
            out = [f for f in out if f.project == project]
        if status is not None:
            out = [f for f in out if f.status == status]
        return out

    def _append(self, obj: dict) -> None:
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(obj, ensure_ascii=False) + "\n")
