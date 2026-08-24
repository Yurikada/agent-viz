"""1試行深掘り用の汎用リプレイビュー（自己完結HTML）。

ahc069 の自作リプレイ（Canvas＋シークバー＋事件簿ジャンプ）から
ドメイン非依存の骨格だけを一般化したもの:
  - フレーム列（SVG/HTML断片）をシークバー・再生・コマ送り・←→キーで閲覧
  - フレームごとの情報行
  - イベント一覧（クリックでそのフレームへジャンプ）
盤面リプレイ（AHC）にも、時系列の段階表示（トレード・学習過程）にも使える。
"""

from __future__ import annotations

import html
import json
from pathlib import Path

_PAGE = """<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="utf-8">
<title>{title}</title>
<style>
:root {{ --bg:#fff; --fg:#222; --muted:#666; --border:#ccd; --hover:#eef; --line:#eee; }}
@media(prefers-color-scheme:dark) {{
  :root {{ --bg:#14141a; --fg:#d8dce4; --muted:#9aa0b0; --border:#3a3f55; --hover:#252540; --line:#2c2c3c; }}
}}
body {{ font-family: sans-serif; margin: 10px; background: var(--bg); color: var(--fg); }}
#cols {{ display: flex; gap: 16px; align-items: flex-start; }}
#frame {{ border: 1px solid var(--border); min-width: 400px; min-height: 200px; }}
#frame svg {{ display: block; max-width: 100%; }}
input[type=range] {{ width: 480px; vertical-align: middle; }}
#info {{ font-size: 13px; margin: 6px 0; min-height: 1.2em; }}
#evlist {{ max-height: 480px; overflow-y: auto; font-size: 12px; min-width: 260px; }}
#evlist div {{ padding: 3px 6px; cursor: pointer; border-bottom: 1px solid var(--line); }}
#evlist div:hover {{ background: var(--hover); }}
.muted {{ font-size: 11px; color: var(--muted); }}
</style>
</head>
<body>
<h3 style="margin:4px 0">{title}</h3>
<div id="cols">
<div>
<div id="frame"></div>
<div style="margin:6px 0">
<input type="range" id="sl" min="0" max="{maxidx}" value="0">
<button id="prev">&#9664; 1</button>
<button id="play">&#9654;</button>
<button id="next">1 &#9654;</button>
<span id="pos" class="muted"></span>
<span class="muted">（&#8592; &#8594; キーでもコマ送り）</span>
</div>
<div id="info"></div>
</div>
{events_pane}
</div>
<script>
const FRAMES = {frames_json};
const INFOS = {infos_json};
const EVENTS = {events_json};
const INTERVAL = {interval_ms};
const frame = document.getElementById("frame");
const sl = document.getElementById("sl");
const info = document.getElementById("info");
const pos = document.getElementById("pos");
let timer = null;
function show(i) {{
  i = Math.max(0, Math.min(FRAMES.length - 1, i));
  sl.value = i;
  frame.innerHTML = FRAMES[i];
  info.textContent = INFOS[i] || "";
  pos.textContent = i + " / " + (FRAMES.length - 1);
}}
sl.addEventListener("input", () => show(+sl.value));
document.getElementById("prev").onclick = () => show(+sl.value - 1);
document.getElementById("next").onclick = () => show(+sl.value + 1);
document.getElementById("play").onclick = function () {{
  if (timer) {{ clearInterval(timer); timer = null; this.textContent = "\\u25b6"; return; }}
  this.textContent = "\\u25a0";
  timer = setInterval(() => {{
    if (+sl.value >= FRAMES.length - 1) {{ clearInterval(timer); timer = null; document.getElementById("play").textContent = "\\u25b6"; return; }}
    show(+sl.value + 1);
  }}, INTERVAL);
}};
document.addEventListener("keydown", (e) => {{
  if (e.key === "ArrowLeft") show(+sl.value - 1);
  if (e.key === "ArrowRight") show(+sl.value + 1);
}});
const ev = document.getElementById("evlist");
if (ev) {{
  for (const [idx, label] of EVENTS) {{
    const d = document.createElement("div");
    d.textContent = "[" + idx + "] " + label;
    d.onclick = () => show(idx);
    ev.appendChild(d);
  }}
}}
show(0);
</script>
</body>
</html>
"""

_EVENTS_PANE = """<div><b>イベント（クリックでジャンプ）</b><div id="evlist"></div></div>"""


def build_replay(
    frames: list[str],
    out_path: str | Path | None = None,
    title: str = "replay",
    infos: list[str] | None = None,
    events: list[tuple[int, str]] | None = None,
    interval_ms: int = 100,
) -> str:
    """フレーム列からリプレイHTMLを生成する。

    frames: 各フレームのSVG/HTML断片
    infos: フレームごとの情報行（省略可）
    events: (フレーム番号, ラベル) のジャンプ一覧（省略可）
    """
    if not frames:
        raise ValueError("no frames")
    infos = infos or [""] * len(frames)
    if len(infos) != len(frames):
        raise ValueError("infos length must match frames")
    events = [(int(i), str(s)) for i, s in (events or [])]
    page = _PAGE.format(
        title=html.escape(title),
        maxidx=len(frames) - 1,
        frames_json=json.dumps(frames, ensure_ascii=False),
        infos_json=json.dumps(infos, ensure_ascii=False),
        events_json=json.dumps(events, ensure_ascii=False),
        events_pane=_EVENTS_PANE if events else "",
        interval_ms=interval_ms,
    )
    if out_path is not None:
        Path(out_path).write_text(page, encoding="utf-8")
    return page
