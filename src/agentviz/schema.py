"""共通試行台帳スキーマ。

Kaggle / AHC / トレードの3ドメインで同型になる「1試行」を1レコードで表す。
ケース (case) はドメインごとに次を指す:
  - ahc:    seed
  - kaggle: fold
  - trade:  ウォークフォワードの窓・期間
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone

DOMAINS = ("ahc", "kaggle", "trade", "generic")

SCHEMA_VERSION = 1


class SchemaError(ValueError):
    pass


@dataclass
class CaseResult:
    case_id: str
    score: float
    meta: dict = field(default_factory=dict)


# 1試行が持てる実例の上限。trial.json はアーティファクトとして毎回丸ごと
# 読み書きされるので、無制限に入れると台帳の読み込みが重くなる。
# 実例は「議論のために覗く」ものであって全件保存の場所ではない。
MAX_EXAMPLES = 20000


@dataclass
class ExampleResult:
    """ケースの中の1件。**人間とエージェントが同じものを見て話すための最小単位。**

    case は集計の器（RSNAならラベル、AHCならseed、トレードなら期間）で、
    中身は台帳から見えない。「Baker's が弱い」までは共有できても、
    どの study をどう外したかは残っていないので、人間とエージェントは
    別々の実例を思い浮かべたまま議論することになる。実際に
    「教師が悪いのか画像が難しいのか」の往復がここで止まった。

    y_true は無くてよい（正解が無い実例もある）。その場合 error は None になり、
    誤差での並べ替えはできない。**無いものを0として扱わない。**
    """

    example_id: str
    case_id: str
    y_pred: float
    y_true: float | None = None
    meta: dict = field(default_factory=dict)

    @property
    def error(self) -> float | None:
        """正解があるときだけ誤差を返す。無いときは None。"""
        if self.y_true is None:
            return None
        return float(self.y_pred) - float(self.y_true)


@dataclass
class TrialRecord:
    project: str
    domain: str
    trial_name: str
    primary_metric: str
    metrics: dict
    params: dict = field(default_factory=dict)
    cases: list = field(default_factory=list)  # list[CaseResult]
    examples: list = field(default_factory=list)  # list[ExampleResult]
    comment: str = ""
    tags: list = field(default_factory=list)
    git_commit: str | None = None
    higher_is_better: bool = True
    created_at: str = ""
    schema_version: int = SCHEMA_VERSION

    def __post_init__(self):
        if not self.created_at:
            self.created_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        self.cases = [
            c if isinstance(c, CaseResult) else CaseResult(**c) for c in self.cases
        ]
        self.examples = [
            e if isinstance(e, ExampleResult) else ExampleResult(**e)
            for e in self.examples
        ]
        self.validate()

    def validate(self) -> None:
        if self.domain not in DOMAINS:
            raise SchemaError(f"domain must be one of {DOMAINS}, got {self.domain!r}")
        if not self.project or not self.trial_name:
            raise SchemaError("project and trial_name are required")
        if self.primary_metric not in self.metrics:
            raise SchemaError(
                f"primary_metric {self.primary_metric!r} not found in metrics "
                f"{sorted(self.metrics)}"
            )
        for k, v in self.metrics.items():
            if not isinstance(v, (int, float)):
                raise SchemaError(f"metric {k!r} must be numeric, got {type(v).__name__}")
        seen = set()
        for c in self.cases:
            if not isinstance(c.score, (int, float)):
                raise SchemaError(f"case {c.case_id!r} score must be numeric")
            if c.case_id in seen:
                raise SchemaError(f"duplicate case_id {c.case_id!r}")
            seen.add(c.case_id)
        if len(self.examples) > MAX_EXAMPLES:
            raise SchemaError(
                f"examples は {MAX_EXAMPLES} 件まで（{len(self.examples)} 件）。"
                "台帳は全件保存の場所ではなく、議論のために覗くところ。"
                "誤差の大きい順など、見る理由のある部分集合を入れる"
            )
        seen_ex = set()
        for e in self.examples:
            if not isinstance(e.y_pred, (int, float)):
                raise SchemaError(f"example {e.example_id!r} y_pred must be numeric")
            if e.y_true is not None and not isinstance(e.y_true, (int, float)):
                raise SchemaError(f"example {e.example_id!r} y_true must be numeric or None")
            key = (e.case_id, e.example_id)
            if key in seen_ex:
                raise SchemaError(
                    f"duplicate example {e.example_id!r} in case {e.case_id!r}"
                )
            seen_ex.add(key)

    @property
    def primary_value(self) -> float:
        return float(self.metrics[self.primary_metric])

    def to_dict(self) -> dict:
        return asdict(self)

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=2)

    @classmethod
    def from_dict(cls, d: dict) -> "TrialRecord":
        d = dict(d)
        d.pop("schema_version", None)
        return cls(**d)

    @classmethod
    def from_json(cls, s: str) -> "TrialRecord":
        return cls.from_dict(json.loads(s))
