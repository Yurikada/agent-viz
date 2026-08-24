"""オラクル分析（headroom）の検査。

「制約を緩める系」の案は実装前にオラクルで上限を測る、という運用を
道具として提供する。store-salesの露出バイアス上限測定が初出。
"""

import pytest

from agentviz import CaseResult, TrialRecord
from agentviz.report import headroom, headroom_figure


def rec(name, cases):
    return TrialRecord(
        project="p", domain="kaggle", trial_name=name,
        primary_metric="m", metrics={"m": 1.0},
        cases=[CaseResult(cid, s) for cid, s in cases],
        higher_is_better=False,
    )


@pytest.fixture
def pair():
    real = rec("real", [("f1", 0.50), ("f2", 0.40), ("f3", 0.45)])
    oracle = rec("oracle", [("f1", 0.44), ("f2", 0.38), ("f3", 0.42)])
    return [real, oracle]


class TestHeadroom:
    def test_gain_is_positive_when_oracle_better(self, pair):
        h = headroom(pair, "real", "oracle")
        assert h["headroom_mean"] == pytest.approx((0.06 + 0.02 + 0.03) / 3)
        assert h["per_case"]["f1"] == pytest.approx(0.06)
        assert h["oracle_wins"] == 3
        assert "warning" not in h

    def test_threshold_share(self, pair):
        h = headroom(pair, "real", "oracle", threshold=0.027)
        assert h["share_of_threshold"] == pytest.approx(h["headroom_mean"] / 0.027)

    def test_premises_always_included(self, pair):
        h = headroom(pair, "real", "oracle")
        assert any("採用できない" in p for p in h["premises"])

    def test_warns_when_oracle_not_better(self, pair):
        h = headroom(pair, "oracle", "real")  # 逆向き
        assert h["headroom_mean"] < 0
        assert "warning" in h

    def test_unknown_trial_raises(self, pair):
        with pytest.raises(ValueError):
            headroom(pair, "real", "nope")


class TestHeadroomFigure:
    def test_figure_has_threshold_share_in_title(self, pair):
        fig = headroom_figure(pair, "real", "oracle", threshold=0.027)
        assert "閾値" in fig.layout.title.text
        assert len(fig.data) == 1
        assert len(fig.data[0].x) == 3
