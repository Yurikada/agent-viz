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
import sys

import gradio as gr

from .decisions import DecisionError, DecisionStore
from .viewstate import ViewStateStore, ViewStateError
from .feedback import PRIORITIES, FeedbackStore
from .ledger import TrialLedger, list_projects
from . import report as _report
from .report import (
    case_detail_figure,
    case_heatmap_figure,
    decision_leverage_figure,
    paired_diff_figure,
)

VIEW_LIMIT = 20

_store = FeedbackStore()
_decisions = DecisionStore()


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


def list_decisions(project: str = "", status: str = "open") -> str:
    """決定点をJSONで返す。決められる状態のものには ready=true が付く。

    Args:
        project: プロジェクト名で絞り込み（空なら全件）
        status: "open" | "decided" | "superseded" | "" （全件）
    """
    ready_ids = {d.id for d in _decisions.ready(project or None)}
    items = _decisions.list(project or None, status or None)
    return json.dumps(
        [{**d.to_dict(), "ready": d.id in ready_ids} for d in items],
        ensure_ascii=False,
    )


def propose_decision(
    project: str,
    question: str,
    options: str,
    blocks: str = "",
    vault_ref: str = "",
) -> str:
    """決定点を登録する。人間が選ぶための選択肢を並べる。採用は行わない。

    Args:
        project: プロジェクト名
        question: 決めるべき問い
        options: 選択肢。JSON配列（key/summary/measured/evidence_trials/note）か、
            "A: 現状維持" 形式をカンマではなく改行で区切った文字列
        blocks: この決定が決まるまで進めない decision id（カンマ区切り、省略可）
        vault_ref: Vault側の記述への参照（正本はVault）
    """
    parsed = options.strip()
    if parsed.startswith("["):
        opts = json.loads(parsed)
    else:
        opts = [line for line in parsed.splitlines() if line.strip()]
    try:
        d = _decisions.propose(
            project=project, question=question, options=opts,
            blocks=[b.strip() for b in blocks.split(",") if b.strip()],
            vault_ref=vault_ref,
        )
    except (DecisionError, json.JSONDecodeError) as e:
        return json.dumps({"error": str(e)}, ensure_ascii=False)
    return json.dumps(d.to_dict(), ensure_ascii=False)


def revise_option(decision_id: str, key: str, evidence_trials: str = "",
                  measured: str = "", note: str = "", reason: str = "") -> str:
    """選択肢1つの根拠の状態（evidence_trials / measured / note）を改訂する。

    採用（chosen / rationale）には触れない帳簿付け専用の口。
    未測定→測定済みへの更新や、効き幅の前提『1決定=1因子』を満たすよう
    根拠試行を組み直すときに使う。空文字の項目は変更しない。

    Args:
        decision_id: list_decisions が返す id
        key: 対象の選択肢キー
        evidence_trials: 根拠試行名（カンマ区切り。空なら変更しない）
        measured: "true" | "false"（空なら変更しない）
        note: 選択肢の注記（空なら変更しない）
        reason: なぜ根拠が変わったのか（必須）
    """
    kwargs: dict = {}
    if evidence_trials.strip():
        kwargs["evidence_trials"] = [t.strip() for t in evidence_trials.split(",")
                                     if t.strip()]
    if measured.strip():
        if measured.strip().lower() not in ("true", "false"):
            return json.dumps({"error": "measured must be 'true' or 'false'"},
                              ensure_ascii=False)
        kwargs["measured"] = measured.strip().lower() == "true"
    if note.strip():
        kwargs["note"] = note
    try:
        d = _decisions.revise_option(decision_id.strip(), key.strip(),
                                     reason=reason, **kwargs)
    except (DecisionError, KeyError) as e:
        return json.dumps({"error": str(e)}, ensure_ascii=False)
    return json.dumps(d.to_dict(), ensure_ascii=False)


def decide(decision_id: str, chosen: str, rationale: str, vault_ref: str = "") -> str:
    """決定点に対して選択肢を1つ選んで閉じる。**人間の判断を記録するための口である。**

    Args:
        decision_id: list_decisions が返す id
        chosen: 選んだ選択肢のキー。登録済みのものに限る
        rationale: なぜそれを選んだかの理由（必須）
        vault_ref: Vault側の記述への参照
    """
    try:
        d = _decisions.decide(decision_id.strip(), chosen.strip(), rationale,
                              vault_ref=vault_ref)
    except (DecisionError, KeyError) as e:
        return json.dumps({"error": str(e)}, ensure_ascii=False)
    return json.dumps(d.to_dict(), ensure_ascii=False)


def _project_records(project: str):
    """プロジェクトの全試行を返す。未知のプロジェクトはエラー辞書を返す。"""
    if project not in list_projects():
        return None, {"error": f"unknown project {project!r}",
                      "projects": list_projects()}
    return TrialLedger(project).fetch_trials(), None


def compare_trials(project: str, baseline: str, candidate: str,
                   cases: str = "") -> str:
    """2試行をケース単位で引き算した判断ビューをJSONで返す。

    図の下にあるデータそのもの（平均・中央値・勝敗・ケース別差）を返す。
    平均の符号とケース多数決が食い違う場合 agrees=false になり、
    その場合は順位を主張できない。

    cases を渡すと集計をその部分集合に限る。両試行で条件が同じでないケースを
    平均に混ぜないための口（RSNAでは勾配が来ていない3ラベルの差がノイズなのに
    12ラベルの平均を薄め、平均 -0.040 / 中央値 -0.104 と3倍ずれた）。
    外したケースは excluded_cases に必ず入る。黙って落とすと「全ケースを見た」と
    読めてしまい、順位の主張として不正確になるため。

    **符号は「候補が良ければ負」に正規化してある。**指標の向きを気にせず読める
    ようにするためだが、その代わり**引き算の向きは指標によって変わる**。
    大きいほど良い指標（AUC など）では diffs は `基準 − 候補`、
    小さいほど良い指標（RMSE など）では `候補 − 基準` になる。
    「候補 − 基準」と決め打ちすると前者で逆に読む。実際の向きは返り値の
    `diff_definition` と `higher_is_better` が名乗るので、そちらを見る。

    Args:
        project: プロジェクト名（MLflow実験名）
        baseline: 基準側の試行名
        candidate: 候補側の試行名（差が負なら候補が良い。引き算の向きは
            diff_definition を見る）
        cases: 集計対象の case_id（カンマ区切り。空なら全ケース）
    """
    records, err = _project_records(project)
    if err:
        return json.dumps(err, ensure_ascii=False)
    sub = [c.strip() for c in cases.split(",") if c.strip()] or None
    try:
        d = _report.paired_diff(records, baseline, candidate, sub)
    except ValueError as e:
        return json.dumps({"error": str(e)}, ensure_ascii=False)
    return json.dumps(d, ensure_ascii=False)


def point_at_comparison(project: str, baseline: str, candidate: str,
                        note: str, exclude: str = "") -> str:
    """**人間のパネルに、いま自分が見ている比較を映す。**

    読み取りツールは自分の手元に数字を出すだけで、人間が別の比較を見ていれば
    話が噛み合わない。「9ラベルに絞ると8勝1敗」と言葉で条件を伝え直すのは
    伝言ゲームになり、実際に「除外したのか全部見たのか」が曖昧になった。

    ここで置いた指差しはパネルの再読込で適用され、基準・候補・集計から外す
    ケースがその通りに設定される。**台帳も決定も書き換えない**。所見でも
    判断でもなく、視点を合わせるためのポインタである。

    note は必須。理由の書かれていない画面変更は、人間から見れば
    「勝手に表示が変わった」でしかない。

    Args:
        project: プロジェクト名
        baseline: 基準側の試行名
        candidate: 候補側の試行名
        note: なぜこの比較を見せたいのか（必須）
        exclude: 集計から外す case_id（カンマ区切り、省略可）
    """
    records, err = _project_records(project)
    if err:
        return json.dumps(err, ensure_ascii=False)
    drop = [c.strip() for c in exclude.split(",") if c.strip()]
    ids = {c.case_id for r in records for c in r.cases}
    unknown = sorted(set(drop) - ids)
    if unknown:
        return json.dumps({"error": f"unknown cases {unknown}"}, ensure_ascii=False)
    keep = sorted(ids - set(drop)) if drop else None
    try:
        d = _report.paired_diff(records, baseline, candidate, keep)
    except ValueError as e:
        return json.dumps({"error": str(e)}, ensure_ascii=False)
    try:
        ptr = ViewStateStore().point(project, baseline, candidate, drop, note)
    except ViewStateError as e:
        return json.dumps({"error": str(e)}, ensure_ascii=False)
    # 指差しと同時に、その比較の数字も返す。人間の画面と自分の手元を
    # 同じ呼び出しで揃えるため（別々に取ると食い違いうる）。
    return json.dumps({"pointer": ptr.to_dict(), "paired_diff": d},
                      ensure_ascii=False)


def list_examples(project: str, trial: str, case_id: str = "",
                  sort: str = "abs_error", limit: int = 50) -> str:
    """ケースの中身（実例）を1試行ぶん並べてJSONで返す。

    case は集計の器でしかなく、その中で何が起きたかは台帳から見えなかった。
    「Baker's が弱い」までは人間と共有できても、どの実例をどう外したかは
    残らないので、双方が別のものを思い浮かべたまま議論することになる。

    既定は誤差の大きい順。**y_true の無い実例を0として扱わない**ので、
    正解が1件も無ければ誤差では並べられず、`sort_fallback` に何をしたかが入る。

    Args:
        project: プロジェクト名（MLflow実験名）
        trial: 試行名
        case_id: 絞り込むケース（空なら全ケース）
        sort: abs_error / error / y_pred / example_id
        limit: 返す件数
    """
    records, err = _project_records(project)
    if err:
        return json.dumps(err, ensure_ascii=False)
    try:
        return json.dumps(_report.example_rows(records, trial, case_id, sort, limit),
                          ensure_ascii=False)
    except ValueError as e:
        return json.dumps({"error": str(e)}, ensure_ascii=False)


def compare_examples(project: str, baseline: str, candidate: str,
                     case_id: str = "", limit: int = 20) -> str:
    """同じ実例を2試行がどう違えたかをJSONで返す。**議論の共有物。**

    集計の差（paired_diff）は「どのケースで効いたか」までしか言えない。
    その中のどの実例で何が変わったのかを見ないと、原因の議論が
    「たぶん教師が悪い」「たぶん画像が難しい」の水掛け論になる。

    符号は paired_diff と揃える（負なら候補が良い）。ただし**どちらが良いかを
    言えるのは y_true があるときだけ**で、無い実例は delta が None になり
    `n_not_comparable` に数えられる。予測の差 pred_shift は出るが、
    それは「違う」であって「良い」ではない。

    Args:
        project: プロジェクト名（MLflow実験名）
        baseline: 基準側の試行名
        candidate: 候補側の試行名（delta が負なら候補が良い）
        case_id: 絞り込むケース（空なら全ケース）
        limit: 返す件数（差の大きい順）
    """
    records, err = _project_records(project)
    if err:
        return json.dumps(err, ensure_ascii=False)
    try:
        return json.dumps(
            _report.example_disagreements(records, baseline, candidate,
                                          case_id, limit),
            ensure_ascii=False)
    except ValueError as e:
        return json.dumps({"error": str(e)}, ensure_ascii=False)


def point_at_examples(project: str, baseline: str, candidate: str,
                      case_id: str, example_ids: str = "",
                      note: str = "") -> str:
    """実例まで人間の画面を合わせ、**同じ呼び出しでその中身も返す**。

    比較の指差し（point_at_comparison）は「どの2試行をどのケース集合で見るか」
    までだった。原因の議論は実例の上で起きるので、そこまで合わせる口を分ける。

    数字と画面を別々に取ると食い違いうるので、指差しと同時に
    `compare_examples` と同じ内容を返す。`note` は必須で、理由の無い画面変更は
    人間から見れば「勝手に変わった」でしかない。

    Args:
        project: プロジェクト名（MLflow実験名）
        baseline: 基準側の試行名
        candidate: 候補側の試行名
        case_id: 開くケース（必須。同名 example_id が別ケースにありうるため）
        example_ids: 強調する実例（カンマ区切り。空なら差の大きい順に表示）
        note: なぜこの実例を見せたいのか（必須）
    """
    ids = [e.strip() for e in example_ids.split(",") if e.strip()]
    if not case_id:
        return json.dumps({"error": "case_id は必須（どのケースの実例か）"},
                          ensure_ascii=False)
    records, err = _project_records(project)
    if err:
        return json.dumps(err, ensure_ascii=False)
    try:
        rows = _report.example_disagreements(records, baseline, candidate,
                                             case_id, limit=max(len(ids), 20))
        ptr = ViewStateStore().point(project, baseline, candidate, exclude=[],
                                     note=note, by="agent", case_id=case_id,
                                     example_ids=ids)
    except (ValueError, ViewStateError) as e:
        return json.dumps({"error": str(e)}, ensure_ascii=False)
    return json.dumps({"pointer": ptr.to_dict(), "examples": rows},
                      ensure_ascii=False)


def clear_comparison_pointer(project: str) -> str:
    """比較の指差しを解除する。パネルは既定（上位2試行）へ戻る。

    Args:
        project: プロジェクト名
    """
    ViewStateStore().clear(project)
    return json.dumps({"cleared": project}, ensure_ascii=False)


def strata_means(project: str, strata: str, rest_label: str = "その他") -> str:
    """ケースを層に分けた試行×層の平均をJSONで返す。

    平均だけでは見えない「この層では順位が入れ替わる」を出すためのビュー。
    層の定義（どのケースが難しいか）はドメイン知識なので呼び出し側が渡す。

    Args:
        project: プロジェクト名（MLflow実験名）
        strata: JSONオブジェクト {層名: [case_id, ...]}。層は排他であること。
            どの層にも属さないケースは rest_label の層に自動でまとまる
        rest_label: 未指定ケースをまとめる層の名前
    """
    records, err = _project_records(project)
    if err:
        return json.dumps(err, ensure_ascii=False)
    try:
        parsed = json.loads(strata)
        rows = _report.strata_means(records, parsed, rest_label=rest_label)
    except (json.JSONDecodeError, ValueError, TypeError, AttributeError) as e:
        return json.dumps({"error": str(e)}, ensure_ascii=False)
    return json.dumps(rows, ensure_ascii=False)


def decision_leverage(project: str, groups: str) -> str:
    """決定ごとの効き幅（選択肢間で主要メトリクスが動く幅）をJSONで返す。

    値が意味を持つ前提が2つある（結果の premises にも同じ文を返す）:
    (1) 各グループの試行はその決定以外の因子を固定していること。
    (2) 選択肢はまだ生きているものだけであること。

    Args:
        project: プロジェクト名（MLflow実験名）
        groups: JSONオブジェクト {決定名: [試行名, ...]}
    """
    records, err = _project_records(project)
    if err:
        return json.dumps(err, ensure_ascii=False)
    by_name = {r.trial_name: r for r in records}
    try:
        parsed = json.loads(groups)
        grouped = {}
        for name, trial_names in parsed.items():
            missing = [t for t in trial_names if t not in by_name]
            if missing:
                return json.dumps(
                    {"error": f"unknown trials {missing}",
                     "trials": sorted(by_name)}, ensure_ascii=False)
            grouped[name] = [by_name[t] for t in trial_names]
        rows = _report.decision_leverage(grouped)
    except (json.JSONDecodeError, ValueError, TypeError, AttributeError) as e:
        return json.dumps({"error": str(e)}, ensure_ascii=False)
    return json.dumps({
        "premises": [
            "各グループの試行は、その決定以外の因子を固定していること"
            "（混ざっている場合、値は上限であって効き幅ではない）",
            "選択肢はまだ生きているものだけであること"
            "（落選済みを含めると決定の重要度を過大評価する）",
        ],
        "leverage": rows,
    }, ensure_ascii=False)


def headroom(project: str, real: str, oracle: str, threshold: str = "") -> str:
    """オラクル診断による改善余地（headroom）をJSONで返す。

    「制約を緩める系」の案（scheduled sampling等）は、実装前にオラクル
    （制約を外した診断走行）で上限を測るのが安い。この口はその読み取り用。
    前提はpremisesとして毎回同梱される（オラクル自体は採用不可、など）。

    Args:
        project: プロジェクト名（MLflow実験名）
        real: 実運用側の試行名
        oracle: オラクル診断の試行名（意図的に制約を外した走行）
        threshold: 採用ライン（例: CV→LB換算レート）。省略可
    """
    records, err = _project_records(project)
    if err:
        return json.dumps(err, ensure_ascii=False)
    try:
        th = float(threshold) if threshold.strip() else None
        out = _report.headroom(records, real, oracle, threshold=th)
    except ValueError as e:
        return json.dumps({"error": str(e)}, ensure_ascii=False)
    return json.dumps(out, ensure_ascii=False)


def archive_trial(project: str, trial_name: str, archived: str = "true") -> str:
    """試行をアーカイブ（既定ビューから非表示）する。削除ではなく可逆。

    フェーズが進んで決着済みの試行が残っていると、ヒートマップ等の
    可視化の分解能が下がる。履歴・アーティファクトはMLflowに残り、
    archived="false" でいつでも戻せる。

    Args:
        project: プロジェクト名（MLflow実験名）
        trial_name: 対象の試行名
        archived: "true"（アーカイブ）| "false"（復帰）
    """
    if project not in list_projects():
        return json.dumps({"error": f"unknown project {project!r}",
                           "projects": list_projects()}, ensure_ascii=False)
    if archived.strip().lower() not in ("true", "false"):
        return json.dumps({"error": "archived must be 'true' or 'false'"},
                          ensure_ascii=False)
    flag = archived.strip().lower() == "true"
    n = TrialLedger(project).set_archived(trial_name, flag)
    if n == 0:
        return json.dumps({"error": f"no run named {trial_name!r}"},
                          ensure_ascii=False)
    return json.dumps({"trial_name": trial_name, "archived": flag,
                       "runs_updated": n}, ensure_ascii=False)


def case_scores(project: str, case_id: str = "") -> str:
    """ケース別の生スコアをJSONで返す。最良値が低い順（難易度ではない）。

    相対ヒートマップ（ケース内正規化）ではケースの絶対水準が消える。
    低い理由（本当に難しい / 試していない / 教師が無い）まではこのビューでは言えない。
    ここは正規化前の生スコアで、そのケースでの最良値が低い順に並ぶ。
    各行: {case_id, best, worst, spread, scores: {試行名: スコア|null}}。

    Args:
        project: プロジェクト名（MLflow実験名）
        case_id: 指定するとそのケース1件だけを返す（省略で全ケース）
    """
    records, err = _project_records(project)
    if err:
        return json.dumps(err, ensure_ascii=False)
    try:
        rows = _report.case_scores(records)
    except ValueError as e:
        return json.dumps({"error": str(e)}, ensure_ascii=False)
    if case_id.strip():
        picked = [r for r in rows if r["case_id"] == case_id.strip()]
        if not picked:
            return json.dumps(
                {"error": f"unknown case {case_id.strip()!r}",
                 "cases": [r["case_id"] for r in rows]}, ensure_ascii=False)
        rows = picked
    return json.dumps(rows, ensure_ascii=False)


def list_metric(project: str, metric: str) -> str:
    """任意メトリクスの試行横断の値をJSONで返す。

    主要メトリクス（CV平均）に出ない値のための口。extra_metrics に入れた
    CV外の副作用（例: House Prices の test Id=2550 予測）をエージェントが
    そのまま読める。

    Args:
        project: プロジェクト名（MLflow実験名）
        metric: メトリクス名。持たない試行は結果に出ない
    """
    records, err = _project_records(project)
    if err:
        return json.dumps(err, ensure_ascii=False)
    rows = [
        {"trial_name": r.trial_name, metric: float(r.metrics[metric])}
        for r in records if metric in r.metrics
    ]
    if not rows:
        known = sorted({m for r in records for m in r.metrics})
        return json.dumps({"error": f"no record has metric {metric!r}",
                           "metrics": known}, ensure_ascii=False)
    return json.dumps(rows, ensure_ascii=False)


# ---------- 人間向けUI ----------

def _case_detail_frame(records):
    """ケース別生スコアの表示用DataFrame。最良値が低いケースが上。"""
    import pandas as pd

    if not records or not any(r.cases for r in records):
        return pd.DataFrame()
    rows = _report.case_scores(records)
    return pd.DataFrame([
        {"case": r["case_id"],
         "best": round(r["best"], 5),
         "spread": round(r["spread"], 5),
         **{n: (round(v, 5) if v is not None else None)
            for n, v in r["scores"].items()}}
        for r in rows
    ])


EXAMPLE_HEADERS = ["example_id", "y_true", "基準の予測", "候補の予測",
                   "delta(負=候補が良い)", "比較可能"]


def _examples_view(project, ptr, records):
    """指差しが実例まで指しているときだけ中身を開く。

    指していないのに勝手に何かを開かないのは、人間が見ているものを
    エージェントが黙って変えないという viewstate の約束と同じ理由。
    """
    has_ex = any(r.examples for r in records)
    if not has_ex:
        return ("この台帳には実例が入っていない。取込側で `examples` を渡すと"
                "ケースの中身を開けるようになる。", [])
    if not (ptr and ptr.case_id):
        return ("実例の指差しなし。`point_at_examples` でケースを指すと"
                "ここに中身が出る。", [])
    try:
        d = _report.example_disagreements(records, ptr.baseline, ptr.candidate,
                                          ptr.case_id, limit=50)
    except ValueError as e:
        return ("⚠ %s" % e, [])
    focus = set(ptr.example_ids)
    rows = []
    for r in d["rows"]:
        mark = "★ " if r["example_id"] in focus else ""
        rows.append([mark + r["example_id"], r["y_true"],
                     round(r["y_pred_baseline"], 4),
                     round(r["y_pred_candidate"], 4),
                     None if r["delta"] is None else round(r["delta"], 4),
                     "○" if r["comparable"] else "×"])
    md = ("**ケース `%s` の実例**（%s → %s）。%s\n\n"
          "候補 %d勝 %d敗 / 比較不能 %d件。★ はエージェントが名指しした行。"
          % (ptr.case_id, ptr.baseline, ptr.candidate, d["delta_definition"],
             d["candidate_wins"], d["baseline_wins"], d["n_not_comparable"]))
    if d["n_not_comparable"]:
        md += ("\n\n⚠ y_true の無い実例は delta が空欄。予測は違っても"
               "**どちらが良いかは言えない**。")
    return md, rows


def _load_view(project: str):
    if not project:
        # 下の本経路と**同じ 17 個**を同じ順で返す。以前は 15 個しか返しておらず、
        # project が空のまま「再読込」を押すと Gradio が 18 出力（project＋17）に対して
        # 16 値しか受け取れず全欄エラーになっていた（2026-09-04 実測）。
        return (
            [],                                     # trials_df
            None,                                   # heatmap
            None,                                   # case_plot
            gr.update(value=None),                  # case_df
            gr.update(choices=[], value=[]),        # sel_trials
            gr.update(choices=[], value=[]),        # sel_cases
            gr.update(choices=[], value=None),      # cmp_a
            gr.update(choices=[], value=None),      # cmp_b
            gr.update(choices=[], value=[]),        # cmp_drop
            None,                                   # paired
            "",                                     # ptr_banner
            None,                                   # leverage
            gr.update(choices=[], value=None),      # hr_real
            gr.update(choices=[], value=None),      # hr_oracle
            None,                                   # hr_plot
            "",                                     # examples_md
            [],                                     # examples_df
        )
    ledger = TrialLedger(project)
    records = ledger.fetch_trials(limit=VIEW_LIMIT)
    rows = [
        [r.trial_name, r.created_at, r.primary_value, r.comment]
        for r in records
    ]
    fig = case_heatmap_figure(records, records[0].higher_is_better) if records else None
    trial_names = [r.trial_name for r in records]
    case_ids = sorted({c.case_id for r in records for c in r.cases})
    # 差の既定は上位2件。順位表だけでは差の出どころが読めないため最初から出す。
    ranked = sorted(records, key=lambda r: r.primary_value,
                    reverse=records[0].higher_is_better) if records else []
    default_b = ranked[0].trial_name if ranked else None
    default_a = ranked[1].trial_name if len(ranked) > 1 else None
    # エージェントの指差し（viewstate）。あれば比較の初期値に使う。
    # **人間の選択を黙って上書きしない**ため、適用したことと理由を画面に出し、
    # 解除の口（下の「指差しを解除」）を必ず添える。
    ptr = ViewStateStore().current(project)
    ptr_a, ptr_b, ptr_drop = default_a, default_b, []
    ptr_msg = ""
    if ptr and ptr.baseline in trial_names and ptr.candidate in trial_names:
        ptr_a, ptr_b = ptr.baseline, ptr.candidate
        ptr_drop = [c for c in ptr.exclude if c in case_ids]
        ptr_msg = ("**%s が %s に指定した比較を表示しています。**\n\n"
                   "> %s\n\n"
                   "基準 `%s` → 候補 `%s`"
                   % (ptr.by, ptr.created_at, ptr.note, ptr.baseline,
                      ptr.candidate))
        if ptr_drop:
            ptr_msg += "　集計から外す: " + ", ".join(ptr_drop)

    return (
        rows,
        fig,
        case_detail_figure(records) if any(r.cases for r in records) else None,
        _case_detail_frame(records),
        gr.update(choices=trial_names, value=[]),
        gr.update(choices=case_ids, value=[]),
        gr.update(choices=trial_names, value=ptr_a),
        gr.update(choices=trial_names, value=ptr_b),
        gr.update(choices=case_ids, value=ptr_drop),
        _paired_plot(project, ptr_a, ptr_b, ptr_drop),
        ptr_msg,
        _leverage_plot(project),
        gr.update(choices=trial_names, value=None),
        gr.update(choices=trial_names, value=None),
        None,
        *_examples_view(project, ptr, records),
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

DECISION_HEADERS = ["id", "状態", "project", "問い", "選択肢",
                    "未測定", "選択", "理由", "Vault"]


def _decision_rows(project=None):
    ready = {d.id for d in _decisions.ready(project or None)}
    rows = []
    for d in reversed(_decisions.list(project or None)):
        # 未測定の選択肢を明示する。測った中で最良を「最良」と誤読させないため。
        state = d.status if d.status != "open" else (
            "決められる" if d.id in ready else "待ち"
        )
        rows.append([
            d.id, state, d.project, d.question,
            " / ".join(f"{o.key}{'' if o.measured else '*'}" for o in d.options),
            ", ".join(d.unmeasured) or "-",
            d.chosen or "-", d.rationale or "-", d.vault_ref or "-",
        ])
    return rows


def _headroom_plot(project, real, oracle, threshold):
    if not (project and real and oracle) or real == oracle:
        return None
    records = TrialLedger(project).fetch_trials()
    try:
        th = float(threshold) if str(threshold).strip() else None
        return _report.headroom_figure(records, real, oracle, threshold=th)
    except ValueError:
        return None


def _clear_pointer(project):
    """指差しを解除する。人間が自分の選択へ戻れる口を必ず用意する。"""
    if not project:
        return ""
    ViewStateStore().clear(project, by="human")
    return "指差しを解除しました。「再読込」で既定の比較に戻ります。"


def _paired_plot(project, baseline, candidate, drop=None):
    """任意の2試行を対比する。レポートは上位2件を自動で選ぶが、
    平均と多数決が食い違うペアはそこに出てこないことがある。

    drop に挙げたケースは**集計から外す**。両試行で条件が同じでないケースを
    平均に混ぜないための口（RSNAでは勾配の来ていない3ラベルの差がノイズなのに
    12ラベルの平均を薄め、平均 -0.040 に対し中央値 -0.104 と3倍ずれた）。
    外したケースは図から消さず灰色で残るので、何を外したかは目で確認できる。
    """
    if not (project and baseline and candidate):
        return None
    if baseline == candidate:
        return None
    records = TrialLedger(project).fetch_trials()
    keep = None
    if drop:
        ids = {c.case_id for r in records for c in r.cases}
        keep = sorted(ids - set(drop))
        if not keep:
            return None
    try:
        return paired_diff_figure(records, baseline, candidate, keep)
    except ValueError:
        return None


def _leverage_plot(project):
    """決定点の evidence_trials を束ねて、決定ごとの効き幅を出す。

    効き幅は**まだ生きている選択肢**の上で測るべきである。落選済みの選択肢を
    含めると決定の重要度を過大評価する（House Pricesで実際に起きた）。
    ここでは決定点に登録された選択肢だけを使う。
    """
    if not project:
        return None
    by_name = {r.trial_name: r for r in TrialLedger(project).fetch_trials()}
    groups = {}
    for d in _decisions.list(project):
        picked = [by_name[t] for o in d.options for t in o.evidence_trials
                  if t in by_name]
        if len(picked) >= 2:
            label = d.question if len(d.question) <= 28 else d.question[:27] + "…"
            groups[f"{label} [{d.id}]"] = picked
    return decision_leverage_figure(groups)


def _decision_choices(project=None):
    return [f"{d.id}  {d.question}" for d in _decisions.ready(project or None)]


def _option_choices(decision_label):
    if not decision_label:
        return gr.update(choices=[])
    did = decision_label.split()[0]
    match = [d for d in _decisions.list() if d.id == did]
    if not match:
        return gr.update(choices=[])
    return gr.update(choices=[
        f"{o.key}: {o.summary}{'' if o.measured else '（未測定）'}"
        for o in match[0].options
    ], value=None)


def _decide_ui(decision_label, option_label, rationale, vault_ref):
    if not decision_label or not option_label:
        return "⚠ 決定点と選択肢を選んでください", _decision_rows(), gr.update()
    did = decision_label.split()[0]
    key = option_label.split(":")[0].strip()
    try:
        d = _decisions.decide(did, key, rationale, vault_ref=vault_ref)
    except (DecisionError, KeyError) as e:
        return f"⚠ {e}", _decision_rows(), gr.update()
    unblocked = [x.id for x in _decisions.ready() if did in x.blocks]
    msg = f"決定しました: {d.id} → {d.chosen}"
    if unblocked:
        msg += f"（これで決められるようになった: {', '.join(unblocked)}）"
    return msg, _decision_rows(), gr.update(choices=_decision_choices())


def build_app() -> gr.Blocks:
    with gr.Blocks(title="agentviz panel") as app:
        gr.Markdown("## agentviz — 試行台帳と層別フィードバック")
        with gr.Row():
            # value=None を明示する。Gradioは未指定だと先頭選択肢を自動選択するが、
            # その場合changeが一度も発火せず、依存する表示が空のまま残る。
            project = gr.Dropdown(
                label="project", choices=list_projects(), value=None, scale=3
            )
            reload_btn = gr.Button("再読込", scale=1)
        trials_df = gr.Dataframe(
            headers=["trial", "created", "primary", "comment"],
            label=f"試行台帳（直近{VIEW_LIMIT}件）", interactive=False,
        )
        heatmap = gr.Plot(label="ケース別×試行別 相対スコア")

        gr.Markdown(
            "### ケース別詳細（生スコア）\n"
            "相対ヒートマップはケース内で正規化するため、ケースの絶対水準が消える。"
            "ここは生スコアで、**どの試行でも届いていないケース（best列が低い）が上**。"
            "図は点の横位置=絶対水準、範囲線=ケース内のばらつき。表は精密値。\n\n"
            "best が低い理由はドメインで違う（本当に難しい / まだ試していない / "
            "教師が無い）。**並び順は事実であって、原因の主張ではない。**"
        )
        case_plot = gr.Plot(label="ケース別 生スコア（ドットストリップ、best昇順）")
        case_df = gr.Dataframe(label="ケース別 生スコア（best昇順）",
                               interactive=False)

        gr.Markdown(
            "### 2試行の差\n"
            "ヒートマップはケース内で正規化するため、特定の2試行の差は読み取れない。"
            "ここはケース単位の生の差。**平均とケース多数決が食い違うことがある**ので両方出す。"
        )
        with gr.Row():
            cmp_a = gr.Dropdown(label="基準", choices=[], scale=1)
            cmp_b = gr.Dropdown(label="候補", choices=[], scale=1)
            cmp_drop = gr.Dropdown(label="集計から外すケース（複数可）",
                                   choices=[], multiselect=True,
                                   allow_custom_value=True, scale=2)
        # エージェントが point_at_comparison で指した比較の表示。空なら何も出ない。
        # 誰がいつ何のために指定したかを必ず添える（黙って表示を変えないため）。
        ptr_banner = gr.Markdown("")
        ptr_clear_btn = gr.Button("指差しを解除", size="sm")
        gr.Markdown(
            "外したケースは**図から消さず灰色で残る**。消すと、都合の良い部分集合を"
            "選んだのか、条件の違うケースを外したのかを読む側が区別できない。"
            "統計（平均・中央値・勝敗）は残したケースだけから出る。"
        )
        # 「候補 − 基準」と名乗らせない。符号は指標の向きで正規化しており、
        # 大きいほど良い指標では実際の引き算は「基準 − 候補」になる。
        # 実際の向きは図の横軸が名乗る。
        paired = gr.Plot(label="ケース別の差（負なら候補が良い）")

        gr.Markdown(
            "### 実ケース\n"
            "ケースは集計の器で、中身は台帳から見えない。「このラベルが弱い」で"
            "止まると、人間とエージェントが**別々の実例を思い浮かべたまま**"
            "原因を議論することになる。ここはその中身を開く場所で、"
            "エージェントが `point_at_examples` で指したものが出る。"
        )
        examples_md = gr.Markdown("")
        examples_df = gr.Dataframe(headers=EXAMPLE_HEADERS, interactive=False,
                                   wrap=True, label="実例（差の大きい順）")

        gr.Markdown(
            "### 決定の効き幅\n"
            "選択肢を取り替えたとき主要メトリクスがどれだけ動くか。"
            "**上にある決定ほど先に決める。** 決定点に登録された選択肢だけで測る"
            "（落選済みを含めると重要度を過大評価するため）。\n\n"
            "⚠ 各選択肢の根拠試行が**その決定以外の因子でも動いている**場合、"
            "値は効き幅の上限であって効き幅そのものではない。"
            "1決定=1因子になるよう根拠試行を選ぶこと。"
        )
        leverage = gr.Plot(label="決定ごとの効き幅")

        gr.Markdown(
            "### オラクル診断（改善余地）\n"
            "「制約を緩める系」の案は実装前にオラクル（制約を外した診断走行）で上限を測る。"
            "**オラクル自体は採用不可**（意図的にリークを含む）。棒=ケース別の余地、"
            "破線=平均、赤点線=採用閾値。閾値と同桁未満なら系統ごと見送りが原則。"
        )
        with gr.Row():
            hr_real = gr.Dropdown(label="実運用側", choices=[], value=None, scale=2)
            hr_oracle = gr.Dropdown(label="オラクル側（診断走行）", choices=[],
                                    value=None, scale=2)
            hr_threshold = gr.Textbox(label="採用閾値（例: 0.027）", value="", scale=1)
        hr_plot = gr.Plot(label="改善余地（headroom）")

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

        gr.Markdown(
            "### 決定点\n"
            "選択肢の `*` は**未測定**を表す。確定した判断の記述はVaultが正本で、"
            "ここは作業面（選択肢・根拠・状態）を持つ。"
        )
        dec_df = gr.Dataframe(headers=DECISION_HEADERS, interactive=False,
                              value=_decision_rows(), wrap=True)
        with gr.Row():
            # value=None: 先頭の自動選択が残っていると、readyな決定が1件のとき
            # 「選び直してもchangeが発火せず選択肢が出ない」状態になる
            dec_sel = gr.Dropdown(label="決定点（依存が解けたものだけ）",
                                  choices=_decision_choices(), value=None, scale=3)
            dec_opt = gr.Dropdown(label="選ぶ選択肢", choices=[], value=None, scale=2)
        with gr.Row():
            dec_why = gr.Textbox(label="理由（必須）", scale=3)
            dec_ref = gr.Textbox(label="Vault参照", scale=1)
            dec_btn = gr.Button("決定", variant="primary", scale=1)
        dec_msg = gr.Markdown()

        # UI内部コールバックはMCPツールとして露出させない (api_name=False)
        view_outputs = [trials_df, heatmap, case_plot, case_df, sel_trials,
                        sel_cases, cmp_a, cmp_b, cmp_drop, paired, ptr_banner,
                        leverage, hr_real, hr_oracle, hr_plot,
                        examples_md, examples_df]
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

        ptr_clear_btn.click(_clear_pointer, [project], [ptr_banner],
                            api_name=False)

        for widget in (cmp_a, cmp_b, cmp_drop):
            widget.change(_paired_plot, [project, cmp_a, cmp_b, cmp_drop],
                          [paired], api_name=False)
            widget.select(_paired_plot, [project, cmp_a, cmp_b, cmp_drop],
                          [paired], api_name=False)

        for widget in (hr_real, hr_oracle, hr_threshold):
            widget.change(_headroom_plot,
                          [project, hr_real, hr_oracle, hr_threshold],
                          [hr_plot], api_name=False)
            if widget is not hr_threshold:
                widget.select(_headroom_plot,
                              [project, hr_real, hr_oracle, hr_threshold],
                              [hr_plot], api_name=False)

        # 決定点。change/select 併用は上と同じ理由（合成クリックで change が
        # 発火しない環境があるため）。
        dec_sel.change(_option_choices, [dec_sel], [dec_opt], api_name=False)
        dec_sel.select(_option_choices, [dec_sel], [dec_opt], api_name=False)
        dec_btn.click(_decide_ui, [dec_sel, dec_opt, dec_why, dec_ref],
                      [dec_msg, dec_df, dec_sel], api_name=False)
        reload_btn.click(
            lambda p: (_decision_rows(),
                       gr.update(choices=_decision_choices(), value=None),
                       gr.update(choices=[], value=None),
                       _leverage_plot(p)),
            [project], [dec_df, dec_sel, dec_opt, leverage], api_name=False,
        )

        # エージェント向けMCPツール（UIには出ないAPIエンドポイント）
        gr.api(list_trials, api_name="list_trials")
        gr.api(list_examples, api_name="list_examples")
        gr.api(compare_examples, api_name="compare_examples")
        gr.api(point_at_examples, api_name="point_at_examples")
        gr.api(list_feedback, api_name="list_feedback")
        gr.api(resolve_feedback, api_name="resolve_feedback")
        gr.api(add_feedback, api_name="add_feedback")
        gr.api(list_decisions, api_name="list_decisions")
        gr.api(propose_decision, api_name="propose_decision")
        gr.api(decide, api_name="decide")
        gr.api(revise_option, api_name="revise_option")
        gr.api(compare_trials, api_name="compare_trials")
        # 唯一「人間の画面」を動かす書き込み。台帳も決定も変えず、
        # どの比較を見ているかだけを合わせる。
        gr.api(point_at_comparison, api_name="point_at_comparison")
        gr.api(clear_comparison_pointer,
               api_name="clear_comparison_pointer")
        gr.api(strata_means, api_name="strata_means")
        gr.api(decision_leverage, api_name="decision_leverage")
        gr.api(list_metric, api_name="list_metric")
        gr.api(case_scores, api_name="case_scores")
        gr.api(archive_trial, api_name="archive_trial")
        gr.api(headroom, api_name="headroom")
    return app


def main():
    # Gradioの起動メッセージは絵文字を含み、Windowsのcp932コンソール/パイプ配下では
    # UnicodeEncodeErrorで起動前に落ちる（ランチャー経由の即死の原因）。
    # 表示できない文字は置換して流す。
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    port = int(os.environ.get("AGENTVIZ_PANEL_PORT", "7861"))
    build_app().launch(
        server_name="127.0.0.1", server_port=port,
        mcp_server=True, inbrowser=False, quiet=False,
    )


if __name__ == "__main__":
    main()
