"""能力棚卸（capability_inventory.py）用の生存確認。

資格情報・ネットワーク・ファイル書込みを一切使わず、
パッケージのimportとスキーマの往復だけで「すぐ動くか」を判定する。
"""

import sys


def main() -> int:
    from agentviz import CaseResult, TrialRecord, build_replay, build_report
    from agentviz.ledger import DEFAULT_STORE

    rec = TrialRecord(
        project="probe", domain="generic", trial_name="p0",
        primary_metric="m", metrics={"m": 1.0},
        cases=[CaseResult("c0", 1.0)],
    )
    rec2 = TrialRecord.from_json(rec.to_json())
    assert rec2.to_dict() == rec.to_dict()
    assert "plotly" in build_report([rec2]).lower()
    assert "sl" in build_replay(["<svg/>"])
    store = "store あり" if DEFAULT_STORE.exists() else "store 未作成"
    print(f"agentviz import/schema/report/replay OK ({store})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
