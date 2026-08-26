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

    def test_case_resample_range_is_deterministic_and_brackets_the_mean(self):
        """ケースを引き直した散らばり。seed 固定なので同じ台帳から同じ値が出る。"""
        a = rec("A", {"c%d" % i: 0.5 for i in range(12)}, hib=True)
        b = rec("B", {"c%d" % i: 0.5 + 0.01 * i for i in range(12)}, hib=True)
        d1 = paired_diff([a, b], "A", "B")
        d2 = paired_diff([a, b], "A", "B")
        r = d1["case_resample_range"]
        assert r == d2["case_resample_range"]
        assert r[0] <= d1["mean"] <= r[1]
        assert d1["resamples_over"] == "cases"

    def test_case_resample_range_is_not_offered_as_a_significance_test(self):
        """**順位判定に使える形で出さない。**

        ここは以前 ci95 / ci_excludes_zero という名前で、0を跨ぐかどうかを
        順位の根拠にしていた。ケースは標本抽出の単位ではないので誤りだった。
        同じ差を複製するだけで幅が縮み、情報が増えないまま判定が反転する。
        その反例をここで固定する。
        """
        a = rec("A", {"c%d" % i: 0.50 for i in range(12)}, hib=True)
        b = rec("B", {"c%d" % i: 0.50 + (0.03 if i % 4 else -0.05)
                      for i in range(12)}, hib=True)
        one = paired_diff([a, b], "A", "B")

        # 同じ12個の差を5回複製する。情報は1つも増えていない。
        a5 = rec("A", {"c%d_%d" % (i, k): 0.50
                       for i in range(12) for k in range(5)}, hib=True)
        b5 = rec("B", {"c%d_%d" % (i, k): 0.50 + (0.03 if i % 4 else -0.05)
                       for i in range(12) for k in range(5)}, hib=True)
        five = paired_diff([a5, b5], "A", "B")

        assert five["mean"] == pytest.approx(one["mean"])       # 平均は同じ
        w1 = one["case_resample_range"][1] - one["case_resample_range"][0]
        w5 = five["case_resample_range"][1] - five["case_resample_range"][0]
        assert w5 < w1 * 0.6      # 幅だけがケース数で縮む＝有意性の根拠にならない

        # 誤用を招くフィールドを提供しないこと。注意書きは同梱すること。
        assert "ci95" not in one and "ci_excludes_zero" not in one
        assert "信頼区間ではない" in one["case_resample_caveat"]

    def test_case_resample_range_absent_when_a_single_case_cannot_support_one(self):
        a = rec("A", {"c1": 0.2}, hib=True)
        b = rec("B", {"c1": 0.1}, hib=True)
        assert paired_diff([a, b], "A", "B")["case_resample_range"] is None

    def test_diff_definition_names_the_actual_subtraction(self):
        """引き算の向きを返り値が名乗る。

        符号は「候補が良ければ負」に正規化しているので、**向きは指標で変わる**。
        軸名やドキュメントに「候補 − 基準」と書いてあったため、AUC（大きいほど
        良い）の比較で読み手が逆に解釈した。実際は基準 − 候補である。
        """
        lo_a = rec("A", {"c1": 0.20})           # 小さいほど良い
        lo_b = rec("B", {"c1": 0.15})
        lo = paired_diff([lo_a, lo_b], "A", "B")
        assert lo["higher_is_better"] is False
        assert lo["diff_definition"] == "候補 − 基準"
        assert lo["diffs"]["c1"] == pytest.approx(0.15 - 0.20)

        hi_a = rec("A", {"c1": 0.129}, hib=True)  # 大きいほど良い
        hi_b = rec("B", {"c1": 0.966}, hib=True)
        hi = paired_diff([hi_a, hi_b], "A", "B")
        assert hi["higher_is_better"] is True
        assert hi["diff_definition"] == "基準 − 候補"
        assert hi["diffs"]["c1"] == pytest.approx(0.129 - 0.966)
        # どちらの向きでも「負なら候補が良い」は保たれる
        assert lo["diffs"]["c1"] < 0 and hi["diffs"]["c1"] < 0
        assert lo["candidate_wins"] == 1 and hi["candidate_wins"] == 1

    def test_figure_axis_matches_the_diff_definition(self):
        """横軸の名前が実際の引き算と一致する（ここが嘘だと図が読めない）。"""
        a = rec("A", {"c1": 0.129, "c2": 0.5}, hib=True)
        b = rec("B", {"c1": 0.966, "c2": 0.4}, hib=True)
        fig = paired_diff_figure([a, b], "A", "B")
        assert fig.layout.xaxis.title.text.startswith("A − B")

    def test_cases_limits_the_aggregate_and_names_what_it_dropped(self):
        """集計を部分集合へ限れる。外したケースは必ず名前で返る。

        黙って落とすと「全ケースを見た」と読めてしまい、順位の主張として
        不正確になる。RSNAでは勾配の来ていない3ラベルの差がノイズなのに
        12ラベルの平均を薄めていた。
        """
        a = rec("A", {"c1": 0.20, "c2": 0.10, "noise": 0.90})
        b = rec("B", {"c1": 0.15, "c2": 0.05, "noise": 0.10})
        full = paired_diff([a, b], "A", "B")
        sub = paired_diff([a, b], "A", "B", ["c1", "c2"])
        assert full["n_cases"] == 3 and full["excluded_cases"] == []
        assert sub["n_cases"] == 2
        assert sub["excluded_cases"] == ["noise"] and sub["n_excluded"] == 1
        # noise を外すと平均は薄まらない
        assert abs(sub["mean"]) < abs(full["mean"])
        assert "noise" not in sub["diffs"]

    def test_cases_rejects_unknown_ids(self):
        a = rec("A", {"c1": 0.2})
        b = rec("B", {"c1": 0.1})
        with pytest.raises(ValueError):
            paired_diff([a, b], "A", "B", ["c1", "typo"])

    def test_cases_cannot_empty_the_aggregate(self):
        a = rec("A", {"c1": 0.2, "c2": 0.3})
        b = rec("B", {"c1": 0.1, "c2": 0.2})
        with pytest.raises(ValueError):
            paired_diff([a, b], "A", "B", [])

    def test_figure_keeps_excluded_cases_visible(self):
        """対象外は消さない。消すと何を外したか図から確認できなくなる。"""
        a = rec("A", {"c1": 0.20, "c2": 0.10, "noise": 0.90})
        b = rec("B", {"c1": 0.15, "c2": 0.05, "noise": 0.10})
        fig = paired_diff_figure([a, b], "A", "B", ["c1", "c2"])
        ys = [y for tr in fig.data for y in tr.y]
        assert "noise" in ys                      # 描かれている
        assert len(fig.data) == 2                 # 対象/対象外で別トレース
        assert "集計対象外" in fig.layout.title.text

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
