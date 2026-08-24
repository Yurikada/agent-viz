"""レポートのダークモード対応の検査。

対応は2層ある: (1) ページCSSは prefers-color-scheme とCSS変数で切り替える、
(2) Plotly図はレイアウト色が焼き込まれるため、埋め込みスクリプトが
relayout でテーマ色を当てる。両方が出力に含まれることを見る。
"""

from agentviz import CaseResult, TrialRecord, build_report


def make_record(name="t01", score=100.0):
    return TrialRecord(
        project="demo",
        domain="ahc",
        trial_name=name,
        primary_metric="total_score",
        metrics={"total_score": score},
        cases=[
            CaseResult(case_id="seed_0000", score=score * 0.4),
            CaseResult(case_id="seed_0001", score=score * 0.6),
        ],
    )


class TestDarkModeSupport:
    def test_css_uses_scheme_media_query_and_tokens(self):
        page = build_report([make_record()])
        assert "prefers-color-scheme:dark" in page
        # 色はトークン経由で参照される（ライト値の直書きが残ると切り替わらない)
        assert "background: var(--bg)" in page
        assert "color: var(--fg)" in page
        assert "var(--border)" in page

    def test_theme_script_present_and_after_figures(self):
        page = build_report([make_record("t01"), make_record("t02", 120.0)])
        assert "agentvizApplyTheme" in page
        # relayout はnewPlot完了後でないと空振りするため、図より後に置く
        assert page.rindex("agentvizApplyTheme") > page.rindex("Plotly.newPlot")

    def test_theme_script_reacts_to_scheme_change(self):
        page = build_report([make_record()])
        assert 'matchMedia("(prefers-color-scheme: dark)")' in page
        assert '"change"' in page

    def test_js_regex_not_mangled_by_python_escaping(self):
        # Python文字列の \\d が JS 側で \d になっていること
        page = build_report([make_record()])
        assert "/^[xy]axis\\d*$/" in page
        assert "axis\\\\d" not in page
