"""層別平均・任意メトリクスビュー・build_reportの明示指定のテスト。

House Prices E016 の判断で使った3視点（指定ペア差・層別・CV外の副作用）を
一回限りのスクリプトから道具側へ移した。層の定義とメトリクスの意味は
ドメイン知識なので呼び出し側が持ち、道具は形だけを提供する。
"""

import pytest

from agentviz import CaseResult, TrialRecord, build_report
from agentviz.report import metric_bar_figure, strata_figure, strata_means


def rec(name, scores, hib=False, extra=None):
    """scores: {case_id: score}。既定は小さいほど良い（RMSE想定）。"""
    metrics = {"cv_mean": sum(scores.values()) / len(scores)}
    metrics.update(extra or {})
    return TrialRecord(
        project="p", domain="kaggle", trial_name=name,
        primary_metric="cv_mean",
        metrics=metrics,
        cases=[CaseResult(case_id=k, score=v) for k, v in scores.items()],
        higher_is_better=hib,
    )


class TestStrataMeans:
    def test_means_and_auto_rest(self):
        a = rec("A", {"c1": 0.2, "c2": 0.1, "c3": 0.3})
        rows = strata_means([a], {"難": ["c3"]}, rest_label="残り")
        by = {(r["trial"], r["stratum"]): r for r in rows}
        assert by[("A", "難")]["mean"] == pytest.approx(0.3)
        assert by[("A", "残り")]["mean"] == pytest.approx(0.15)
        assert by[("A", "残り")]["n_cases"] == 2

    def test_no_rest_when_fully_covered(self):
        a = rec("A", {"c1": 0.2, "c2": 0.1})
        rows = strata_means([a], {"x": ["c1"], "y": ["c2"]})
        assert {r["stratum"] for r in rows} == {"x", "y"}

    def test_overlapping_strata_raise(self):
        a = rec("A", {"c1": 0.2})
        with pytest.raises(ValueError, match="both"):
            strata_means([a], {"x": ["c1"], "y": ["c1"]})

    def test_stratum_matching_nothing_raises(self):
        """typoした層が空のまま静かに消えると、無いことに気づけない。"""
        a = rec("A", {"c1": 0.2})
        with pytest.raises(ValueError, match="matches no case"):
            strata_means([a], {"typo": ["c9"]})

    def test_rank_reversal_is_visible(self):
        """E013の構図: 全体平均の順位と層内の順位が逆になるケース。"""
        en = rec("EN", {"hard": 0.216, "easy": 0.123})
        ridge = rec("Ridge", {"hard": 0.213, "easy": 0.126})
        rows = strata_means([en, ridge], {"難": ["hard"]})
        by = {(r["trial"], r["stratum"]): r["mean"] for r in rows}
        assert by[("EN", "その他")] < by[("Ridge", "その他")]
        assert by[("Ridge", "難")] < by[("EN", "難")]


class TestStrataFigure:
    def test_best_trial_on_top(self):
        """plotlyの横棒は下から積むため、総合最良は末尾（＝最上段）に来る。"""
        good = rec("good", {"c1": 0.1, "c2": 0.1})
        bad = rec("bad", {"c1": 0.2, "c2": 0.2})
        fig = strata_figure([bad, good], {"x": ["c1"]})
        assert list(fig.data[0].y)[-1] == "good"

    def test_legend_carries_case_counts(self):
        a = rec("A", {"c1": 0.2, "c2": 0.1, "c3": 0.3})
        fig = strata_figure([a], {"難": ["c3"]}, rest_label="残り")
        names = {trace.name for trace in fig.data}
        assert "難（n=1）" in names
        assert "残り（n=2）" in names


class TestMetricBarFigure:
    def test_values_and_missing_records_skipped(self):
        a = rec("A", {"c1": 0.1}, extra={"pred_2550": 1_174_562})
        b = rec("B", {"c1": 0.1}, extra={"pred_2550": 1_728_747})
        c = rec("C", {"c1": 0.1})   # メトリクスなし → 出さない
        fig = metric_bar_figure([a, b, c], "pred_2550")
        assert list(fig.data[0].y) == ["A", "B"]
        assert list(fig.data[0].x) == [1_174_562, 1_728_747]

    def test_all_missing_raises(self):
        a = rec("A", {"c1": 0.1})
        with pytest.raises(ValueError, match="no record has metric"):
            metric_bar_figure([a], "nope")

    def test_reference_line_present(self):
        a = rec("A", {"c1": 0.1}, extra={"pred": 1_000_000})
        fig = metric_bar_figure([a], "pred", reference=160_000,
                                reference_label="実売価")
        assert fig.layout.shapes   # add_vline はshapeとして入る

    def test_color_metric_sets_marker(self):
        a = rec("A", {"c1": 0.1}, extra={"pred": 1.0, "coef": 0.04})
        b = rec("B", {"c1": 0.1}, extra={"pred": 2.0, "coef": 0.13})
        fig = metric_bar_figure([a, b], "pred", color_metric="coef")
        assert list(fig.data[0].marker.color) == [0.04, 0.13]


class TestBuildReportExtras:
    def make_records(self):
        return [
            rec("A", {"c1": 0.2, "c2": 0.1}, extra={"pred": 1.0}),
            rec("B", {"c1": 0.15, "c2": 0.12}, extra={"pred": 2.0}),
        ]

    def test_pairs_section_rendered(self):
        page = build_report(self.make_records(), pairs=[("A", "B")])
        assert "指定ペアの差（A → B）" in page

    def test_strata_section_rendered(self):
        page = build_report(self.make_records(), strata={"難": ["c1"]})
        assert "層別平均" in page

    def test_metric_view_section_rendered(self):
        page = build_report(
            self.make_records(),
            metric_views=[{"metric": "pred", "title": "CV外の副作用",
                           "reference": 0.5}],
        )
        assert "CV外の副作用" in page

    def test_unknown_pair_raises(self):
        with pytest.raises(ValueError, match="unknown trial"):
            build_report(self.make_records(), pairs=[("A", "nope")])

    def test_plain_report_unchanged(self):
        page = build_report(self.make_records())
        assert "指定ペアの差" not in page
        assert "層別平均" not in page
