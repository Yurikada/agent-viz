"""AHC風の合成データで台帳→レポート→MLflow記録の一連動作を確認するデモ。

実行:
    .venv\\Scripts\\python.exe demo\\generate_demo.py
確認:
    .venv\\Scripts\\python.exe -m mlflow ui --backend-store-uri <store>
    demo/out/report.html をブラウザで開く
"""

import argparse
import random
from pathlib import Path

from agentviz import CaseResult, TrialLedger, TrialRecord, build_report

TRIALS = [
    ("t01_greedy", 1.00, "貪欲ベースライン"),
    ("t02_anneal", 1.18, "焼きなまし導入 (temp 3.0->0.1)"),
    ("t03_neigh2", 1.15, "近傍2種目追加 — 大seedで劣化"),
    ("t04_neigh2_fix", 1.27, "近傍2の適用条件を修正"),
    ("t05_time09", 1.29, "時間配分 0.9 へ"),
    ("t06_beam_hybrid", 1.24, "序盤ビーム併用 — 小seedのみ改善"),
    ("t07_param_opt", 1.33, "Optuna で温度・近傍比率を最適化"),
]

SEEDS = [f"seed_{i:04d}" for i in range(30)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--no-log", action="store_true",
                        help="台帳へ記録せずレポートだけ作る（再logは重複runを作るため）")
    args = parser.parse_args()

    rng = random.Random(42)
    out_dir = Path(__file__).parent / "out"
    out_dir.mkdir(exist_ok=True)

    ledger = None if args.no_log else TrialLedger("ahc-demo")
    base = {s: rng.uniform(800, 1600) * (1 + i % 5) for i, s in enumerate(SEEDS)}

    records = []
    for name, mult, comment in TRIALS:
        cases = []
        for s in SEEDS:
            noise = rng.gauss(1.0, 0.05)
            m = mult
            # ドメインらしい癖: 一部試行は特定のseed層だけ強い/弱い
            idx = int(s.split("_")[1])
            if name == "t03_neigh2" and idx >= 20:
                m *= 0.82
            if name == "t06_beam_hybrid":
                m *= 1.12 if idx < 10 else 0.95
            cases.append(CaseResult(case_id=s, score=base[s] * m * noise))
        total = sum(c.score for c in cases)
        rec = TrialRecord(
            project="ahc-demo",
            domain="ahc",
            trial_name=name,
            primary_metric="total_score",
            metrics={"total_score": round(total, 1), "mean_score": round(total / len(cases), 1)},
            params={"trial_mult": mult},
            cases=cases,
            comment=comment,
            tags=["demo"],
        )
        records.append(rec)
        if ledger is not None:
            report = build_report(records, title="ahc-demo progress")
            run_id = ledger.log_trial(rec, report_html=report)
            print(f"logged {name}: total={total:,.0f} run_id={run_id}")

    out = out_dir / "report.html"
    build_report(records, out, title="ahc-demo progress")
    print(f"report -> {out}")
    if ledger is not None:
        print(f"tracking -> {ledger.tracking_uri}")


if __name__ == "__main__":
    main()
