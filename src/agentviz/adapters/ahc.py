"""AHCローカルテスト結果のアダプタ。

対応形式（AtCoder\\ahc の自前ランナー実測形式）:
  1. results/*.json — 1回のテスト実行。env / summary / results[{seed, score, elapsed, ok}]
  2. experiments.jsonl — 1行=1実験。label / change / params / metrics / results_file / decision

experiments.jsonl の results_file は別端末の絶対パスであることがあるため、
results_dir を渡すとファイル名だけで解決し直す。
"""

from __future__ import annotations

import json
from pathlib import Path

from ..schema import CaseResult, TrialRecord


def from_results_json(
    path: str | Path,
    project: str,
    trial_name: str | None = None,
    comment: str = "",
    primary_metric: str = "total",
    tags: list | None = None,
) -> TrialRecord:
    """1回のローカルテスト実行(results/*.json)を1試行に変換する。"""
    path = Path(path)
    data = json.loads(path.read_text(encoding="utf-8"))
    cases = [
        CaseResult(
            case_id=f"seed_{r['seed']:04d}",
            score=float(r["score"]),
            meta={
                "elapsed": r.get("elapsed"),
                **({} if r.get("ok", True) else {"ok": False, "error": r.get("error", "")}),
            },
        )
        for r in data.get("results", [])
    ]
    return TrialRecord(
        project=project,
        domain="ahc",
        trial_name=trial_name or path.stem,
        primary_metric=primary_metric,
        metrics=_numeric(data.get("summary", {})),
        params=dict(data.get("env", {})),
        cases=cases,
        comment=comment,
        tags=tags or [],
        higher_is_better=data.get("objective", "max") == "max",
    )


def from_experiments_jsonl(
    path: str | Path,
    project: str,
    results_dir: str | Path | None = None,
    primary_metric: str = "total",
    higher_is_better: bool = True,
) -> tuple[list[TrialRecord], list[str]]:
    """experiments.jsonl 全体を試行リストへ変換する。

    戻り値は (records, errors)。パースできない行は errors に回して続行する。
    results_file が解決できた実験は per-seed ケースも取り込む。
    """
    path = Path(path)
    records: list[TrialRecord] = []
    errors: list[str] = []
    for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        line = line.strip()
        if not line:
            continue
        try:
            exp = json.loads(line)
            metrics = _numeric(exp.get("metrics", {}))
            cases = _load_cases(exp.get("results_file"), results_dir)
            if primary_metric not in metrics and cases:
                # metrics が空の行（中断実行など）は per-seed 結果から再計算して救済
                metrics.setdefault("total", sum(c.score for c in cases))
                metrics.setdefault("mean", metrics["total"] / len(cases))
            if primary_metric not in metrics:
                raise ValueError(f"metrics has no {primary_metric!r}")
            comment = " / ".join(
                s for s in (exp.get("change", ""), exp.get("reason", "")) if s
            )
            tags = [
                t
                for t in (exp.get("decision", ""), f"candidate:{exp.get('candidate', '')}")
                if t and not t.endswith(":—") and not t.endswith(":")
            ]
            records.append(
                TrialRecord(
                    project=project,
                    domain="ahc",
                    trial_name=str(exp.get("label", f"line{i}")),
                    primary_metric=primary_metric,
                    metrics=metrics,
                    params=dict(exp.get("params", {})),
                    cases=cases,
                    comment=comment,
                    tags=tags,
                    created_at=str(exp.get("timestamp", "")),
                    higher_is_better=higher_is_better,
                )
            )
        except Exception as e:  # 行単位で回復する
            errors.append(f"line {i}: {e}")
    return records, errors


def _load_cases(results_file, results_dir) -> list[CaseResult]:
    if not results_file:
        return []
    p = Path(results_file)
    if not p.exists() and results_dir is not None:
        p = Path(results_dir) / p.name
    if not p.exists():
        return []
    data = json.loads(p.read_text(encoding="utf-8"))
    return [
        CaseResult(case_id=f"seed_{r['seed']:04d}", score=float(r["score"]),
                   meta={"elapsed": r.get("elapsed")})
        for r in data.get("results", [])
    ]


def _numeric(d: dict) -> dict:
    return {k: v for k, v in d.items() if isinstance(v, (int, float)) and not isinstance(v, bool)}
