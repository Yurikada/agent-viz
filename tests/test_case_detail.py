"""ケース別詳細（生スコア）ビューの検査。

相対ヒートマップのケース内正規化で消える「ケースの絶対的な難易度」を、
並び順として目に入る形で出すのがこのビューの役割（視覚ハンドオフ実験の教訓）。
"""

import pytest

from agentviz import CaseResult, TrialRecord, build_report
from agentviz.report import case_detail_figure, case_detail_table, case_scores


def rec(name, cases, hib=False):
    return TrialRecord(
        project="p", domain="kaggle", trial_name=name,
        primary_metric="m", metrics={"m": 1.0},
        cases=[CaseResult(cid, s) for cid, s in cases],
        higher_is_better=hib,
    )


class TestCaseScores:
    def test_hardest_first_lower_is_better(self):
        # f2 は最良でも 0.5 → 一番難しい
        a = rec("a", [("f1", 0.10), ("f2", 0.50), ("f3", 0.20)])
        b = rec("b", [("f1", 0.12), ("f2", 0.60), ("f3", 0.15)])
        rows = case_scores([a, b])
        assert [r["case_id"] for r in rows] == ["f2", "f3", "f1"]
        assert rows[0]["best"] == 0.50
        assert rows[0]["worst"] == 0.60
        assert rows[0]["spread"] == pytest.approx(0.10)

    def test_hardest_first_higher_is_better(self):
        # hib=True では最良値が小さいケースが難しい
        a = rec("a", [("s1", 100.0), ("s2", 10.0)], hib=True)
        b = rec("b", [("s1", 90.0), ("s2", 12.0)], hib=True)
        rows = case_scores([a, b])
        assert [r["case_id"] for r in rows] == ["s2", "s1"]

    def test_missing_case_trial_is_none(self):
        a = rec("a", [("f1", 0.1), ("f2", 0.2)])
        b = rec("b", [("f1", 0.3)])  # f2 を持たない
        rows = case_scores([a, b])
        f2 = next(r for r in rows if r["case_id"] == "f2")
        assert f2["scores"] == {"a": 0.2, "b": None}
        assert f2["best"] == 0.2  # 欠測は難易度計算に入らない

    def test_empty_records_raise(self):
        with pytest.raises(ValueError):
            case_scores([])


class TestCaseDetailTable:
    def test_contains_raw_scores_and_best_highlight(self):
        a = rec("a", [("f1", 0.11111), ("f2", 0.5)])
        b = rec("b", [("f1", 0.33333), ("f2", 0.6)])
        html_out = case_detail_table([a, b])
        assert "0.11111" in html_out
        assert "0.33333" in html_out
        assert "bestcell" in html_out
        assert "小さいほど良い指標" in html_out

    def test_max_rows_states_omission(self):
        cases = [(f"f{i:02d}", 0.1 + i * 0.01) for i in range(10)]
        a = rec("a", cases)
        html_out = case_detail_table([a], max_rows=3)
        assert "上位3ケースを表示" in html_out
        assert "残り7件は省略" in html_out
        # 難しい順の先頭 = 最良値最大の f09
        assert html_out.index("f09") < html_out.index("f08")

    def test_figure_traces_and_order(self):
        a = rec("a", [("f1", 0.10), ("f2", 0.50)])
        b = rec("b", [("f1", 0.12), ("f2", 0.60)])
        fig = case_detail_figure([a, b])
        # 範囲線1本 + 試行2本
        assert len(fig.data) == 3
        assert {t.name for t in fig.data[1:]} == {"a", "b"}
        # 難しいケースが上（plotlyは下から積むため配列は逆順）
        assert list(fig.layout.yaxis.categoryarray) == ["f1", "f2"]
        assert fig.layout.xaxis.type != "log"  # 比10倍以内は線形軸

    def test_figure_log_axis_for_orders_of_magnitude(self):
        a = rec("a", [("f1", 0.1), ("f2", 0.2)])
        z = rec("zero-like", [("f1", 4.4), ("f2", 4.5)])
        fig = case_detail_figure([a, z])
        assert fig.layout.xaxis.type == "log"
        assert "対数軸" in fig.layout.xaxis.title.text

    def test_legend_sits_above_plot_area(self):
        # 下置き凡例は折返し時にプロット下部の行と軸を侵食する（パネルで実際に起きた）
        recs = [rec(f"t{i}", [("f1", 0.1 + i * 0.01), ("f2", 0.2)]) for i in range(5)]
        fig = case_detail_figure(recs)
        assert fig.layout.legend.y >= 1.0
        assert fig.layout.legend.yanchor == "bottom"

    def test_figure_none_without_cases(self):
        assert case_detail_figure([rec("a", [])]) is None

    def test_build_report_includes_section(self):
        a = rec("a", [("f1", 0.1)])
        b = rec("b", [("f1", 0.2)])
        page = build_report([a, b])
        assert "ケース別詳細（生スコア）" in page
        assert "bestcell" in page

    def test_build_report_without_cases_shows_note(self):
        a = rec("a", [])
        b = rec("b", [])
        page = build_report([a, b])
        assert "3b. ケース別詳細" in page
        assert "ケース情報なし" in page
