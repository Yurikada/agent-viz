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


@dataclass
class TrialRecord:
    project: str
    domain: str
    trial_name: str
    primary_metric: str
    metrics: dict
    params: dict = field(default_factory=dict)
    cases: list = field(default_factory=list)  # list[CaseResult]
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
