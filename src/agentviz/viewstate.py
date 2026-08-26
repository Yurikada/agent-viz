"""エージェント→人間の「指差し」ストア。

`feedback` は人間→エージェント（この層が弱いから直せ）、`decisions` は
論点の帳簿。どちらも足りないものが1つ残っていた: **エージェントが今どの
比較を見て物を言っているのかを、人間の画面に一致させる手段**。

エージェントが「学習9ラベルに絞ると8勝1敗」と言っても、人間がパネルで
別の比較を見ていれば数字は合わない。言葉で条件を伝え直すのは伝言ゲームで、
実際この往復で「除外したのか、全部見たのか」が曖昧になった。

そこでエージェントは比較の指定（基準・候補・集計から外すケース）をここへ書き、
パネルは読み込み時にそれを適用する。**台帳も決定も書き換えない**。
これは所見でも判断でもなく、視点の共有だけを行うポインタである。

追記専用JSONL（`store/viewstate.jsonl`）。最後の point が現在の指差し。
`clear` で解除する。履歴が残るので「いつ何を見せようとしたか」を後から辿れる。

**人間の選択を黙って上書きしない**ことが設計の要。パネルは適用時に
「誰がいつ何のために指定したか」を明示し、解除の口を必ず用意する。
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from .ledger import DEFAULT_STORE

VIEWSTATE_FILE = "viewstate.jsonl"


class ViewStateError(ValueError):
    pass


@dataclass
class Pointer:
    """1件の指差し。project ごとに最新のものだけが有効。"""

    project: str
    baseline: str
    candidate: str
    exclude: list = field(default_factory=list)
    # 実ケースの指差し（任意）。case_id を入れるとパネルはその中身を開き、
    # example_ids があればその行を強調する。比較の指差しと同じ1本のポインタに
    # 相乗りさせるのは、人間の画面が同時に2つの「今見ているもの」を持てないため。
    case_id: str = ""
    example_ids: list = field(default_factory=list)
    note: str = ""
    by: str = "agent"
    created_at: str = ""

    def __post_init__(self):
        if not self.created_at:
            self.created_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        if not self.project:
            raise ViewStateError("project is required")
        if not self.baseline or not self.candidate:
            raise ViewStateError("baseline and candidate are required")
        if self.baseline == self.candidate:
            raise ViewStateError("baseline and candidate must differ")
        if not self.note.strip():
            # 何を見せたいのかが無い指差しは、人間には理由の分からない画面変更に
            # しかならない。必須にする。
            raise ViewStateError("note is required: なぜこの比較を見せたいのか")
        self.exclude = [str(c) for c in self.exclude]
        self.example_ids = [str(e) for e in self.example_ids]
        if self.example_ids and not self.case_id:
            # どのケースの実例なのかが無いと、同名 example_id が別ケースにある
            # ときに人間とエージェントで別の行を見ることになる。
            raise ViewStateError("example_ids を指すときは case_id も必要")

    def to_dict(self) -> dict:
        return asdict(self)


class ViewStateStore:
    def __init__(self, store_dir: str | Path | None = None):
        store = Path(store_dir) if store_dir else DEFAULT_STORE
        store.mkdir(parents=True, exist_ok=True)
        self.path = store / VIEWSTATE_FILE

    def _append(self, rec: dict) -> None:
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    def point(self, project: str, baseline: str, candidate: str,
              exclude=None, note: str = "", by: str = "agent",
              case_id: str = "", example_ids=None) -> Pointer:
        """比較の指差しを置く。パネルは次の読み込みでこれを適用する。

        case_id / example_ids を添えると、比較に加えて**その実例**まで
        画面を合わせる。「Baker's が弱い」で止まらず、どの実例を見て
        言っているのかを人間の画面に出すため。
        """
        p = Pointer(project=project, baseline=baseline, candidate=candidate,
                    exclude=list(exclude or []), note=note, by=by,
                    case_id=case_id, example_ids=list(example_ids or []))
        self._append({"event": "point", **p.to_dict()})
        return p

    def clear(self, project: str, by: str = "agent") -> None:
        """指差しを解除する。以後パネルは既定（上位2試行）へ戻る。"""
        self._append({"event": "clear", "project": project, "by": by,
                      "created_at": datetime.now(timezone.utc)
                      .isoformat(timespec="seconds")})

    def current(self, project: str) -> Pointer | None:
        """その project の現在の指差し。無ければ None。"""
        if not self.path.exists():
            return None
        found = None
        for line in self.path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            rec = json.loads(line)
            if rec.get("project") != project:
                continue
            if rec.get("event") == "clear":
                found = None
            elif rec.get("event") == "point":
                rec.pop("event", None)
                found = Pointer(**rec)
        return found

    def history(self, project: str | None = None, limit: int = 50) -> list:
        """指差しの履歴。いつ何を見せようとしたかを後から辿るため。"""
        if not self.path.exists():
            return []
        out = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            rec = json.loads(line)
            if project and rec.get("project") != project:
                continue
            out.append(rec)
        return out[-limit:]
