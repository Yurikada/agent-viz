import pytest

from agentviz import CaseResult, SchemaError, TrialLedger, TrialRecord, build_report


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
