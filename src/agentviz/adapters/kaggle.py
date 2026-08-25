"""Kaggle CV/LB台帳のアダプタ。

ケース = fold（`from_cv`）または**ラベル**（`from_per_label`）。
指標が macro AUC / macro F1 のようにラベル別スコアの平均で定義されるコンペでは、
順位を動かすのは fold 間のばらつきではなくラベル間の落差なので、ケースをラベルに取る。

LBスコアは metrics["lb_score"] に載せ、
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


def from_per_label(
    project: str,
    trial_name: str,
    label_scores: dict,
    lb_score: float | None = None,
    params: dict | None = None,
    comment: str = "",
    tags: list | None = None,
    higher_is_better: bool = True,
    extra_metrics: dict | None = None,
    label_meta: dict | None = None,
    metric_name: str = "macro_auc",
) -> TrialRecord:
    """ラベル別スコアを1試行に変換する。ケース = ラベル。

    macro AUC / macro F1 のように**指標がラベル別スコアの単純平均**で定義される
    コンペ向け。`from_cv` と構造は同じだが、主指標を `cv_mean` と呼ばない:
    ラベル間の平均を「CVの平均」と読むと、fold間のばらつき（測定の揺れ）と
    ラベル間の落差（実力の差）を取り違える。動かせるのは後者である。

    label_scores: {"ACL": 0.782, "MCL": 0.580, ...}
    label_meta:   {"ACL": {"teacher_weight": 0.817, "n_pos": 24}, ...}
        ケースの meta に入る。教師の濃さや陽性数で層別する材料になる
        （strata_means の層定義は呼び出し側が持つ）。
    metric_name:  主指標の名前。macro F1 なら "macro_f1" など。
    """
    items = list(label_scores.items())
    if not items:
        raise ValueError("label_scores is empty")
    scores = [float(s) for _, s in items]
    mean = sum(scores) / len(scores)
    var = sum((s - mean) ** 2 for s in scores) / len(scores)
    metrics = {
        metric_name: mean,
        "label_std": var**0.5,
        "label_min": min(scores),
        "label_max": max(scores),
        **(extra_metrics or {}),
    }
    if lb_score is not None:
        metrics["lb_score"] = float(lb_score)
    meta = label_meta or {}
    return TrialRecord(
        project=project,
        domain="kaggle",
        trial_name=trial_name,
        primary_metric=metric_name,
        metrics=metrics,
        params=params or {},
        cases=[
            CaseResult(case_id=str(k), score=float(v), meta=dict(meta.get(k, {})))
            for k, v in items
        ],
        comment=comment,
        tags=tags or [],
        higher_is_better=higher_is_better,
    )
