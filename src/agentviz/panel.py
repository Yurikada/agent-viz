"""人間↔エージェント双方向パネル（Gradio + MCPサーバー）。

人間: ブラウザで試行台帳とヒートマップを見て、層別の指摘
      （このseed群/fold/期間が弱い）を構造化して投函する。
エージェント: 同じアプリがMCPサーバーにもなる（mcp_server=True）。
      list_feedback で指摘を読み、対応後 resolve_feedback で閉じる。
      Claude Code への登録:
        claude mcp add --transport http agentviz http://127.0.0.1:7861/gradio_api/mcp/

起動: .venv\\Scripts\\python.exe -m agentviz.panel
"""

from __future__ import annotations

import json
import os

import gradio as gr

from .feedback import PRIORITIES, FeedbackStore
from .ledger import TrialLedger, list_projects
from .report import case_heatmap_figure

VIEW_LIMIT = 20

_store = FeedbackStore()


# ---------- エージェント向けAPI（MCPツールにもなる） ----------

def list_trials(project: str, limit: int = 20) -> str:
    """指定プロジェクトの直近の試行一覧をJSONで返す。

    Args:
        project: プロジェクト名（MLflow実験名）
        limit: 返す試行数の上限（直近から）
    """
    if project not in list_projects():
        return json.dumps({"error": f"unknown project {project!r}",
                           "projects": list_projects()}, ensure_ascii=False)
    records = TrialLedger(project).fetch_trials(limit=int(limit))
    return json.dumps(
        [
            {
                "trial_name": r.trial_name,
                "created_at": r.created_at,
                r.primary_metric: r.primary_value,
                "comment": r.comment,
                "n_cases": len(r.cases),
            }
            for r in records
        ],
        ensure_ascii=False,
    )


def list_feedback(project: str = "", status: str = "open") -> str:
    """人間からの層別フィードバックをJSONで返す。

    Args:
        project: プロジェクト名で絞り込み（空なら全件）
        status: "open" | "resolved" | "" (全件)
    """
    items = _store.list(project=project or None, status=status or None)
    return json.dumps([f.to_dict() for f in items], ensure_ascii=False)


def resolve_feedback(feedback_id: str, resolution: str) -> str:
    """フィードバックに対応した内容を記録して閉じる。

    Args:
        feedback_id: list_feedback が返す id
        resolution: 何をどう対応したかの説明
    """
    fb = _store.resolve(feedback_id, resolution)
    return json.dumps(fb.to_dict(), ensure_ascii=False)


def add_feedback(project: str, instruction: str, trials: str = "",
                 cases: str = "", priority: str = "normal") -> str:
    """フィードバックを追加する（主に人間UI用。trials/casesはカンマ区切り）。

    Args:
        project: プロジェクト名
        instruction: 指摘・指示の本文
        trials: 対象試行名（カンマ区切り、省略可）
        cases: 対象ケースID（カンマ区切り、省略可）
        priority: low | normal | high
    """
    fb = _store.add(
        project=project,
        instruction=instruction,
        trials=[t.strip() for t in trials.split(",") if t.strip()],
        cases=[c.strip() for c in cases.split(",") if c.strip()],
        priority=priority,
    )
    return json.dumps(fb.to_dict(), ensure_ascii=False)


# ---------- 人間向けUI ----------

def _load_view(project: str):
    if not project:
        return [], None, gr.update(choices=[]), gr.update(choices=[])
    ledger = TrialLedger(project)
    records = ledger.fetch_trials(limit=VIEW_LIMIT)
    rows = [
        [r.trial_name, r.created_at, r.primary_value, r.comment]
        for r in records
    ]
    fig = case_heatmap_figure(records, records[0].higher_is_better) if records else None
    trial_names = [r.trial_name for r in records]
    case_ids = sorted({c.case_id for r in records for c in r.cases})
    return (
        rows,
        fig,
        gr.update(choices=trial_names, value=[]),
        gr.update(choices=case_ids, value=[]),
    )


def _submit(project, trials, cases, instruction, priority):
    try:
        fb = _store.add(project=project, instruction=instruction,
                        trials=trials or [], cases=cases or [], priority=priority)
    except ValueError as e:
        return f"⚠ {e}", _feedback_rows()
    return f"投函しました: id={fb.id}", _feedback_rows()


def _resolve_ui(feedback_id, resolution):
    try:
        fb = _store.resolve(feedback_id.strip(), resolution)
    except (KeyError, ValueError) as e:
        return f"⚠ {e}", _feedback_rows()
    return f"クローズ: id={fb.id}", _feedback_rows()


def _feedback_rows():
    return [
        [f.id, f.status, f.priority, f.project, ", ".join(f.trials),
         ", ".join(f.cases), f.instruction, f.resolution]
        for f in reversed(_store.list())
    ]


FEEDBACK_HEADERS = ["id", "status", "priority", "project", "trials", "cases",
                    "instruction", "resolution"]


def build_app() -> gr.Blocks:
    with gr.Blocks(title="agentviz panel") as app:
        gr.Markdown("## agentviz — 試行台帳と層別フィードバック")
        with gr.Row():
            project = gr.Dropdown(
                label="project", choices=list_projects(), scale=3
            )
            reload_btn = gr.Button("再読込", scale=1)
        trials_df = gr.Dataframe(
            headers=["trial", "created", "primary", "comment"],
            label=f"試行台帳（直近{VIEW_LIMIT}件）", interactive=False,
        )
        heatmap = gr.Plot(label="ケース別×試行別 相対スコア")

        gr.Markdown("### 層別フィードバックを投函")
        with gr.Row():
            sel_trials = gr.Dropdown(label="対象試行（複数可）", choices=[],
                                     multiselect=True, allow_custom_value=True)
            sel_cases = gr.Dropdown(label="対象ケース（複数可）", choices=[],
                                    multiselect=True, allow_custom_value=True)
            priority = gr.Radio(label="優先度", choices=list(PRIORITIES),
                                value="normal")
        instruction = gr.Textbox(
            label="指摘・指示",
            placeholder="例: seed_0020〜0029 の劣化が大きい。大N帯の近傍選択を見直して",
            lines=2,
        )
        submit_btn = gr.Button("投函", variant="primary")
        submit_msg = gr.Markdown()

        gr.Markdown("### フィードバック一覧（新しい順）")
        fb_df = gr.Dataframe(headers=FEEDBACK_HEADERS, interactive=False,
                             value=_feedback_rows())
        with gr.Row():
            res_id = gr.Textbox(label="id", scale=1)
            res_note = gr.Textbox(label="対応内容", scale=3)
            res_btn = gr.Button("クローズ", scale=1)

        # UI内部コールバックはMCPツールとして露出させない (api_name=False)
        view_outputs = [trials_df, heatmap, sel_trials, sel_cases]
        # change はブラウザ環境によって発火しないことがあるため select も併用する
        project.change(_load_view, [project], view_outputs, api_name=False)
        project.select(_load_view, [project], view_outputs, api_name=False)
        app.load(lambda: gr.update(choices=list_projects()), None, [project],
                 api_name=False)
        reload_btn.click(
            lambda p: (gr.update(choices=list_projects()), *_load_view(p)),
            [project], [project, *view_outputs], api_name=False,
        )
        submit_btn.click(_submit, [project, sel_trials, sel_cases, instruction, priority],
                         [submit_msg, fb_df], api_name=False)
        res_btn.click(_resolve_ui, [res_id, res_note], [submit_msg, fb_df],
                      api_name=False)

        # エージェント向けMCPツール（UIには出ないAPIエンドポイント）
        gr.api(list_trials, api_name="list_trials")
        gr.api(list_feedback, api_name="list_feedback")
        gr.api(resolve_feedback, api_name="resolve_feedback")
        gr.api(add_feedback, api_name="add_feedback")
    return app


def main():
    port = int(os.environ.get("AGENTVIZ_PANEL_PORT", "7861"))
    build_app().launch(
        server_name="127.0.0.1", server_port=port,
        mcp_server=True, inbrowser=False, quiet=False,
    )


if __name__ == "__main__":
    main()
