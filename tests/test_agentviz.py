import pytest

from agentviz import CaseResult, SchemaError, TrialLedger, TrialRecord, build_report
from agentviz.report import case_heatmap_figure


def make_record(name="t01", score=100.0, comment="baseline"):
    return TrialRecord(
        project="demo",
        domain="ahc",
        trial_name=name,
        primary_metric="total_score",
        metrics={"total_score": score, "elapsed_sec": 1.2},
        params={"start_temp": 3.0, "end_temp": 0.1},
        cases=[
            CaseResult(case_id="seed_0000", score=score * 0.4),
            CaseResult(case_id="seed_0001", score=score * 0.6),
        ],
        comment=comment,
        tags=["annealing"],
        git_commit="deadbeef",
    )


class TestSchema:
    def test_roundtrip(self):
        r = make_record()
        r2 = TrialRecord.from_json(r.to_json())
        assert r2.to_dict() == r.to_dict()
        assert isinstance(r2.cases[0], CaseResult)

    def test_invalid_domain(self):
        with pytest.raises(SchemaError, match="domain"):
            TrialRecord(
                project="p", domain="nope", trial_name="t",
                primary_metric="m", metrics={"m": 1},
            )

    def test_primary_metric_missing(self):
        with pytest.raises(SchemaError, match="primary_metric"):
            TrialRecord(
                project="p", domain="generic", trial_name="t",
                primary_metric="missing", metrics={"m": 1},
            )

    def test_duplicate_case(self):
        with pytest.raises(SchemaError, match="duplicate"):
            TrialRecord(
                project="p", domain="generic", trial_name="t",
                primary_metric="m", metrics={"m": 1},
                cases=[CaseResult("a", 1.0), CaseResult("a", 2.0)],
            )


class TestLedger:
    def test_log_and_fetch(self, tmp_path):
        ledger = TrialLedger("demo", store_dir=tmp_path)
        r1 = make_record("t01", 100.0)
        r2 = make_record("t02", 120.0, comment="neighborhood v2")
        ledger.log_trial(r1)
        ledger.log_trial(r2, report_html="<html>ok</html>")
        got = ledger.fetch_trials()
        assert [g.trial_name for g in got] == ["t01", "t02"]
        assert got[1].comment == "neighborhood v2"
        assert got[1].cases[0].score == pytest.approx(120.0 * 0.4)

    def test_archive_hides_reversibly(self, tmp_path):
        ledger = TrialLedger("demo", store_dir=tmp_path)
        ledger.log_trial(make_record("t01", 100.0))
        ledger.log_trial(make_record("t02", 120.0))
        assert ledger.set_archived("t01") == 1
        # 既定ビューから消えるが、履歴としては残る
        assert [g.trial_name for g in ledger.fetch_trials()] == ["t02"]
        assert [g.trial_name for g in ledger.fetch_trials(include_archived=True)] \
            == ["t01", "t02"]
        # limitはフィルタ後に適用される（アーカイブ分で件数が欠けない）
        assert [g.trial_name for g in ledger.fetch_trials(limit=1)] == ["t02"]
        # 復帰できる
        ledger.set_archived("t01", archived=False)
        assert [g.trial_name for g in ledger.fetch_trials()] == ["t01", "t02"]

    def test_archive_unknown_name_returns_zero(self, tmp_path):
        ledger = TrialLedger("demo", store_dir=tmp_path)
        ledger.log_trial(make_record("t01", 100.0))
        assert ledger.set_archived("nope") == 0


class TestReport:
    def test_build_report(self, tmp_path):
        records = [make_record(f"t{i:02d}", 100.0 + i * 10) for i in range(3)]
        out = tmp_path / "report.html"
        page = build_report(records, out, title="demo report")
        assert out.exists()
        assert "plotly" in page.lower()
        assert "t02" in page
        assert "seed_0001" in page

    def test_empty_raises(self):
        with pytest.raises(ValueError):
            build_report([])


class TestCaseHeatmap:
    """z はケース内で正規化されるため、生スコアは customdata で併走させる。

    これが無いとケース自体の難易度（絶対水準）がレポートから消え、
    「どのケースが難しいか」を後から読み取れなくなる。
    """

    def test_customdata_carries_raw_score_and_case_best(self):
        records = [make_record(f"t{i:02d}", 100.0 + i * 10) for i in range(3)]
        fig = case_heatmap_figure(records, hib=True)
        heatmap = fig.data[0]
        assert list(heatmap.y) == ["seed_0000", "seed_0001"]

        # seed_0000 行: 生スコアは 40 / 44 / 48、ケース内最良は 48
        raw_row = [cell[0] for cell in heatmap.customdata[0]]
        best_row = [cell[1] for cell in heatmap.customdata[0]]
        assert raw_row == pytest.approx([40.0, 44.0, 48.0])
        assert best_row == pytest.approx([48.0] * 3)

        # 正規化後の z は行ごとに best=100 へ揃うので、絶対水準は z からは読めない
        assert max(heatmap.z[0]) == pytest.approx(100.0)
        assert max(heatmap.z[1]) == pytest.approx(100.0)
        # 生スコアの水準は行ごとに違う（40台 vs 60台）ことが customdata から分かる
        assert max(cell[0] for cell in heatmap.customdata[1]) == pytest.approx(72.0)

    def test_hovertemplate_exposes_absolute_values(self):
        records = [make_record("t01", 100.0)]
        fig = case_heatmap_figure(records, hib=True)
        template = fig.data[0].hovertemplate
        assert "customdata[0]" in template
        assert "customdata[1]" in template

    def test_lower_is_better_uses_min_as_case_best(self):
        records = [make_record(f"t{i:02d}", 100.0 + i * 10) for i in range(3)]
        fig = case_heatmap_figure(records, hib=False)
        best_row = [cell[1] for cell in fig.data[0].customdata[0]]
        assert best_row == pytest.approx([40.0] * 3)

    def test_no_cases_returns_none(self):
        record = TrialRecord(
            project="p", domain="generic", trial_name="t",
            primary_metric="m", metrics={"m": 1},
        )
        assert case_heatmap_figure([record], hib=True) is None
