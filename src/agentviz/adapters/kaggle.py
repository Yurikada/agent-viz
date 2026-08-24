"""Kaggle CV/LB台帳のアダプタ。

ケース = fold。LBスコアは metrics["lb_score"] に載せ、
build_report が汎化ギャップ（CV vs LB）散布図を自動で描く。
"""

from __future__ import annotations

from ..schema import CaseResult, TrialRecord


def from_cv(
    project: str,
    trial_name: str,
    fold_scores: dict | list,
    lb_score: float | None = None,
    params: dict | None = None,
    comment: str = "",
    tags: list | None = None,
    higher_is_better: bool = True,
    extra_metrics: dict | None = None,
) -> TrialRecord:
    """fold別CVスコア（と任意のLBスコア）を1試行に変換する。

    fold_scores: [0.81, 0.79, ...] または {"fold_0": 0.81, ...}
    """
    if isinstance(fold_scores, dict):
        items = list(fold_scores.items())
    else:
        items = [(f"fold_{i}", s) for i, s in enumerate(fold_scores)]
    if not items:
        raise ValueError("fold_scores is empty")
    scores = [float(s) for _, s in items]
    mean = sum(scores) / len(scores)
    var = sum((s - mean) ** 2 for s in scores) / len(scores)
    metrics = {"cv_mean": mean, "cv_std": var**0.5, **(extra_metrics or {})}
    if lb_score is not None:
        metrics["lb_score"] = float(lb_score)
    return TrialRecord(
        project=project,
        domain="kaggle",
        trial_name=trial_name,
        primary_metric="cv_mean",
        metrics=metrics,
        params=params or {},
        cases=[CaseResult(case_id=str(k), score=float(s)) for k, s in items],
        comment=comment,
        tags=tags or [],
        higher_is_better=higher_is_better,
    )
