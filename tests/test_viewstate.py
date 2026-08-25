"""エージェント→人間の指差しストアのテスト。

読み取りツールだけでは、エージェントの手元の数字と人間の画面が一致する保証が
ない。「9ラベルに絞ると8勝1敗」と言葉で条件を伝え直すのは伝言ゲームで、実際に
「除外したのか全部見たのか」が曖昧になった。ここはその視点合わせだけを行う。
"""

import pytest

from agentviz.viewstate import Pointer, ViewStateError, ViewStateStore


@pytest.fixture
def store(tmp_path):
    return ViewStateStore(tmp_path)


class TestPointer:
    def test_note_is_required(self):
        """理由の無い指差しは、人間には理由の分からない画面変更でしかない。"""
        with pytest.raises(ViewStateError):
            Pointer(project="p", baseline="a", candidate="b")
        with pytest.raises(ViewStateError):
            Pointer(project="p", baseline="a", candidate="b", note="   ")

    def test_rejects_same_trial(self):
        with pytest.raises(ViewStateError):
            Pointer(project="p", baseline="a", candidate="a", note="x")

    def test_requires_project_and_trials(self):
        with pytest.raises(ViewStateError):
            Pointer(project="", baseline="a", candidate="b", note="x")
        with pytest.raises(ViewStateError):
            Pointer(project="p", baseline="", candidate="b", note="x")


class TestStore:
    def test_point_then_current(self, store):
        store.point("p", "a", "b", ["c1"], note="9ラベルに絞った比較")
        cur = store.current("p")
        assert cur.baseline == "a" and cur.candidate == "b"
        assert cur.exclude == ["c1"]
        assert "9ラベル" in cur.note
        assert cur.by == "agent"

    def test_latest_point_wins(self, store):
        store.point("p", "a", "b", note="1回目")
        store.point("p", "b", "c", note="2回目")
        assert store.current("p").note == "2回目"

    def test_clear_returns_to_none(self, store):
        """人間が自分の選択へ戻れること。戻れないなら乗っ取りになる。"""
        store.point("p", "a", "b", note="x")
        store.clear("p", by="human")
        assert store.current("p") is None

    def test_projects_are_independent(self, store):
        store.point("p1", "a", "b", note="x")
        store.point("p2", "c", "d", note="y")
        store.clear("p1")
        assert store.current("p1") is None
        assert store.current("p2").candidate == "d"

    def test_history_keeps_what_was_shown(self, store):
        """いつ何を見せようとしたかを後から辿れること。"""
        store.point("p", "a", "b", note="1回目")
        store.clear("p")
        store.point("p", "a", "c", note="2回目")
        h = store.history("p")
        assert [r["event"] for r in h] == ["point", "clear", "point"]

    def test_current_is_none_before_any_write(self, store):
        assert store.current("p") is None
