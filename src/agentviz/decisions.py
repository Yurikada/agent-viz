"""決定点（decision point）の正本ストア。

`feedback.py` が「この層が弱いから直せ」という**指摘→対応**の一往復を扱うのに対し、
こちらは「どれを採るか決まるまで先へ進めない」**論点**を扱う。両者は形が違う。

決定点が持つもの:
  - 問い（question）
  - 選択肢（options）。それぞれに根拠となる試行名と、測定済みかどうかの別
  - 依存関係（blocks）。この決定が決まらないと進めない他の決定
  - 選ばれた選択肢と、その理由

正本の分担: KnowledgeBase の運用ルール上、**確定した判断の記述はVaultが正本**である。
ここが持つのは決定の作業面（選択肢・根拠リンク・状態）であり、確定後は
`vault_ref` でVault側の記述を指す。両方に同じ文章を持たない。

追記専用JSONL（feedback.py と同じイベントソーシング）:
  {"event": "propose", "id": ..., "question": ..., "options": [...], ...}
  {"event": "decide", "id": ..., "chosen": ..., "rationale": ..., "ts": ...}
  {"event": "supersede", "id": ..., "reason": ..., "ts": ...}
"""

from __future__ import annotations

import json
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from .ledger import DEFAULT_STORE

DECISION_FILE = "decisions.jsonl"
STATUSES = ("open", "decided", "superseded")


class DecisionError(ValueError):
    pass


@dataclass
class Option:
    """選択肢1つ。

    measured=False は「まだ測っていない」を明示するためにある。未測定の選択肢を
    測定済みと並べて表示できないと、「測った中で最良」を「最良」と誤読する。
    """

    key: str
    summary: str
    evidence_trials: list = field(default_factory=list)
    measured: bool = False
    note: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Decision:
    id: str
    project: str
    question: str
    options: list = field(default_factory=list)  # list[Option]
    blocks: list = field(default_factory=list)  # 先に決まらないと進めない decision id
    status: str = "open"
    chosen: str = ""
    rationale: str = ""
    vault_ref: str = ""
    created_at: str = ""
    decided_at: str = ""
    superseded_reason: str = ""

    def __post_init__(self):
        self.options = [
            o if isinstance(o, Option) else Option(**o) for o in self.options
        ]

    @property
    def option_keys(self) -> list:
        return [o.key for o in self.options]

    @property
    def unmeasured(self) -> list:
        return [o.key for o in self.options if not o.measured]

    def to_dict(self) -> dict:
        return asdict(self)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _coerce_options(options) -> list:
    """dict の列、Option の列、"key: summary" の文字列列のいずれも受ける。

    パネルのテキスト入力とMCPツールのJSONを同じ関数で扱うため。
    """
    out = []
    for o in options or []:
        if isinstance(o, Option):
            out.append(o)
        elif isinstance(o, dict):
            out.append(Option(**o))
        elif isinstance(o, str):
            key, _, summary = o.partition(":")
            if not key.strip():
                raise DecisionError(f"option string needs a key: {o!r}")
            out.append(Option(key=key.strip(), summary=summary.strip()))
        else:
            raise DecisionError(f"unsupported option type {type(o).__name__}")
    keys = [o.key for o in out]
    if len(set(keys)) != len(keys):
        raise DecisionError(f"duplicate option keys: {keys}")
    return out


class DecisionStore:
    def __init__(self, store_dir: str | Path | None = None):
        store = Path(store_dir) if store_dir else DEFAULT_STORE
        store.mkdir(parents=True, exist_ok=True)
        self.path = store / DECISION_FILE

    def propose(
        self,
        project: str,
        question: str,
        options,
        blocks: list | None = None,
        vault_ref: str = "",
    ) -> Decision:
        if not project or not question.strip():
            raise DecisionError("project and question are required")
        opts = _coerce_options(options)
        if len(opts) < 2:
            raise DecisionError("a decision needs at least two options")
        d = Decision(
            id=uuid.uuid4().hex[:8],
            project=project,
            question=question.strip(),
            options=opts,
            blocks=list(blocks or []),
            vault_ref=vault_ref,
            created_at=_now(),
        )
        self._append({"event": "propose", **d.to_dict()})
        return d

    def decide(
        self,
        decision_id: str,
        chosen: str,
        rationale: str,
        vault_ref: str = "",
    ) -> Decision:
        """選択肢を1つ選んで閉じる。

        chosen は登録済みキーでなければならない。自由記述を許すと、
        後から「どの選択肢が選ばれたか」を機械的に辿れなくなる。
        """
        current = {d.id: d for d in self.list()}
        if decision_id not in current:
            raise KeyError(f"unknown decision id {decision_id!r}")
        d = current[decision_id]
        if d.status != "open":
            raise DecisionError(f"decision {decision_id!r} is {d.status}")
        if chosen not in d.option_keys:
            raise DecisionError(
                f"chosen must be one of {d.option_keys}, got {chosen!r}"
            )
        if not rationale.strip():
            raise DecisionError("rationale is required")
        self._append({
            "event": "decide", "id": decision_id, "chosen": chosen,
            "rationale": rationale.strip(), "vault_ref": vault_ref, "ts": _now(),
        })
        return next(x for x in self.list() if x.id == decision_id)

    def supersede(self, decision_id: str, reason: str) -> Decision:
        """前提が崩れた決定を無効化する。決定は消さずに履歴として残す。"""
        current = {d.id: d for d in self.list()}
        if decision_id not in current:
            raise KeyError(f"unknown decision id {decision_id!r}")
        self._append({"event": "supersede", "id": decision_id,
                      "reason": reason.strip(), "ts": _now()})
        return next(x for x in self.list() if x.id == decision_id)

    def list(self, project: str | None = None, status: str | None = None) -> list:
        items: dict = {}
        if self.path.exists():
            for line in self.path.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                ev = json.loads(line)
                kind = ev.get("event")
                if kind == "propose":
                    d = {k: v for k, v in ev.items() if k != "event"}
                    items[d["id"]] = Decision(**d)
                elif kind == "decide" and ev.get("id") in items:
                    d = items[ev["id"]]
                    d.status = "decided"
                    d.chosen = ev.get("chosen", "")
                    d.rationale = ev.get("rationale", "")
                    d.decided_at = ev.get("ts", "")
                    if ev.get("vault_ref"):
                        d.vault_ref = ev["vault_ref"]
                elif kind == "supersede" and ev.get("id") in items:
                    d = items[ev["id"]]
                    d.status = "superseded"
                    d.superseded_reason = ev.get("reason", "")
        out = list(items.values())
        if project is not None:
            out = [d for d in out if d.project == project]
        if status is not None:
            out = [d for d in out if d.status == status]
        return out

    def blocked_by(self, decision_id: str) -> list:
        """この決定が決まるまで進められない決定を返す。"""
        return [d for d in self.list() if decision_id in d.blocks]

    def ready(self, project: str | None = None) -> list:
        """いま決められる決定。依存先がすべて決着しているopenのものだけ。"""
        settled = {d.id for d in self.list() if d.status == "decided"}
        return [
            d for d in self.list(project=project, status="open")
            if all(b in settled for b in d.blocks)
        ]

    def _append(self, obj: dict) -> None:
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(obj, ensure_ascii=False) + "\n")
