# -*- coding: utf-8 -*-
"""E016: A〜E の判断ビューを1枚のレポートにまとめる。

当初は一回限りのHTML組み立てスクリプトだったが、3視点を道具側へ一般化した
（report.strata_means / strata_figure / metric_bar_figure、build_report の
pairs / strata / metric_views 引数）。ここに残るのはドメイン知識だけである:

- どのペアを比べるか（除外の効き・消す vs 頑健損失・交互作用の効き）
- どのケースが難fold3か（Id=1299 が validation に来る3fold）
- CV外の副作用として何を見るか（test Id=2550 の予測。基準線は1299の実売価）

    .venv\\Scripts\\python.exe examples\\report_house_prices_abcde_supplement.py
"""

from __future__ import annotations

import os
from pathlib import Path

import pandas as pd

from agentviz import build_report
from agentviz.adapters import kaggle

SOURCE = Path(
    os.environ.get(
        "HOUSE_PRICES_CV_DIR",
        Path(__file__).resolve().parents[1] / "demo" / "data" / "house-prices",
    )
)
OUT = (Path(__file__).resolve().parents[1] / "demo" / "out"
       / "house_prices_abcde_supplement.html")

HARD_FOLDS = ["s00_f1", "s04_f3", "s42_f3"]

# E014/E016 の全学習→test 測定値（experiment_log 参照）。CVには出ない副作用。
SIDE_EFFECTS = {
    # trial_name: (Id=2550予測, coef_GrLivArea)
    "A_keep_all__ElasticNet": (1_174_562, 0.0398),
    "A_keep_all__Ridge": (852_232, 0.0583),
    "B_drop2_partial__ElasticNet": (1_728_747, 0.1256),
    "B_drop2_partial__Ridge": (1_740_904, 0.0684),
    "C_drop4_area__ElasticNet": (1_729_125, 0.12275),
    "C_drop4_area__Ridge": (1_743_859, 0.06782),
    "D_huber_keep_all__Huber": (1_593_118, 0.0700),
    "E_partial_area_int__ElasticNet": (874_510, 0.1153),
    "E_partial_area_int__Ridge": (640_781, 0.0637),
}

PAIRS = [
    ("A_keep_all__ElasticNet", "B_drop2_partial__ElasticNet"),      # 除外の効き
    ("B_drop2_partial__ElasticNet", "D_huber_keep_all__Huber"),     # 消す vs 頑健損失
    ("A_keep_all__ElasticNet", "E_partial_area_int__ElasticNet"),   # 交互作用の効き
]


def case_id(seed, fold) -> str:
    return f"s{int(seed):02d}_f{int(fold)}"


def load_records():
    frames = [
        pd.read_csv(SOURCE / "outlier_options_folds.csv"),
        pd.read_csv(SOURCE / "outlier_options_de_folds.csv"),
        pd.read_csv(SOURCE / "huber_final_folds.csv"),
    ]
    records = []
    seen = set()
    for frame in frames:
        for (variant, model), block in frame.groupby(["variant", "model"]):
            name = f"{variant}__{model}"
            # de_folds には端が開いたままの初回D測定が含まれる。
            # Dの正は huber_final のみとし、初回Dは読み飛ばす。
            if variant == "D_huber_keep_all" and "best_alpha" not in frame.columns:
                continue
            if name in seen:
                continue
            seen.add(name)
            block = block.sort_values(["outer_seed", "outer_fold"])
            pred, coef = SIDE_EFFECTS.get(name, (None, None))
            extra = {} if pred is None else {
                "test_id2550_pred": pred, "coef_grlivarea": coef,
            }
            records.append(kaggle.from_cv(
                project="kaggle-house-prices",
                trial_name=name,
                fold_scores={case_id(r.outer_seed, r.outer_fold): float(r.rmse)
                             for r in block.itertuples()},
                params={"model": model, "outlier_variant": variant},
                higher_is_better=False,
                extra_metrics=extra,
            ))
    return records


def main() -> None:
    records = load_records()
    print(f"records: {len(records)}")
    build_report(
        records, OUT,
        title="House Prices — Id=1299/524 の扱い A〜E 補足ビュー（E016）",
        pairs=PAIRS,
        strata={"難fold3（1299がvalidationに来る）": HARD_FOLDS},
        metric_views=[{
            "metric": "test_id2550_pred",
            "title": "CV外の副作用: test Id=2550（1299のほぼ双子）への予測",
            "reference": 160_000,
            "reference_label": "1299の実売価 160,000",
            "color_metric": "coef_grlivarea",
        }],
    )
    print(f"report -> {OUT} ({OUT.stat().st_size/1e6:.1f} MB)")


if __name__ == "__main__":
    main()
