"""E014: Id=1299 の扱い A/B/C を試行として台帳へ入れる。

`ingest_house_prices.py` がモデル選択の比較を載せたのに対し、こちらは
**その手前にある外れ値の扱い**を載せる。ケースは同じ15 outer foldなので、
ヒートマップ上で両者を並べて見られる。

公平比較の要: 除外は各外側foldの学習側にだけ適用され、評価は常に元の
validation全行で行われている（`12_outlier_options.py` の設計）。したがって
A/B/C のスコアは同一の採点対象の上で直接比較できる。

    .venv\\Scripts\\python.exe examples\\ingest_house_prices_outliers.py --source <DIR>
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path

import pandas as pd

from agentviz import TrialLedger, build_report
from agentviz.adapters import kaggle

PROJECT = "kaggle-house-prices"

DEFAULT_SOURCE = Path(
    os.environ.get(
        "HOUSE_PRICES_CV_DIR",
        Path(__file__).resolve().parents[1] / "demo" / "data" / "house-prices",
    )
)

VARIANTS = {
    "A_keep_all": {
        "rule": "除外なし",
        "dropped": "-",
        "note": "test Id=2550 への手がかりを残す",
    },
    "B_drop2_partial": {
        "rule": "GrLivArea>4000 かつ SaleCondition==Partial",
        "dropped": "524, 1299",
        "note": "data_description の Partial 定義（査定時未完成）に根拠がある",
    },
    "C_drop4_area": {
        "rule": "GrLivArea>4000",
        "dropped": "524, 692, 1183, 1299",
        "note": "正常な高額2行（745,000/755,000）も巻き込む",
    },
}


def case_id(seed, fold) -> str:
    return f"s{int(seed):02d}_f{int(fold)}"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE)
    parser.add_argument("--no-log", action="store_true")
    args = parser.parse_args()

    path = args.source / "outlier_options_folds.csv"
    if not path.exists():
        raise SystemExit(f"入力CSVが見つからない: {path}")
    frame = pd.read_csv(path)

    records = []
    for variant, meta in VARIANTS.items():
        for model in ["Ridge", "ElasticNet"]:
            block = frame[(frame.variant == variant) & (frame.model == model)]
            block = block.sort_values(["outer_seed", "outer_fold"])
            if block.empty:
                continue
            fold_scores = {
                case_id(r.outer_seed, r.outer_fold): float(r.rmse)
                for r in block.itertuples()
            }
            records.append(
                kaggle.from_cv(
                    project=PROJECT,
                    trial_name=f"{variant}__{model}",
                    fold_scores=fold_scores,
                    params={
                        "model": model,
                        "outlier_variant": variant,
                        "drop_rule": meta["rule"],
                        "dropped_ids": meta["dropped"],
                        "grid_design": "dense",
                        "eval_design": "除外は学習側のみ。validationは全行",
                        "n_train_min": int(block["n_train"].min()),
                    },
                    comment=meta["note"],
                    tags=[variant, model, "outlier-handling", "E014"],
                    higher_is_better=False,
                    extra_metrics={
                        # 1299 自身を採点から抜いた値。改善が他の行への
                        # 波及なのか、1299が当たっただけなのかを分ける。
                        "cv_mean_excl_1299": float(block["rmse_excl_1299"].mean()),
                        "worst_fold_rmse": float(block["rmse"].max()),
                    },
                )
            )

    print(f"trials: {len(records)}")
    for r in records:
        print(f"  {r.trial_name:<28} {r.primary_value:.6f}"
              f"  excl1299={r.metrics['cv_mean_excl_1299']:.6f}")

    out_dir = Path(__file__).resolve().parents[1] / "demo" / "out"
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / "house_prices_outliers_report.html"
    build_report(records, out,
                 title="House Prices — Id=1299 handling (lower is better)")
    print(f"report -> {out}")

    if args.no_log:
        return
    ledger = TrialLedger(PROJECT)
    report_html = out.read_text(encoding="utf-8")
    for r in records:
        print(f"  logged {r.trial_name} -> {ledger.log_trial(r, report_html=report_html)}")


if __name__ == "__main__":
    main()
