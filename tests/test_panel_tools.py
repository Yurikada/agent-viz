"""パネルの判断ビュー系MCPツール（読み取り専用4本）のテスト。

図の下にあるデータをエージェントがJSONで読めるようにする口。
視覚ハンドオフ実験の結論（エージェントは図でなく構造化データを読む）を受けて、
人間=図 / エージェント=JSON の二面で同じ判断ビューを提供する。
台帳はフェイクに差し替え、JSON境界（パース・エラー包み）だけをここで見る。
"""

import json

import pytest

from agentviz import CaseResult, TrialRecord
from agentviz import panel


def rec(name, scores, extra=None):
    metrics = {"cv_mean": sum(scores.values()) / len(scores)}
    metrics.update(extra or {})
    return TrialRecord(
        project="p", domain="kaggle", trial_name=name,
        primary_metric="cv_mean", metrics=metrics,
        cases=[CaseResult(case_id=k, score=v) for k, v in scores.items()],
        higher_is_better=False,
    )


@pytest.fixture
def fake_ledger(monkeypatch):
    records = [
        rec("A", {"c1": 0.20, "c2": 0.10, "c3": 0.30}, extra={"pred": 1.0}),
        rec("B", {"c1": 0.15, "c2": 0.12, "c3": 0.25}, extra={"pred": 2.0}),
    ]

    class FakeLedger:
        def __init__(self, project):
            pass

        def fetch_trials(self, limit=None):
            return records

    monkeypatch.setattr(panel, "list_projects", lambda: ["p"])
    monkeypatch.setattr(panel, "TrialLedger", FakeLedger)
    return records


class TestCompareTrials:
    def test_returns_paired_diff(self, fake_ledger):
        out = json.loads(panel.compare_trials("p", "A", "B"))
        # c1/c3 はBが良く、c2 はAが良い
        assert out["candidate_wins"] == 2
        assert out["baseline_wins"] == 1
        assert out["diffs"]["c1"] == pytest.approx(-0.05)
        assert out["agrees"] is True

    def test_unknown_project(self, fake_ledger):
        out = json.loads(panel.compare_trials("nope", "A", "B"))
        assert "unknown project" in out["error"]
        assert out["projects"] == ["p"]

    def test_unknown_trial_wrapped_as_error(self, fake_ledger):
        out = json.loads(panel.compare_trials("p", "A", "nope"))
        assert "unknown trial" in out["error"]


class TestStrataMeans:
    def test_means_with_auto_rest(self, fake_ledger):
        out = json.loads(panel.strata_means(
            "p", json.dumps({"難": ["c3"]}), rest_label="残り"))
        by = {(r["trial"], r["stratum"]): r["mean"] for r in out}
        assert by[("A", "難")] == pytest.approx(0.30)
        assert by[("A", "残り")] == pytest.approx(0.15)

    def test_bad_json_is_error(self, fake_ledger):
        out = json.loads(panel.strata_means("p", "not json"))
        assert "error" in out

    def test_typo_stratum_is_error(self, fake_ledger):
        out = json.loads(panel.strata_means("p", json.dumps({"x": ["c9"]})))
        assert "matches no case" in out["error"]


class TestDecisionLeverage:
    def test_rows_and_premises(self, fake_ledger):
        out = json.loads(panel.decision_leverage(
            "p", json.dumps({"外れ値": ["A", "B"]})))
        assert len(out["premises"]) == 2
        row = out["leverage"][0]
        assert row["decision"] == "外れ値"
        # A=0.2 vs B=0.1733... の主要メトリクス差
        assert row["leverage"] == pytest.approx(0.2 - (0.15 + 0.12 + 0.25) / 3)

    def test_unknown_trial_lists_known(self, fake_ledger):
        out = json.loads(panel.decision_leverage(
            "p", json.dumps({"d": ["A", "nope"]})))
        assert "unknown trials" in out["error"]
        assert out["trials"] == ["A", "B"]


class TestListMetric:
    def test_values(self, fake_ledger):
        out = json.loads(panel.list_metric("p", "pred"))
        assert out == [{"trial_name": "A", "pred": 1.0},
                       {"trial_name": "B", "pred": 2.0}]

    def test_missing_metric_lists_known(self, fake_ledger):
        out = json.loads(panel.list_metric("p", "nope"))
        assert "no record has metric" in out["error"]
        assert "cv_mean" in out["metrics"]
        assert "pred" in out["metrics"]


def test_load_view_empty_project_returns_all_view_outputs():
    """project が空でも本経路と同じ個数（17 = view_outputs の長さ）を返す。
    15 個だった頃は「再読込」で全欄エラーになった（2026-09-04）。"""
    from agentviz import panel
    assert len(panel._load_view("")) == 17
    assert len(panel._load_view(None)) == 17
