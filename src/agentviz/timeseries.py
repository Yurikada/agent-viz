"""条件×時系列の比較ダッシュボード（自己完結HTML、ライブラリ同梱なし）。

kaggriculture の「本番56試合の再戦」計装ページ（2026-09-04）をドメイン非依存に一般化したもの。
横軸は day / step / 窓 など任意の整数インデックス、各系列は中央値と任意の帯（四分位など）を持つ。
盤面ゲームの日次計装にも、学習曲線（epoch）にも、ウォークフォワード（窓）にも使える。

Plotly を同梱しない（report.py は約4.7MB/ファイル）。インライン SVG を JS で描くので
1ページ 100〜200KB に収まり、MLflow のアーティファクトビューでも軽い。

仕様（`build_timeseries(spec)` に渡す dict）:

    {
      "title": "Kaggriculture 再戦計装",          # ページ名（短い名詞句）
      "subtitle": "…",                             # 1〜2文の説明
      "x_label": "day",                            # 横軸の名前
      "kpis": [{"label": "…", "value": "35 → 47", "detail": "56試合中"}],
      "sections": [
        {"title": "現金", "note": "…", "cols": 2,
         "legend": [{"label": "v12 自分", "color": "s1"}],       # 省略可
         "panels": [
           {"title": "季節全体", "sub": "…", "h": 230, "ymax": null,
            "xrange": [0, 15],                                   # 省略可。先頭からの切り出し
            "series": [
              {"label": "v12", "name": "v12 自分", "color": "s1",
               "values": [..], "band": [[lo, hi], ..]}           # band は省略可
            ]}
         ]}
      ],
      "tables": [{"title": "…", "lead": "…", "columns": ["品目", "v11", …],
                  "rows": [["イチゴ", 26131, …], …], "bars": [1, 2, 3]}],   # bars は同一尺度で棒を添える列
      "findings": [{"title": "…", "text": "…"}]
    }

色は `s1`〜`s8`（カテゴリ8色、ライト/ダークで別ステップ）と `grey`、または `#hex`。
系列の identity は色に頼らず、各パネルの端ラベル（`label`）と凡例で二重に示す。
"""

from __future__ import annotations

import html
import json
from pathlib import Path

_PAGE = """<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=IBM+Plex+Sans:wght@400;600;700&family=IBM+Plex+Mono:wght@400;500&family=Zen+Kaku+Gothic+New:wght@400;700&display=swap">
<style>
:root{
  --sans:"IBM Plex Sans","Zen Kaku Gothic New","Hiragino Kaku Gothic ProN","Yu Gothic",sans-serif;
  --mono:"IBM Plex Mono",Consolas,monospace;
  --bg:#f7f6f1; --surface:#fffefb; --ink:#1c1b17; --ink2:#5a5850; --muted:#8a877c; --line:#e2dfd4; --grid:#ebe8de; --accent:#2a78d6;
  --s1:#2a78d6; --s2:#eb6834; --s3:#1baf7a; --s4:#eda100; --s5:#e87ba4; --s6:#008300; --s7:#4a3aa7; --s8:#e34948; --grey:#8a877c;
}
@media (prefers-color-scheme: dark){
  :root:not([data-theme="light"]){
    --bg:#15161a; --surface:#1d1f24; --ink:#f2f1ea; --ink2:#c3c2b7; --muted:#8e8d84; --line:#33363d; --grid:#2a2d33; --accent:#3987e5;
    --s1:#3987e5; --s2:#d95926; --s3:#199e70; --s4:#c98500; --s5:#d55181; --s6:#008300; --s7:#9085e9; --s8:#e66767; --grey:#8e8d84;
  }
}
:root[data-theme="dark"]{
  --bg:#15161a; --surface:#1d1f24; --ink:#f2f1ea; --ink2:#c3c2b7; --muted:#8e8d84; --line:#33363d; --grid:#2a2d33; --accent:#3987e5;
  --s1:#3987e5; --s2:#d95926; --s3:#199e70; --s4:#c98500; --s5:#d55181; --s6:#008300; --s7:#9085e9; --s8:#e66767; --grey:#8e8d84;
}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font-family:var(--sans);font-size:15px;line-height:1.85}
main{max-width:1160px;margin:0 auto;padding:40px 24px 80px}
h1{font-size:28px;line-height:1.35;font-weight:700;margin:0 0 6px;text-wrap:balance}
h2{font-size:20px;line-height:1.4;font-weight:700;margin:48px 0 8px;padding-top:20px;border-top:1px solid var(--line)}
h3{font-size:15px;font-weight:700;margin:0 0 2px;line-height:1.45}
p{margin:0 0 12px;max-width:72ch}
.lead{color:var(--ink2)}
.kpis{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin:22px 0 8px}
.kpi{background:var(--surface);border:1px solid var(--line);padding:12px 14px}
.kpi .l{font-size:12px;color:var(--ink2);line-height:1.5}
.kpi .v{font-family:var(--mono);font-size:26px;line-height:1.2;font-weight:500;font-variant-numeric:tabular-nums;margin-top:4px}
.kpi .d{font-size:12px;color:var(--muted);line-height:1.5}
.legend{display:flex;flex-wrap:wrap;gap:6px 18px;font-size:13px;color:var(--ink2);margin:10px 0 6px}
.legend span::before{content:"";display:inline-block;width:18px;height:3px;border-radius:2px;vertical-align:middle;margin-right:7px;background:var(--c)}
.grid{display:grid;gap:18px 22px}
.cols1{grid-template-columns:1fr}.cols2{grid-template-columns:1fr 1fr}.cols3{grid-template-columns:repeat(3,1fr)}
.panel{background:var(--surface);border:1px solid var(--line);padding:12px 12px 6px;min-width:0}
.panel .sub{font-size:12px;color:var(--muted);line-height:1.5;margin-bottom:4px}
.chart{position:relative;width:100%}
.chart svg{width:100%;height:auto;display:block;overflow:visible}
.chart .tip{position:absolute;pointer-events:none;background:var(--surface);border:1px solid var(--line);padding:6px 9px;font-size:12px;line-height:1.5;color:var(--ink);box-shadow:0 2px 8px rgba(0,0,0,.12);white-space:nowrap;display:none;z-index:2}
.chart .tip b{font-family:var(--mono);font-weight:500;font-variant-numeric:tabular-nums}
.chart .tip .t{color:var(--ink2)}
.axis text{font-family:var(--mono);font-size:10.5px;fill:var(--muted)}
.gridl{stroke:var(--grid);stroke-width:1}
.axisl{stroke:var(--line);stroke-width:1}
.endlab{font-family:var(--sans);font-size:11px;font-weight:700}
.note{font-size:13px;color:var(--ink2);border-left:3px solid var(--accent);padding:2px 0 2px 12px;margin:14px 0;max-width:80ch}
table{border-collapse:collapse;width:100%;font-size:13.5px;background:var(--surface);border:1px solid var(--line)}
th,td{padding:7px 10px;border-bottom:1px solid var(--line);text-align:right;font-variant-numeric:tabular-nums;vertical-align:middle}
th{font-weight:700;color:var(--ink2);font-size:12.5px;background:var(--bg)}
td:first-child,th:first-child{text-align:left}
td.num{font-family:var(--mono);font-size:13px}
.bar{display:block;height:6px;border-radius:2px;margin-top:3px;background:var(--c)}
.wrap{overflow-x:auto}
.findings{display:grid;grid-template-columns:1fr 1fr;gap:14px 22px;margin-top:6px}
.f{background:var(--surface);border:1px solid var(--line);padding:12px 14px}
.f h3{font-size:14.5px}
.f p{font-size:13.5px;color:var(--ink2);line-height:1.75;margin:0}
.tag{display:inline-block;font-size:11.5px;padding:1px 7px;border:1px solid var(--line);color:var(--ink2);margin-left:6px;vertical-align:middle;line-height:1.6;font-family:var(--mono)}
@media (max-width:860px){.kpis{grid-template-columns:1fr 1fr}.cols2,.cols3,.findings{grid-template-columns:1fr}}
@media (prefers-reduced-motion:reduce){*{transition:none!important}}
</style>
</head>
<body>
<main id="root"></main>
<script>
const SPEC = __SPEC__;
const cssv = v => getComputedStyle(document.documentElement).getPropertyValue(v).trim();
const col = c => (!c ? cssv("--s1") : c.startsWith("#") ? c : cssv("--" + c));
const rgba = (hex, a) => { const h = hex.replace("#",""); const n = parseInt(h.length===3 ? h.split("").map(x=>x+x).join("") : h, 16); return `rgba(${(n>>16)&255},${(n>>8)&255},${n&255},${a})`; };
const fmt = n => (typeof n === "number" && isFinite(n)) ? Math.round(n).toLocaleString("en-US") : String(n ?? "");
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
function niceTicks(a,b,k){ const span=b-a||1, raw=span/k, p=Math.pow(10,Math.floor(Math.log10(raw))), f=raw/p, step=(f<1.5?1:f<3?2:f<7?5:10)*p; const out=[]; for(let v=Math.ceil(a/step)*step; v<=b+1e-9; v+=step) out.push(+v.toFixed(6)); return out; }

function lineChart(el, series, opt){
  const W=520, H=opt.h||230, m={l:46,r:56,t:10,b:26};
  const n = series[0].values.length;
  const xs = i => m.l + (W-m.l-m.r)*(n>1 ? i/(n-1) : 0.5);
  let ymax = opt.ymax || 0;
  if(!opt.ymax){ series.forEach(s=>{ for(let i=0;i<n;i++){ ymax=Math.max(ymax, s.values[i]||0, s.band?(s.band[i][1]||0):0);} }); ymax = ymax*1.06 || 1; }
  const ys = v => m.t + (H-m.t-m.b)*(1 - (v||0)/ymax);
  const x0 = opt.x0 || 0;
  let g = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(opt.aria||"")}"><g class="axis">`;
  niceTicks(0, ymax, 4).forEach(t=>{ g += `<line class="gridl" x1="${m.l}" x2="${W-m.r}" y1="${ys(t)}" y2="${ys(t)}"/><text x="${m.l-6}" y="${ys(t)+3.5}" text-anchor="end">${fmt(t)}</text>`; });
  const step = n > 16 ? 5 : n > 8 ? 2 : 1;
  for(let i=0;i<n;i+=step) g += `<text x="${xs(i)}" y="${H-8}" text-anchor="middle">${x0+i}</text>`;
  if((n-1)%step) g += `<text x="${xs(n-1)}" y="${H-8}" text-anchor="middle">${x0+n-1}</text>`;
  g += `<line class="axisl" x1="${m.l}" x2="${W-m.r}" y1="${ys(0)}" y2="${ys(0)}"/></g>`;
  series.forEach(s=>{ if(!s.band) return; let p=""; for(let i=0;i<n;i++) p += (i?"L":"M")+xs(i)+","+ys(s.band[i][1]); for(let i=n-1;i>=0;i--) p += "L"+xs(i)+","+ys(s.band[i][0]); g += `<path d="${p}Z" fill="${rgba(s.c,.14)}" stroke="none"/>`; });
  series.forEach(s=>{ let p=""; for(let i=0;i<n;i++) p += (i?"L":"M")+xs(i)+","+ys(s.values[i]); g += `<path d="${p}" fill="none" stroke="${s.c}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>`; });
  const ends = series.map(s=>({y:ys(s.values[n-1]), s})).sort((a,b)=>a.y-b.y);
  for(let i=1;i<ends.length;i++){ if(ends[i].y-ends[i-1].y<12) ends[i].y = ends[i-1].y+12; }
  ends.forEach(e=>{ g += `<text class="endlab" x="${W-m.r+6}" y="${e.y+3.5}" fill="${e.s.c}">${esc(e.s.label||e.s.name)}</text>`; });
  g += `<line class="cur" x1="0" x2="0" y1="${m.t}" y2="${H-m.b}" stroke="var(--ink2)" stroke-width="1" stroke-dasharray="3 3" style="display:none"/>`;
  g += `<rect class="hit" x="${m.l}" y="${m.t}" width="${W-m.l-m.r}" height="${H-m.t-m.b}" fill="transparent"/></svg><div class="tip"></div>`;
  el.innerHTML = g;
  const svg = el.querySelector("svg"), tip = el.querySelector(".tip"), cur = el.querySelector(".cur"), hit = el.querySelector(".hit");
  hit.addEventListener("mousemove", ev=>{
    const r = svg.getBoundingClientRect(); const x = (ev.clientX-r.left)*W/r.width;
    const i = Math.max(0, Math.min(n-1, Math.round((x-m.l)/(W-m.l-m.r)*(n-1))));
    cur.setAttribute("x1", xs(i)); cur.setAttribute("x2", xs(i)); cur.style.display="block";
    tip.innerHTML = `<span class="t">${esc(SPEC.x_label||"x")} ${x0+i}</span><br>` + series.map(s=>`<span style="color:${s.c}">&#9679;</span> ${esc(s.name||s.label)} <b>${fmt(s.values[i])}</b>${s.band?` <span class="t">(${fmt(s.band[i][0])}&ndash;${fmt(s.band[i][1])})</span>`:""}`).join("<br>");
    tip.style.display="block";
    const px = (ev.clientX-r.left), left = px > r.width*0.6 ? px - tip.offsetWidth - 14 : px + 14;
    tip.style.left = left+"px"; tip.style.top = Math.max(0,(ev.clientY-r.top)-10)+"px";
  });
  hit.addEventListener("mouseleave", ()=>{ tip.style.display="none"; cur.style.display="none"; });
}

function legendHtml(items){ return items && items.length ? `<div class="legend">${items.map(l=>`<span style="--c:${col(l.color)}">${esc(l.label)}</span>`).join("")}</div>` : ""; }

function render(){
  const root = document.getElementById("root"); let h = `<h1>${esc(SPEC.title)}</h1>`;
  if(SPEC.subtitle) h += `<p class="lead">${esc(SPEC.subtitle)}</p>`;
  if(SPEC.kpis && SPEC.kpis.length) h += `<div class="kpis">${SPEC.kpis.map(k=>`<div class="kpi"><div class="l">${esc(k.label)}</div><div class="v">${esc(k.value)}</div><div class="d">${esc(k.detail||"")}</div></div>`).join("")}</div>`;
  (SPEC.sections||[]).forEach((sec, si)=>{
    h += `<h2>${esc(sec.title)}</h2>${legendHtml(sec.legend)}<div class="grid cols${sec.cols||2}">`;
    (sec.panels||[]).forEach((p, pi)=>{ h += `<div class="panel"><h3>${esc(p.title)}${p.tag?`<span class="tag">${esc(p.tag)}</span>`:""}</h3>${p.sub?`<div class="sub">${esc(p.sub)}</div>`:""}${legendHtml(p.legend)}<div class="chart" id="c-${si}-${pi}"></div></div>`; });
    h += `</div>`; if(sec.note) h += `<p class="note">${esc(sec.note)}</p>`;
  });
  (SPEC.tables||[]).forEach((t, ti)=>{
    h += `<h2>${esc(t.title)}</h2>`; if(t.lead) h += `<p class="lead">${esc(t.lead)}</p>`;
    const bars = new Set(t.bars||[]); let mx = 0;
    t.rows.forEach(r=>bars.forEach(c=>{ if(typeof r[c]==="number") mx=Math.max(mx,r[c]); }));
    h += `<div class="wrap"><table><tr>${t.columns.map(c=>`<th>${esc(c)}</th>`).join("")}</tr>`;
    t.rows.forEach(r=>{ h += `<tr>${r.map((v,ci)=>{ if(ci===0) return `<td>${esc(v)}</td>`; const num = typeof v==="number"; const bar = bars.has(ci)&&num&&mx>0 ? `<span class="bar" style="--c:${col((t.bar_colors||{})[ci]||"s1")};width:${(100*v/mx).toFixed(1)}%"></span>` : ""; return `<td class="${num?"num":""}">${num?fmt(v):esc(v)}${bar}</td>`; }).join("")}</tr>`; });
    h += `</table></div>`;
  });
  if(SPEC.findings && SPEC.findings.length) h += `<h2>${esc(SPEC.findings_title||"所見")}</h2><div class="findings">${SPEC.findings.map(f=>`<div class="f"><h3>${esc(f.title)}${f.tag?`<span class="tag">${esc(f.tag)}</span>`:""}</h3><p>${esc(f.text)}</p></div>`).join("")}</div>`;
  root.innerHTML = h;
  (SPEC.sections||[]).forEach((sec, si)=>(sec.panels||[]).forEach((p, pi)=>{
    const [a, b] = p.xrange || [0, p.series[0].values.length];
    const series = p.series.map(s=>({name:s.name||s.label, label:s.label, c:col(s.color), values:s.values.slice(a,b), band:s.band?s.band.slice(a,b):undefined}));
    lineChart(document.getElementById(`c-${si}-${pi}`), series, {h:p.h, ymax:p.ymax, x0:a, aria:p.title});
  }));
}
render();
</script>
</body>
</html>
"""


def validate_spec(spec: dict) -> None:
    """系列長の不一致・空パネルを、描く前に ValueError で止める（静かに壊れた図を出さない）."""
    if not spec.get("title"):
        raise ValueError("spec.title が空")
    for si, sec in enumerate(spec.get("sections", [])):
        for pi, p in enumerate(sec.get("panels", [])):
            series = p.get("series") or []
            if not series:
                raise ValueError(f"sections[{si}].panels[{pi}] に系列が無い")
            n = len(series[0]["values"])
            for s in series:
                if len(s["values"]) != n:
                    raise ValueError(f"sections[{si}].panels[{pi}] '{p.get('title')}': 系列長が不一致 ({len(s['values'])} != {n})")
                band = s.get("band")
                if band is not None and (len(band) != n or any(len(b) != 2 for b in band)):
                    raise ValueError(f"sections[{si}].panels[{pi}] '{p.get('title')}': band の形が [[lo, hi], …] × {n} ではない")
    for ti, t in enumerate(spec.get("tables", [])):
        w = len(t.get("columns") or [])
        if w == 0 or any(len(r) != w for r in t.get("rows", [])):
            raise ValueError(f"tables[{ti}]: 列数 {w} と行の長さが合わない")


def build_timeseries(spec: dict, out_path: str | Path | None = None) -> str:
    """仕様 dict から自己完結 HTML を作る。`out_path` を渡せば書き出す."""
    validate_spec(spec)
    page = (_PAGE.replace("__TITLE__", html.escape(str(spec["title"])))
                 .replace("__SPEC__", json.dumps(spec, ensure_ascii=False, separators=(",", ":"))
                          .replace("</", "<\\/")))
    if out_path is not None:
        Path(out_path).write_text(page, encoding="utf-8")
    return page
