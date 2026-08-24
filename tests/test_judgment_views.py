"""判断支援ビューのテスト。

ヒートマップはケース内で正規化するため「2試行の差」と「決定間の効き幅」を
出せない。今日のHouse Pricesの判断はその2つで決まったので、部品として足した。
"""

import pytest

from agentviz import CaseResult, TrialRecord
from agentviz.report import (
    decision_leverage,
    decision_leverage_figure,
    paired_diff,
    paired_diff_figure,
)


def rec(name, scores, hib=False):
    """scores: {case_id: score}。既定は小さいほど良い（RMSE想定）。"""
    return TrialRecord(
        project="p", domain="kaggle", trial_name=name,
        primary_metric="cv_mean",
        metrics={"cv_mean": sum(scores.values()) / len(scores)},
        cases=[CaseResult(case_id=k, score=v) for k, v in scores.items()],
        higher_is_better=hib,
    )


class TestPairedDiff:
    def test_lower_is_better_sign(self):
        """候補が良いケースは負になる（指標の向きに関わらず）。"""
        a = rec("A", {"c1": 0.20, "c2": 0.10})
        b = rec("B", {"c1": 0.15, "c2": 0.12})
        d = paired_diff([a, b], "A", "B")
        assert d["diffs"]["c1"] == pytest.approx(-0.05)   # Bが良い
        assert d["diffs"]["c2"] == pytest.approx(+0.02)   # Aが良い
        assert d["candidate_wins"] == 1
        assert d["baseline_wins"] == 1

    def test_higher_is_better_sign_is_flipped(self):
        a = rec("A", {"c1": 100.0}, hib=True)
        b = rec("B", {"c1": 120.0}, hib=True)
        d = paired_diff([a, b], "A", "B")
        # スコアは増えたが、良くなったので負
        assert d["diffs"]["c1"] == pytest.approx(-20.0)
        assert d["candidate_wins"] == 1

    def test_mean_and_majority_can_disagree(self):
        """実際にHouse Pricesで起きた状態。平均だけ見ると順位を誤る。"""
        a = rec("A", {"c1": 0.10, "c2": 0.10, "c3": 0.10})
        # 候補は2ケースでわずかに負け、1ケースで大きく勝つ
        b = rec("B", {"c1": 0.101, "c2": 0.101, "c3": 0.080})
        d = paired_diff([a, b], "A", "B")
        assert d["mean"] < 0                 # 平均では候補が良い
        assert d["baseline_wins"] > d["candidate_wins"]   # 多数決では負け
        assert d["agrees"] is False

    def test_agrees_when_consistent(self):
        a = rec("A", {"c1": 0.20, "c2": 0.20})
        b = rec("B", {"c1": 0.15, "c2": 0.16})
        d = paired_diff([a, b], "A", "B")
        assert d["mean"] < 0 and d["candidate_wins"] == 2
        assert d["agrees"] is True

    def test_ties_counted(self):
        a = rec("A", {"c1": 0.10, "c2": 0.20})
        b = rec("B", {"c1": 0.10, "c2": 0.15})
        d = paired_diff([a, b], "A", "B")
        assert d["ties"] == 1
        assert d["candidate_wins"] == 1

    def test_only_shared_cases_are_used(self):
        a = rec("A", {"c1": 0.10, "c2": 0.20})
        b = rec("B", {"c2": 0.15, "c3": 0.30})
        d = paired_diff([a, b], "A", "B")
        assert d["cases"] == ["c2"]
        assert d["n_cases"] == 1

    def test_no_shared_cases_raises(self):
        a = rec("A", {"c1": 0.10})
        b = rec("B", {"c9": 0.10})
        with pytest.raises(ValueError, match="share no cases"):
            paired_diff([a, b], "A", "B")

    def test_unknown_trial_raises(self):
        a = rec("A", {"c1": 0.10})
        with pytest.raises(ValueError, match="unknown trial"):
            paired_diff([a], "A", "nope")

    def test_figure_builds_and_flags_disagreement(self):
        a = rec("A", {"c1": 0.10, "c2": 0.10, "c3": 0.10})
        b = rec("B", {"c1": 0.101, "c2": 0.101, "c3": 0.080})
        fig = paired_diff_figure([a, b], "A", "B")
        assert "平均と多数決が逆" in fig.layout.title.text
        # ケースは差の昇順（候補が最も勝つものが先頭）
        assert list(fig.data[0].y)[0] == "c3"


class TestDecisionLeverage:
    def test_ranked_by_spread(self):
        groups = {
            "モデル選択": [rec("EN", {"c1": 0.1417}), rec("Ridge", {"c1": 0.1436})],
            "外れ値の扱い": [rec("A", {"c1": 0.1417}), rec("B", {"c1": 0.1365})],
        }
        rows = decision_leverage(groups)
        assert rows[0]["decision"] == "外れ値の扱い"
        assert rows[0]["leverage"] == pytest.approx(0.0052, abs=1e-4)
        assert rows[1]["leverage"] == pytest.approx(0.0019, abs=1e-4)

    def test_best_respects_metric_direction(self):
        lower = {"d": [rec("A", {"c1": 0.2}), rec("B", {"c1": 0.1})]}
        assert decision_leverage(lower)[0]["best"] == pytest.approx(0.1)
        higher = {"d": [rec("A", {"c1": 0.2}, hib=True),
                        rec("B", {"c1": 0.1}, hib=True)]}
        assert decision_leverage(higher)[0]["best"] == pytest.approx(0.2)

    def test_empty_groups_are_skipped(self):
        assert decision_leverage({"a": [], "b": [rec("X", {"c1": 1.0})]}) == [
            {"decision": "b", "leverage": 0.0, "best": 1.0,
             "n_options": 1, "options": ["X"]}
        ]

    def test_figure_none_when_empty(self):
        assert decision_leverage_figure({}) is None

    def test_figure_puts_largest_on_top(self):
        groups = {
            "小さい決定": [rec("A", {"c1": 0.10}), rec("B", {"c1": 0.101})],
            "大きい決定": [rec("C", {"c1": 0.10}), rec("D", {"c1": 0.20})],
        }
        fig = decision_leverage_figure(groups)
        # plotly の横棒は下から積むため、最大は配列の末尾に来る
        assert list(fig.data[0].y)[-1] == "大きい決定"
