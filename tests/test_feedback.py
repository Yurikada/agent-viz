import json

import pytest

from agentviz.feedback import FeedbackStore


class TestFeedbackStore:
    def test_add_list_resolve(self, tmp_path):
        store = FeedbackStore(tmp_path)
        fb = store.add("ahc-demo", "seed_002x帯が弱い", trials=["t03"],
                       cases=["seed_0020", "seed_0021"], priority="high")
        assert fb.status == "open"
        assert store.list(status="open")[0].id == fb.id
        assert store.list(project="other") == []

        done = store.resolve(fb.id, "近傍選択を修正 (t04)")
        assert done.status == "resolved"
        assert done.resolution == "近傍選択を修正 (t04)"
        assert store.list(status="open") == []
        assert store.list(status="resolved")[0].id == fb.id

    def test_resolve_unknown_and_twice(self, tmp_path):
        store = FeedbackStore(tmp_path)
        with pytest.raises(KeyError):
            store.resolve("nope", "x")
        fb = store.add("p", "i")
        store.resolve(fb.id, "done")
        with pytest.raises(ValueError):
            store.resolve(fb.id, "again")

    def test_validation(self, tmp_path):
        store = FeedbackStore(tmp_path)
        with pytest.raises(ValueError):
            store.add("p", "   ")
        with pytest.raises(ValueError):
            store.add("p", "i", priority="urgent")

    def test_events_survive_reload(self, tmp_path):
        s1 = FeedbackStore(tmp_path)
        fb = s1.add("p", "instr")
        s2 = FeedbackStore(tmp_path)
        assert s2.list()[0].id == fb.id
        # 生ファイルは追記専用イベント列
        lines = (tmp_path / "feedback.jsonl").read_text(encoding="utf-8").splitlines()
        assert json.loads(lines[0])["event"] == "add"


class TestPanelApi:
    def test_add_and_list_via_panel_functions(self, tmp_path, monkeypatch):
        import agentviz.panel as panel
        monkeypatch.setattr(panel, "_store", FeedbackStore(tmp_path))
        out = json.loads(panel.add_feedback(
            "demo", "fold_2だけ悪い", trials="t01, t02", cases="fold_2",
            priority="normal"))
        assert out["trials"] == ["t01", "t02"]
        items = json.loads(panel.list_feedback(project="demo", status="open"))
        assert len(items) == 1
        done = json.loads(panel.resolve_feedback(out["id"], "leak修正"))
        assert done["status"] == "resolved"
