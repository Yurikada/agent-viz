"""実運用初適用: Kaggle House Prices の nested-CV 比較を台帳へ取り込む。

1試行 = (grid設計 × モデル)、ケース = 15の外側fold (seed 0/4/42 × 5-fold)。
全試行が同一foldを使うため、ケース別ヒートマップがそのまま
「どのfoldでどのモデルが強いか」の層別ビューになる。

評価指標は log1p(SalePrice) 上の RMSE で、**小さいほど良い**
(higher_is_better=False)。

入力CSVの置き場所は --source で指定する。既定は環境変数
HOUSE_PRICES_CV_DIR、未設定ならこのファイルからの相対 demo/data/house-prices。

    .venv\\Scripts\\python.exe examples\\ingest_house_prices.py --source <DIR>

想定する入力:
  widen_grid_folds.csv    grid列が narrow / wide の2設計 × 4モデル × 15fold
  equal_density_folds.csv grid解像度を揃えた設計 × 4モデル × 15fold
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

MODEL_ORDER = ["LinearRegression", "Ridge", "Lasso", "ElasticNet"]

# grid設計ごとの由来と探索範囲。台帳のparamsに残して後から条件を復元できるようにする。
GRID_DESIGNS = {
    "narrow": {
        "origin": "published Kaggle notebook (E010)",
        "ridge_alpha": "0.1,1,10",
        "shrinkage_alpha": "0.0001,0.001,0.01",
        "l1_ratio": "0.2,0.5,0.8",
        "note": "Ridge alpha と ElasticNet l1_ratio が上端に張り付いた設計",
    },
    "wide": {
        "origin": "grid-edge fix (D001)",
        "ridge_alpha": "0.1,1,10,30,100,300,1000",
        "shrinkage_alpha": "0.0001,0.001,0.01",
        "l1_ratio": "0.2,0.5,0.8,0.9,0.95,1.0",
        "note": "端に張り付いた2つだけ拡張。解像度はモデル間で不揃いのまま",
    },
    "dense": {
        "origin": "equal grid resolution (E012)",
        "ridge_alpha": "0.1,0.3,1,3,10,30,100,300,1000",
        "shrinkage_alpha": "0.0001,0.0003,0.001,0.003,0.01",
        "l1_ratio": "0.2,0.5,0.8,0.9,0.95,1.0",
        "note": "全モデルのalpha gridを約3倍刻みに統一した公平な比較",
    },
}

COMMENTS = {
    ("narrow", "LinearRegression"): "正則化なし。学習RMSE最小・検証RMSE最大で過学習が最も大きい",
    ("narrow", "Ridge"): "L2。alpha=10を15/15 foldで選択＝gridの上端に張り付き",
    ("narrow", "Lasso"): "L1。alpha=0.001が14/15 foldでgrid中央。端問題なし",
    ("narrow", "ElasticNet"): "L1+L2。l1_ratio=0.8を12/15 foldで選択＝上端に張り付き",
    ("wide", "Ridge"): "alpha上限を1000まで拡張→30に着地。端は解消したが平均は悪化",
    ("wide", "ElasticNet"): "l1_ratioを自然境界1.0まで拡張→0.8/1.0/0.5に分散。平均は悪化",
    ("wide", "Lasso"): "grid変更なし。narrowと完全一致",
    ("wide", "LinearRegression"): "ハイパーパラメータなし。narrowと完全一致",
    ("dense", "ElasticNet"): "解像度統一後の首位。平均でもfold多数決でも初めてLassoを上回った",
    ("dense", "Lasso"): "alpha=0.0003を候補に加えた結果むしろ悪化。外側曲線の最小値は再現しなかった",
    ("dense", "Ridge"): "wideと同一選択に落ち着き、値も不変",
    ("dense", "LinearRegression"): "ハイパーパラメータなし。全設計で不変",
}


def case_id(seed, fold) -> str:
    """全試行で共通のケースID。ヒートマップの列をそろえるため書式を固定する。"""
    return f"s{int(seed):02d}_f{int(fold)}"


def build_trials(frame: pd.DataFrame, grid: str) -> list:
    """1つのgrid設計について、モデルごとに1試行を作る。"""
    records = []
    design = GRID_DESIGNS[grid]
    for model in MODEL_ORDER:
        block = frame[frame["model"] == model].sort_values(["outer_seed", "outer_fold"])
        if block.empty:
            continue
        fold_scores = {
            case_id(row.outer_seed, row.outer_fold): float(row.validation_rmse_log)
            for row in block.itertuples()
        }
        train_mean = float(block["train_rmse_log"].mean())
        validation_mean = float(block["validation_rmse_log"].mean())
        params = {"model": model, "grid_design": grid, **design}
        # 内側CVが実際に選んだ値。gridの端に張り付いたかを後から検証できるようにする。
        selected = block["best_alpha"].dropna().unique()
        if len(selected):
            params["selected_alpha"] = ",".join(
                str(v) for v in sorted(float(x) for x in selected)
            )
        if "best_l1_ratio" in block:
            ratios = block["best_l1_ratio"].dropna().unique()
            if len(ratios):
                params["selected_l1_ratio"] = ",".join(
                    str(v) for v in sorted(float(x) for x in ratios)
                )
        records.append(
            kaggle.from_cv(
                project=PROJECT,
                trial_name=f"{grid}__{model}",
                fold_scores=fold_scores,
                params=params,
                comment=COMMENTS.get((grid, model), ""),
                tags=[grid, model, "nested-cv", "B2"],
                # log RMSE は小さいほど良い
                higher_is_better=False,
                extra_metrics={
                    "train_rmse_mean": train_mean,
                    "worst_fold_rmse": float(block["validation_rmse_log"].max()),
                    "train_validation_gap": validation_mean - train_mean,
                    "nonzero_coefficients_mean": float(
                        block["nonzero_coefficient_count"].mean()
                    ),
                },
            )
        )
    return records


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE)
    parser.add_argument("--no-log", action="store_true", help="台帳へ記録せずレポートだけ作る")
    args = parser.parse_args()

    source = args.source
    widen = source / "widen_grid_folds.csv"
    dense = source / "equal_density_folds.csv"
    missing = [p.name for p in (widen, dense) if not p.exists()]
    if missing:
        raise SystemExit(
            f"入力CSVが見つからない: {', '.join(missing)} (--source {source})"
        )

    widen_frame = pd.read_csv(widen)
    dense_frame = pd.read_csv(dense)

    records = []
    for grid in ("narrow", "wide"):
        records += build_trials(widen_frame[widen_frame["grid"] == grid], grid)
    records += build_trials(dense_frame, "dense")

    print(f"trials: {len(records)}")
    for r in records:
        print(f"  {r.trial_name:<28} {r.primary_value:.6f}  cases={len(r.cases)}")

    out_dir = Path(__file__).resolve().parents[1] / "demo" / "out"
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / "house_prices_report.html"
    build_report(
        records,
        out,
        title="Kaggle House Prices — nested-CV model choice (lower is better)",
    )
    print(f"report -> {out}")

    if args.no_log:
        return
    ledger = TrialLedger(PROJECT)
    report_html = out.read_text(encoding="utf-8")
    for r in records:
        # 横断レポートは各runに同梱し、MLflow UIのアーティファクトビューから開けるようにする
        run_id = ledger.log_trial(r, report_html=report_html)
        print(f"  logged {r.trial_name} -> {run_id}")
    print(f"store -> {ledger.store_dir}")


if __name__ == "__main__":
    main()
