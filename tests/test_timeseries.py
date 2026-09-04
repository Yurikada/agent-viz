import json

import pytest

from agentviz.timeseries import build_timeseries, validate_spec


def _spec():
    vals = [float(i * i) for i in range(30)]
    band = [[v * 0.8, v * 1.2] for v in vals]
    return {
        "title": "テスト計装",
        "subtitle": "説明",
        "x_label": "day",
        "kpis": [{"label": "勝ち", "value": "35 → 47", "detail": "56試合中"}],
        "sections": [
            {"title": "現金", "cols": 2, "note": "注記",
             "legend": [{"label": "A", "color": "s1"}, {"label": "B", "color": "s2"}],
             "panels": [
                 {"title": "全体", "series": [
                     {"label": "A", "color": "s1", "values": vals, "band": band},
                     {"label": "B", "color": "s2", "values": vals[::-1]}]},
                 {"title": "序盤", "xrange": [0, 10], "series": [
                     {"label": "A", "color": "#123456", "values": vals}]},
             ]},
        ],
        "tables": [{"title": "表", "columns": ["品目", "v1", "v2"],
                    "rows": [["イチゴ", 100, 200.5], ["メロン", 50, 25]], "bars": [1, 2]}],
        "findings": [{"title": "所見1", "text": "本文"}],
    }


def test_build_embeds_spec_and_title(tmp_path):
    spec = _spec()
    out = tmp_path / "ts.html"
    page = build_timeseries(spec, out)
    assert out.exists()
    assert "<title>テスト計装</title>" in page
    assert "const SPEC = " in page
    assert "__SPEC__" not in page and "__TITLE__" not in page
    # 埋め込んだ JSON が丸ごと読み戻せる
    start = page.index("const SPEC = ") + len("const SPEC = ")
    end = page.index(";\n", start)
    assert json.loads(page[start:end].replace("<\\/", "</")) == spec
    # ライブラリを同梱しない（軽さが目的）
    assert "plotly" not in page.lower()
    assert len(page.encode("utf-8")) < 60_000


def test_script_close_tag_is_escaped_in_data():
    spec = _spec()
    spec["subtitle"] = "危険な </script> 文字列"
    page = build_timeseries(spec)
    assert "危険な <\\/script>" in page
    assert page.count("</script>") == 1


def test_validate_rejects_length_mismatch():
    spec = _spec()
    spec["sections"][0]["panels"][0]["series"][1]["values"] = [1.0, 2.0]
    with pytest.raises(ValueError, match="系列長"):
        validate_spec(spec)


def test_validate_rejects_bad_band_and_table():
    spec = _spec()
    spec["sections"][0]["panels"][0]["series"][0]["band"] = [[1, 2, 3]] * 30
    with pytest.raises(ValueError, match="band"):
        validate_spec(spec)
    spec = _spec()
    spec["tables"][0]["rows"].append(["短い"])
    with pytest.raises(ValueError, match="列数"):
        validate_spec(spec)


def test_validate_rejects_empty_panel():
    spec = _spec()
    spec["sections"][0]["panels"][0]["series"] = []
    with pytest.raises(ValueError, match="系列が無い"):
        validate_spec(spec)
