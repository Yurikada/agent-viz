# agent-viz

人間とAIエージェントの意思疎通を、チャットからビジュアル（グラフ・樹形図・ヒートマップ・フローチャート）へ拡張する継続資産。Kaggle / AtCoder Heuristic / トレードモデル開発で共用する。

## 構成方針（2026-08-24 調査に基づく）

- **記録の背骨 = MLflow**（ローカル file store）。エージェントが書き、人間は `mlflow ui` で見る
- **カスタム図 = 自己完結HTML**（Plotly）。MLflow のアーティファクトビューでインライン描画される
- 自前で持つのは「共通試行台帳スキーマ」「レポート部品」「ドメインアダプタ」の薄い層だけ

調査の正本: KnowledgeBase `00_Inbox/人間とAIエージェントのビジュアル意思疎通ツール 調査メモ`

## Phase 0（実装済み）

- `agentviz.schema` — 共通試行台帳スキーマ。1試行 = TrialRecord、ケース = seed / fold / 期間
- `agentviz.ledger` — TrialLedger。MLflow への log_trial / fetch_trials
- `agentviz.report` — build_report。試行台帳テーブル＋メトリクス推移＋ケース別×試行別相対スコアヒートマップの自己完結HTML

## 使い方

```powershell
# セットアップ
.venv\Scripts\python.exe -m pip install -e .[dev]

# テスト
.venv\Scripts\python.exe -m pytest

# デモ（合成AHCデータで台帳→レポート→MLflow記録）
.venv\Scripts\python.exe demo\generate_demo.py

# UI（共有ストアを表示）
.venv\Scripts\python.exe -m mlflow ui --backend-store-uri "<store path>"
```

既定ストアは `%AGENTVIZ_STORE%`、未設定なら `~\dev\Projects\agent-viz\store`。

## ロードマップ

- Phase 1: ドメインアダプタ（pahcer JSON 取込 / Kaggle CV-LB 台帳 / バックテスト出力）
- Phase 2: 双方向化（Gradio `mcp_server=True` or MCP Apps で人間の層別指摘をエージェントへ返す）
