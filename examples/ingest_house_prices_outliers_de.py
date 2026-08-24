"""E016: Id=1299 の扱い、D（Huber）と E（Partial×面積の交互作用）を台帳へ入れる。

`ingest_house_prices_outliers.py` が E014 の A/B/C を載せたのに対し、こちらは
本人の「まだ決めない。D/E を先に測る」判断（2026-08-24）を受けた追加測定を載せる。
ケースは同じ15 outer foldなので、A〜E をヒートマップ上で直接並べられる。

- D は grid端追いを3回行ったあとの**確定測定**（huber_final_folds.csv）のみ載せる。
  端が開いたままの初回値（0.155705）は誤読を招くため台帳に入れない。
- log_trial するのは新規3試行のみ。A/B/C の6試行は登録済みで、再logは重複runを作る。
- レポートは A〜E 9試行を1枚に並べて生成する。

    .venv\\Scripts\\python.exe examples\\ingest_house_prices_outliers_de.py --source <DIR>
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

# 既存6試行（レポート用に読み直すだけで、logはしない）
ABC_VARIANTS = {
    "A_keep_all": ("除外なし", "-", "test Id=2550 への手がかりを残す"),
    "B_drop2_partial": ("GrLivArea>4000 かつ SaleCondition==Partial", "524, 1299",
                        "data_description の Partial 定義（査定時未完成）に根拠がある"),
    "C_drop4_area": ("GrLivArea>4000", "524, 692, 1183, 1299",
                     "正常な高額2行（745,000/755,000）も巻き込む"),
}

# 新規3試行
NEW_TRIALS = [
    # (csv, variant, model, rule, note)
    ("huber_final_folds.csv", "D_huber_keep_all", "Huber",
     "行は消さない。Huber損失＋L2で影響を減衰",
     "統合grid(alpha 30-3000, eps 1.35-5)の単一nested-CV。内側の選択は全fold内点。"
     "初回gridは端が開いており0.155705だった（E016）"),
    ("outlier_options_de_folds.csv", "E_partial_area_int", "ElasticNet",
     "行は消さない。GrLivArea×Partial の交互作用列を追加",
     "交互作用係数は負（割引を学習）。Id=2550 の予測が 874,510 まで下がる唯一の系統"),
    ("outlier_options_de_folds.csv", "E_partial_area_int", "Ridge",
     "行は消さない。GrLivArea×Partial の交互作用列を追加",
     "交互作用係数は負（割引を学習）。Id=2550 の予測は 640,781"),
]


def case_id(seed, fold) -> str:
    return f"s{int(seed):02d}_f{int(fold)}"


def to_record(frame, variant, model, rule, note, tag):
    block = frame[(frame.variant == variant) & (frame.model == model)]
    block = block.sort_values(["outer_seed", "outer_fold"])
    if block.empty:
        raise SystemExit(f"データが無い: {variant}/{model}")
    fold_scores = {
        case_id(r.outer_seed, r.outer_fold): float(r.rmse)
        for r in block.itertuples()
    }
    return kaggle.from_cv(
        project=PROJECT,
        trial_name=f"{variant}__{model}",
        fold_scores=fold_scores,
        params={
            "model": model,
            "outlier_variant": variant,
            "drop_rule": rule,
            "grid_design": "dense",
            "eval_design": "変更は学習側のみ。validationは全行",
            "n_train_min": int(block["n_train"].min()),
        },
        comment=note,
        tags=[variant, model, "outlier-handling", tag],
        higher_is_better=False,
        extra_metrics={
            "cv_mean_excl_1299": float(block["rmse_excl_1299"].mean()),
            "worst_fold_rmse": float(block["rmse"].max()),
        },
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE)
    parser.add_argument("--no-log", action="store_true")
    args = parser.parse_args()

    abc = pd.read_csv(args.source / "outlier_options_folds.csv")
    report_records = []
    for variant, (rule, dropped, note) in ABC_VARIANTS.items():
        for model in ["Ridge", "ElasticNet"]:
            report_records.append(to_record(abc, variant, model, rule, note, "E014"))

    new_records = []
    for csv, variant, model, rule, note in NEW_TRIALS:
        new_records.append(
            to_record(pd.read_csv(args.source / csv), variant, model, rule, note, "E016")
        )
    report_records.extend(new_records)

    for r in report_records:
        marker = "NEW " if r in new_records else "    "
        print(f"  {marker}{r.trial_name:<30} {r.primary_value:.6f}"
              f"  excl1299={r.metrics['cv_mean_excl_1299']:.6f}")

    out_dir = Path(__file__).resolve().parents[1] / "demo" / "out"
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / "house_prices_outliers_abcde_report.html"
    build_report(report_records, out,
                 title="House Prices — Id=1299 handling A-E (lower is better)")
    print(f"report -> {out}")

    if args.no_log:
        return
    ledger = TrialLedger(PROJECT)
    report_html = out.read_text(encoding="utf-8")
    for r in new_records:
        print(f"  logged {r.trial_name} -> {ledger.log_trial(r, report_html=report_html)}")


if __name__ == "__main__":
    main()
