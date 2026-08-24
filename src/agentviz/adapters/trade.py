"""トレード戦略バックテストのアダプタ。

ケース = ウォークフォワードの窓（または期間・銘柄などの層）。
IS/OOS の対比は metrics["oos_score"] に載せると
build_report の汎化ギャップ散布図で CV vs LB と同型に扱われる。
QuantStats等のティアシートHTMLは ledger.log_trial(artifact_paths=...) で添付する。
"""

from __future__ import annotations

from ..schema import CaseResult, TrialRecord


def from_walkforward(
    project: str,
    trial_name: str,
    windows: dict | list,
    metrics: dict | None = None,
    primary_metric: str | None = None,
    params: dict | None = None,
    comment: str = "",
    tags: list | None = None,
    higher_is_better: bool = True,
) -> TrialRecord:
    """窓別スコアを1試行に変換する。

    windows: [1.2, 0.8, ...] / {"2020H1": 1.2, ...} /
             [{"window_id": "w1", "score": 1.2, "meta": {...}}, ...]
    metrics: 集計指標（sharpe, cagr, max_dd など）。省略時は窓平均を score_mean とする。
    """
    cases = _to_cases(windows)
    if not cases:
        raise ValueError("windows is empty")
    if metrics is None:
        metrics = {}
    metrics = dict(metrics)
    if not metrics:
        metrics["score_mean"] = sum(c.score for c in cases) / len(cases)
    if primary_metric is None:
        primary_metric = next(iter(metrics))
    return TrialRecord(
        project=project,
        domain="trade",
        trial_name=trial_name,
        primary_metric=primary_metric,
        metrics=metrics,
        params=params or {},
        cases=cases,
        comment=comment,
        tags=tags or [],
        higher_is_better=higher_is_better,
    )


def _to_cases(windows) -> list[CaseResult]:
    if isinstance(windows, dict):
        return [CaseResult(case_id=str(k), score=float(v)) for k, v in windows.items()]
    cases = []
    for i, w in enumerate(windows):
        if isinstance(w, dict):
            cases.append(
                CaseResult(
                    case_id=str(w.get("window_id", f"w{i:03d}")),
                    score=float(w["score"]),
                    meta=dict(w.get("meta", {})),
                )
            )
        else:
            cases.append(CaseResult(case_id=f"w{i:03d}", score=float(w)))
    return cases
