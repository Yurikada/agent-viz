import json

import pytest

from agentviz import build_replay, build_report
from agentviz.adapters import ahc, kaggle, trade

RESULTS_JSON = {
    "timestamp": "2026-08-04T15:58:36",
    "solver": "ahc069/main.exe",
    "objective": "max",
    "env": {"UNIFY": "2", "TRIES": "8"},
    "summary": {"count": 2, "ok": 2, "total": 300.0, "mean": 150.0},
    "results": [
        {"seed": 8, "score": 100.0, "elapsed": 1.5, "ok": True, "error": ""},
        {"seed": 9, "score": 200.0, "elapsed": 2.0, "ok": True, "error": ""},
    ],
}


class TestAhc:
    def test_from_results_json(self, tmp_path):
        p = tmp_path / "v01.json"
        p.write_text(json.dumps(RESULTS_JSON), encoding="utf-8")
        rec = ahc.from_results_json(p, project="ahc069")
        assert rec.trial_name == "v01"
        assert rec.domain == "ahc"
        assert rec.primary_value == 300.0
        assert rec.params["TRIES"] == "8"
        assert [c.case_id for c in rec.cases] == ["seed_0008", "seed_0009"]
        assert rec.higher_is_better

    def test_from_experiments_jsonl(self, tmp_path):
        results = tmp_path / "results"
        results.mkdir()
        (results / "v01.json").write_text(json.dumps(RESULTS_JSON), encoding="utf-8")
        lines = [
            json.dumps({
                "label": "v01", "timestamp": "2026-07-31T21:12:20",
                "change": "baseline", "reason": "initial",
                "params": {}, "metrics": {"total": 300.0, "mean": 150.0},
                # 別端末の絶対パス → results_dir でファイル名解決される
                "results_file": "C:\\Users\\other\\results\\v01.json",
                "decision": "baseline", "candidate": "—",
            }),
            json.dumps({
                "label": "v02", "change": "tune", "reason": "adopt",
                "params": {"TH": "0.35"}, "metrics": {"total": 320.0},
                "results_file": None, "decision": "adopted", "candidate": "A",
            }),
            "{broken json",
        ]
        p = tmp_path / "experiments.jsonl"
        p.write_text("\n".join(lines), encoding="utf-8")
        records, errors = ahc.from_experiments_jsonl(p, project="ahc069", results_dir=results)
        assert [r.trial_name for r in records] == ["v01", "v02"]
        assert len(errors) == 1 and "line 3" in errors[0]
        assert len(records[0].cases) == 2  # results_dir 経由で解決
        assert records[0].created_at == "2026-07-31T21:12:20"
        assert records[1].cases == []
        assert "adopted" in records[1].tags and "candidate:A" in records[1].tags
        assert "candidate:—" not in str(records[0].tags)


class TestKaggle:
    def test_from_cv(self):
        rec = kaggle.from_cv("titanic", "t01_lgbm", [0.80, 0.82, 0.78], lb_score=0.79)
        assert rec.domain == "kaggle"
        assert rec.metrics["cv_mean"] == pytest.approx(0.80)
        assert rec.metrics["lb_score"] == 0.79
        assert [c.case_id for c in rec.cases] == ["fold_0", "fold_1", "fold_2"]

    def test_gap_scatter_in_report(self):
        recs = [
            kaggle.from_cv("t", f"t{i}", [0.8 + i * 0.01] * 3, lb_score=0.78 + i * 0.005)
            for i in range(3)
        ]
        page = build_report(recs, title="kaggle")
        assert "汎化ギャップ" in page and "lb_score" in page

    def test_no_gap_without_lb(self):
        recs = [kaggle.from_cv("t", f"t{i}", [0.8] * 3) for i in range(2)]
        page = build_report(recs)
        assert "汎化ギャップ" not in page

    def test_from_per_label(self):
        rec = kaggle.from_per_label(
            "rsna", "e04",
            {"ACL": 0.82, "MCL": 0.56, "Lateral OA": 0.31},
            label_meta={"ACL": {"teacher_weight": 0.817}},
        )
        assert rec.domain == "kaggle"
        assert rec.primary_metric == "macro_auc"
        assert rec.metrics["macro_auc"] == pytest.approx((0.82 + 0.56 + 0.31) / 3)
        assert rec.metrics["label_min"] == pytest.approx(0.31)
        assert [c.case_id for c in rec.cases] == ["ACL", "MCL", "Lateral OA"]
        # 教師の濃さを meta に持たせて層別の材料にする
        assert rec.cases[0].meta["teacher_weight"] == pytest.approx(0.817)
        assert rec.cases[1].meta == {}

    def test_from_per_label_metric_name(self):
        rec = kaggle.from_per_label("p", "t", {"a": 0.5}, metric_name="macro_f1")
        assert rec.primary_metric == "macro_f1"
        assert "cv_mean" not in rec.metrics

    def test_from_per_label_rejects_empty(self):
        with pytest.raises(ValueError):
            kaggle.from_per_label("p", "t", {})


class TestTrade:
    def test_from_walkforward_dict(self):
        rec = trade.from_walkforward(
            "usdjpy", "wf01", {"2024H1": 1.2, "2024H2": 0.8},
            metrics={"sharpe": 1.1, "oos_score": 0.9}, primary_metric="sharpe",
        )
        assert rec.domain == "trade"
        assert rec.primary_metric == "sharpe"
        assert {c.case_id for c in rec.cases} == {"2024H1", "2024H2"}

    def test_from_walkforward_defaults(self):
        rec = trade.from_walkforward("x", "t", [1.0, 3.0])
        assert rec.primary_metric == "score_mean"
        assert rec.primary_value == 2.0


class TestReplay:
    def test_build_replay(self, tmp_path):
        frames = [f"<svg><text>turn {i}</text></svg>" for i in range(5)]
        out = tmp_path / "replay.html"
        page = build_replay(
            frames, out, title="demo replay",
            infos=[f"turn {i}" for i in range(5)],
            events=[(0, "start"), (4, "end")],
        )
        assert out.exists()
        assert "turn 3" in page and "evlist" in page and 'max="4"' in page

    def test_mismatched_infos(self):
        with pytest.raises(ValueError):
            build_replay(["<svg/>"] * 2, infos=["a"])
