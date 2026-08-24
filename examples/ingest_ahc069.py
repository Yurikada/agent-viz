"""実データ統合チェック: AtCoder\\ahc\\ahc069 の experiments.jsonl を取り込む。

AtCoder リポジトリへは読み取りのみ。出力は agent-viz 側 (demo/out) に置く。
"""

from pathlib import Path

from agentviz import build_report
from agentviz.adapters import ahc

AHC069 = Path.home() / "dev" / "Projects" / "AtCoder" / "ahc" / "ahc069"
LAST_N = 25


def main():
    records, errors = ahc.from_experiments_jsonl(
        AHC069 / "experiments.jsonl",
        project="ahc069",
        results_dir=AHC069 / "results",
        primary_metric="total",
    )
    print(f"parsed: {len(records)} trials, errors: {len(errors)}")
    for e in errors[:5]:
        print("  ", e)
    with_cases = [r for r in records if r.cases]
    print(f"with per-seed cases: {len(with_cases)}")

    out = Path(__file__).resolve().parents[1] / "demo" / "out" / "ahc069_report.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    tail = records[-LAST_N:]
    build_report(tail, out, title=f"ahc069 — last {len(tail)} trials")
    print(f"report -> {out}")


if __name__ == "__main__":
    main()
