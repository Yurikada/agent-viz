"""実ケース（ケースの中身）のテスト。

case は集計の器で、中身は台帳から見えなかった。「このラベルが弱い」までは
人間と共有できても、どの実例をどう外したかが残らないので、双方が別のものを
思い浮かべたまま原因を議論することになる。ここはその層のテスト。

**この層で一番壊れやすいのは「正解が無い実例をどう扱うか」**なので、
そこを重点的に固定する。無いものを0として扱うと、誤差順の上位に
「正解が無いだけの実例」が混ざり、しかも見た目には分からない。
"""

import pytest

from agentviz import ExampleResult, SchemaError, TrialRecord
from agentviz.report import example_disagreements, example_rows
from agentviz.schema import MAX_EXAMPLES
from agentviz.viewstate import ViewStateError, ViewStateStore


def mk(name, rows):
    """rows: [(example_id, y_pred, y_true or None), ...] すべて case 'ACL'。"""
    return TrialRecord(
        project="p", domain="kaggle", trial_name=name,
        primary_metric="m", metrics={"m": 1.0},
        examples=[ExampleResult(example_id=i, case_id="ACL", y_pred=p, y_true=t)
                  for i, p, t in rows],
        higher_is_better=True,
    )


class TestSchema:
    def test_error_is_none_without_truth(self):
        """正解が無ければ誤差は None。**0 ではない。**"""
        e = ExampleResult(example_id="s1", case_id="ACL", y_pred=0.8)
        assert e.error is None
        assert ExampleResult(example_id="s2", case_id="ACL",
                             y_pred=0.8, y_true=1.0).error == pytest.approx(-0.2)

    def test_round_trip_through_json(self):
        r = mk("A", [("s1", 0.8, 1.0), ("s2", 0.2, None)])
        back = TrialRecord.from_json(r.to_json())
        assert [e.example_id for e in back.examples] == ["s1", "s2"]
        assert back.examples[1].error is None

    def test_duplicate_example_in_same_case_is_rejected(self):
        """同じケース内で id が重複すると、どちらの実例の話か決まらなくなる。"""
        with pytest.raises(SchemaError):
            mk("A", [("s1", 0.8, 1.0), ("s1", 0.2, 0.0)])

    def test_same_id_in_different_cases_is_fine(self):
        """RSNAでは同じ study が12ラベル分現れる。ケースが違えば別物。"""
        r = TrialRecord(
            project="p", domain="kaggle", trial_name="A", primary_metric="m",
            metrics={"m": 1.0},
            examples=[ExampleResult(example_id="s1", case_id="ACL", y_pred=0.1),
                      ExampleResult(example_id="s1", case_id="MCL", y_pred=0.2)])
        assert len(r.examples) == 2

    def test_cap_is_enforced_with_a_reason(self):
        """台帳は全件保存の場所ではない。上限は理由付きで断る。"""
        rows = [("s%d" % i, 0.5, None) for i in range(MAX_EXAMPLES + 1)]
        with pytest.raises(SchemaError) as ei:
            mk("A", rows)
        assert "議論のために覗く" in str(ei.value)


class TestExampleRows:
    def test_sorted_by_absolute_error(self):
        r = mk("A", [("small", 0.9, 1.0), ("big", 0.9, 0.0), ("mid", 0.6, 1.0)])
        out = example_rows([r], "A")
        assert [x["example_id"] for x in out["rows"]] == ["big", "mid", "small"]
        assert out["sort"] == "abs_error" and out["sort_fallback"] == ""

    def test_falls_back_loudly_when_nothing_has_truth(self):
        """**黙って別の順序にしない。**誤差順だと思って読まれるため。"""
        r = mk("A", [("a", 0.1, None), ("b", 0.9, None)])
        out = example_rows([r], "A", sort="abs_error")
        assert out["sort"] == "y_pred"
        assert "誤差では並べられない" in out["sort_fallback"]
        assert out["n_with_y_true"] == 0
        assert [x["example_id"] for x in out["rows"]] == ["b", "a"]

    def test_counts_are_reported_not_just_the_page(self):
        """limit で切った件数と全体件数を混同させない。"""
        r = mk("A", [("s%d" % i, i / 10, 1.0) for i in range(10)])
        out = example_rows([r], "A", limit=3)
        assert out["n_total"] == 10 and out["n_shown"] == 3

    def test_empty_and_unlabelled_are_reported_differently(self):
        """「実例が無い」と「正解が無い」を同じ文言にしない。

        前者は取込を直す話、後者は教師の話で、直す場所が違う。
        """
        empty = TrialRecord(project="p", domain="kaggle", trial_name="E",
                            primary_metric="m", metrics={"m": 1.0})
        out = example_rows([empty], "E")
        assert "実例が入っていない" in out["sort_fallback"]
        assert out["n_total"] == 0

        unl = mk("U", [("a", 0.1, None)])
        assert "誤差では並べられない" in example_rows([unl], "U")["sort_fallback"]

    def test_unknown_trial_and_sort_are_rejected(self):
        r = mk("A", [("s1", 0.5, 1.0)])
        with pytest.raises(ValueError):
            example_rows([r], "typo")
        with pytest.raises(ValueError):
            example_rows([r], "A", sort="whatever")


class TestExampleDisagreements:
    def test_negative_delta_means_candidate_is_better(self):
        """符号は paired_diff と揃える。誤差が縮んだら負。"""
        a = mk("A", [("s1", 0.9, 0.0)])          # 基準は大外し
        b = mk("B", [("s1", 0.2, 0.0)])          # 候補は近い
        d = example_disagreements([a, b], "A", "B")
        assert d["rows"][0]["delta"] == pytest.approx(0.2 - 0.9)
        assert d["candidate_wins"] == 1 and d["baseline_wins"] == 0
        assert "負なら候補が良い" in d["delta_definition"]

    def test_without_truth_it_reports_difference_not_superiority(self):
        """正解が無ければ「違う」までしか言えない。**「良い」とは言わない。**"""
        a = mk("A", [("s1", 0.9, None)])
        b = mk("B", [("s1", 0.2, None)])
        d = example_disagreements([a, b], "A", "B")
        row = d["rows"][0]
        assert row["delta"] is None and row["comparable"] is False
        assert row["pred_shift"] == pytest.approx(-0.7)
        assert d["n_not_comparable"] == 1
        assert d["candidate_wins"] == 0 and d["baseline_wins"] == 0

    def test_only_shared_examples_are_compared(self):
        """片方にしか無い実例を比べたことにしない。"""
        a = mk("A", [("s1", 0.5, 1.0), ("only_a", 0.5, 1.0)])
        b = mk("B", [("s1", 0.4, 1.0), ("only_b", 0.5, 1.0)])
        d = example_disagreements([a, b], "A", "B")
        assert d["n_shared"] == 1
        assert [r["example_id"] for r in d["rows"]] == ["s1"]


class TestPointer:
    def test_example_ids_require_a_case(self, tmp_path):
        """同名 example_id は別ケースにありうるので、ケース無しでは指せない。"""
        st = ViewStateStore(tmp_path)
        with pytest.raises(ViewStateError):
            st.point("p", "A", "B", note="n", example_ids=["s1"])

    def test_pointer_carries_the_case_and_ids(self, tmp_path):
        st = ViewStateStore(tmp_path)
        st.point("p", "A", "B", note="なぜ見せたいか", case_id="ACL",
                 example_ids=["s1", "s2"])
        cur = st.current("p")
        assert cur.case_id == "ACL" and cur.example_ids == ["s1", "s2"]

    def test_a_plain_comparison_pointer_still_works(self, tmp_path):
        """既存の比較の指差しを壊していないこと。"""
        st = ViewStateStore(tmp_path)
        st.point("p", "A", "B", exclude=["noise"], note="n")
        cur = st.current("p")
        assert cur.case_id == "" and cur.example_ids == []
        assert cur.exclude == ["noise"]
