import pytest

from agentviz.decisions import Decision, DecisionError, DecisionStore, Option


def make_store(tmp_path):
    return DecisionStore(store_dir=tmp_path)


OPTIONS = [
    {"key": "A", "summary": "現状維持", "measured": True,
     "evidence_trials": ["dense__ElasticNet"]},
    {"key": "B", "summary": "2行除外", "measured": True,
     "evidence_trials": ["drop2__ElasticNet"]},
    {"key": "D", "summary": "頑健損失", "measured": False},
]


class TestPropose:
    def test_roundtrip(self, tmp_path):
        store = make_store(tmp_path)
        d = store.propose("kaggle-hp", "Id=1299 の扱い", OPTIONS,
                          vault_ref="experiment_log.md#E014")
        got = store.list()[0]
        assert got.id == d.id
        assert got.status == "open"
        assert got.option_keys == ["A", "B", "D"]
        assert isinstance(got.options[0], Option)
        assert got.vault_ref == "experiment_log.md#E014"

    def test_unmeasured_is_tracked(self, tmp_path):
        d = make_store(tmp_path).propose("p", "q", OPTIONS)
        assert d.unmeasured == ["D"]

    def test_option_strings_are_accepted(self, tmp_path):
        d = make_store(tmp_path).propose("p", "q", ["A: 現状維持", "B: 除外"])
        assert d.option_keys == ["A", "B"]
        assert d.options[0].summary == "現状維持"
        assert d.options[0].measured is False

    def test_needs_two_options(self, tmp_path):
        with pytest.raises(DecisionError, match="two options"):
            make_store(tmp_path).propose("p", "q", ["A: only one"])

    def test_duplicate_keys_rejected(self, tmp_path):
        with pytest.raises(DecisionError, match="duplicate"):
            make_store(tmp_path).propose("p", "q", ["A: x", "A: y"])

    def test_question_required(self, tmp_path):
        with pytest.raises(DecisionError, match="required"):
            make_store(tmp_path).propose("p", "   ", ["A: x", "B: y"])


class TestDecide:
    def test_decide_records_choice(self, tmp_path):
        store = make_store(tmp_path)
        d = store.propose("p", "q", OPTIONS)
        out = store.decide(d.id, "B", "CV改善が他の行への波及だったため",
                           vault_ref="experiment_log.md#D002")
        assert out.status == "decided"
        assert out.chosen == "B"
        assert out.decided_at
        assert out.vault_ref == "experiment_log.md#D002"
        # 畳み込み後も保持される
        assert store.list()[0].chosen == "B"

    def test_chosen_must_be_a_registered_key(self, tmp_path):
        """自由記述を許すと、どの選択肢が選ばれたか機械的に辿れなくなる。"""
        store = make_store(tmp_path)
        d = store.propose("p", "q", OPTIONS)
        with pytest.raises(DecisionError, match="chosen must be one of"):
            store.decide(d.id, "Z", "理由")

    def test_rationale_required(self, tmp_path):
        store = make_store(tmp_path)
        d = store.propose("p", "q", OPTIONS)
        with pytest.raises(DecisionError, match="rationale"):
            store.decide(d.id, "A", "   ")

    def test_cannot_decide_twice(self, tmp_path):
        store = make_store(tmp_path)
        d = store.propose("p", "q", OPTIONS)
        store.decide(d.id, "A", "理由")
        with pytest.raises(DecisionError, match="decided"):
            store.decide(d.id, "B", "別の理由")

    def test_unknown_id(self, tmp_path):
        with pytest.raises(KeyError):
            make_store(tmp_path).decide("nope", "A", "理由")


class TestDependencies:
    def test_blocked_and_ready(self, tmp_path):
        store = make_store(tmp_path)
        outlier = store.propose("p", "Id=1299 の扱い", OPTIONS)
        model = store.propose("p", "最終モデルの採用", ["EN: ElasticNet", "R: Ridge"],
                              blocks=[outlier.id])

        assert [d.id for d in store.blocked_by(outlier.id)] == [model.id]
        # 依存先が未決のうちは model は決められない
        assert [d.id for d in store.ready("p")] == [outlier.id]

        store.decide(outlier.id, "B", "効果量がモデル選択の10倍だったため")
        assert [d.id for d in store.ready("p")] == [model.id]

    def test_supersede_keeps_history(self, tmp_path):
        store = make_store(tmp_path)
        d = store.propose("p", "q", OPTIONS)
        store.decide(d.id, "A", "当時の理由")
        out = store.supersede(d.id, "前提が崩れた")
        assert out.status == "superseded"
        assert out.superseded_reason == "前提が崩れた"
        # 決定内容は消さずに残す
        assert out.chosen == "A"
        assert out.rationale == "当時の理由"
        # superseded は ready に出ない
        assert store.ready("p") == []


class TestFiltering:
    def test_by_project_and_status(self, tmp_path):
        store = make_store(tmp_path)
        a = store.propose("p1", "q1", OPTIONS)
        store.propose("p2", "q2", OPTIONS)
        store.decide(a.id, "A", "理由")
        assert len(store.list(project="p1")) == 1
        assert len(store.list(status="open")) == 1
        assert len(store.list()) == 2

    def test_empty_store(self, tmp_path):
        store = make_store(tmp_path)
        assert store.list() == []
        assert store.ready() == []


class TestReviseOption:
    """根拠の状態（evidence_trials / measured / note）だけを改訂するイベント。

    効き幅の前提『1決定=1因子』を満たすよう根拠試行を組み直す・
    未測定が測定済みになる、という2つの実需（House Prices d6000598）から生まれた。
    supersede と違い、決定の同一性と decide の記録には触れない。
    """

    def test_revise_evidence_and_measured(self, tmp_path):
        store = make_store(tmp_path)
        d = store.propose("p", "q", OPTIONS)
        out = store.revise_option(
            d.id, "D", evidence_trials=["huber__final"], measured=True,
            note="確定測定 0.137249", reason="E016で測定済みになった")
        opt = {o.key: o for o in out.options}["D"]
        assert opt.evidence_trials == ["huber__final"]
        assert opt.measured is True
        assert opt.note == "確定測定 0.137249"
        assert out.unmeasured == []

    def test_partial_revision_leaves_other_fields(self, tmp_path):
        store = make_store(tmp_path)
        d = store.propose("p", "q", OPTIONS)
        out = store.revise_option(d.id, "A", note="model=EN固定",
                                  reason="前提1対応")
        opt = {o.key: o for o in out.options}["A"]
        assert opt.note == "model=EN固定"
        assert opt.evidence_trials == ["dense__ElasticNet"]  # 変更していない
        assert opt.measured is True

    def test_reason_required(self, tmp_path):
        store = make_store(tmp_path)
        d = store.propose("p", "q", OPTIONS)
        with pytest.raises(DecisionError, match="reason"):
            store.revise_option(d.id, "A", note="x")

    def test_nothing_to_revise_rejected(self, tmp_path):
        store = make_store(tmp_path)
        d = store.propose("p", "q", OPTIONS)
        with pytest.raises(DecisionError, match="nothing to revise"):
            store.revise_option(d.id, "A", reason="r")

    def test_unknown_key_rejected(self, tmp_path):
        store = make_store(tmp_path)
        d = store.propose("p", "q", OPTIONS)
        with pytest.raises(DecisionError, match="key must be one of"):
            store.revise_option(d.id, "Z", note="x", reason="r")

    def test_decided_decision_can_still_be_revised(self, tmp_path):
        """decide後の帳簿付け（測定済み化など）は正当。decideの記録は不変。"""
        store = make_store(tmp_path)
        d = store.propose("p", "q", OPTIONS)
        store.decide(d.id, "B", "理由")
        out = store.revise_option(d.id, "D", measured=True, reason="後から測定")
        assert out.status == "decided"
        assert out.chosen == "B"
        assert {o.key: o for o in out.options}["D"].measured is True

    def test_superseded_decision_is_frozen(self, tmp_path):
        store = make_store(tmp_path)
        d = store.propose("p", "q", OPTIONS)
        store.supersede(d.id, "前提が崩れた")
        with pytest.raises(DecisionError, match="frozen"):
            store.revise_option(d.id, "A", note="x", reason="r")

    def test_history_is_append_only(self, tmp_path):
        """propose イベントは書き換えられない。登録時点の根拠は履歴に残る。"""
        import json as _json
        store = make_store(tmp_path)
        d = store.propose("p", "q", OPTIONS)
        store.revise_option(d.id, "A", evidence_trials=["new__EN"],
                            reason="組み直し")
        lines = [_json.loads(x) for x in
                 store.path.read_text(encoding="utf-8").splitlines()]
        propose = next(e for e in lines if e["event"] == "propose")
        original_a = next(o for o in propose["options"] if o["key"] == "A")
        assert original_a["evidence_trials"] == ["dense__ElasticNet"]
        revise = next(e for e in lines if e["event"] == "revise_option")
        assert revise["reason"] == "組み直し"
