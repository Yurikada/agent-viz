"""MLflowを背骨にした試行台帳。

エージェントが log_trial() で書き、人間は `mlflow ui` で見る。
TrialRecord の全文は trial.json アーティファクトとして保存し、
fetch_trials() はそこから完全復元する（MLflowのparam/metricは表示・検索用）。
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

import mlflow

from .schema import TrialRecord

TRIAL_ARTIFACT = "trial.json"
REPORT_ARTIFACT = "report.html"
ARCHIVED_TAG = "agentviz.archived"

DEFAULT_STORE = Path(
    os.environ.get(
        "AGENTVIZ_STORE",
        Path.home() / "dev" / "Projects" / "agent-viz" / "store",
    )
)


class TrialLedger:
    def __init__(self, project: str, store_dir: str | Path | None = None):
        self.project = project
        store = Path(store_dir) if store_dir else DEFAULT_STORE
        store.mkdir(parents=True, exist_ok=True)
        self.store_dir = store.resolve()
        # MLflow 3.x はファイルストアを廃止方向のため SQLite を既定にする
        self.tracking_uri = "sqlite:///" + (self.store_dir / "mlflow.db").as_posix()
        mlflow.set_tracking_uri(self.tracking_uri)
        exp = mlflow.get_experiment_by_name(project)
        if exp is None:
            artifact_location = (self.store_dir / "artifacts" / project).as_uri()
            self._experiment_id = mlflow.create_experiment(
                project, artifact_location=artifact_location
            )
        else:
            self._experiment_id = exp.experiment_id

    def log_trial(
        self,
        record: TrialRecord,
        artifact_paths: tuple[str, ...] = (),
        report_html: str | None = None,
        datasets: tuple = (),
    ) -> str:
        """1試行を記録して run_id を返す。

        report_html を渡すと report.html として保存され、
        MLflow UI のアーティファクトビューでインライン描画される。

        datasets は (mlflow Dataset, context文字列) の並び。**どの入力で回した
        試行なのかを機械が判定できるようにするための口である。** digest は
        内容ハッシュなので、教師データを差し替えたのに同じだと思い込む、
        あるいはその逆を、コメントの自然言語ではなく突き合わせで防げる。
        RSNAでは run B と run C の違いが擬似ラベルの版そのものだったのに、
        台帳には手書きのコメントしか残っていなかった。
        """
        record.validate()
        with mlflow.start_run(
            experiment_id=self._experiment_id, run_name=record.trial_name
        ) as run:
            mlflow.log_params(
                {k: _clip(v) for k, v in record.params.items()}
            )
            mlflow.log_metrics(record.metrics)
            for ds, context in datasets:
                mlflow.log_input(ds, context=context)
            mlflow.set_tags(
                {
                    "agentviz.domain": record.domain,
                    "agentviz.project": record.project,
                    "agentviz.comment": record.comment,
                    "agentviz.git_commit": record.git_commit or "",
                    "agentviz.tags": ",".join(record.tags),
                }
            )
            with tempfile.TemporaryDirectory() as td:
                p = Path(td) / TRIAL_ARTIFACT
                p.write_text(record.to_json(), encoding="utf-8")
                mlflow.log_artifact(str(p))
                if report_html is not None:
                    rp = Path(td) / REPORT_ARTIFACT
                    rp.write_text(report_html, encoding="utf-8")
                    mlflow.log_artifact(str(rp))
            for ap in artifact_paths:
                mlflow.log_artifact(str(ap))
            return run.info.run_id

    def fetch_trials(self, limit: int | None = None,
                     include_archived: bool = False) -> list[TrialRecord]:
        """この実験の試行を古い順に返す。limit指定時は直近limit件。

        アーカイブ済み（agentviz.archived=true）は既定で除外する。
        フェーズが進んで決着済みの試行が可視化の分解能を下げるため、
        履歴は消さず表示範囲だけを絞る（set_archivedで可逆に切替）。
        """
        runs = mlflow.search_runs(
            experiment_ids=[self._experiment_id],
            order_by=["attributes.start_time ASC"],
            output_format="list",
        )
        if not include_archived:
            runs = [r for r in runs
                    if r.data.tags.get(ARCHIVED_TAG) != "true"]
        if limit is not None:
            runs = runs[-limit:]
        records = []
        client = mlflow.MlflowClient(tracking_uri=self.tracking_uri)
        for run in runs:
            try:
                path = client.download_artifacts(run.info.run_id, TRIAL_ARTIFACT)
            except Exception:
                continue  # trial.json を持たない run は台帳外
            data = json.loads(Path(path).read_text(encoding="utf-8"))
            records.append(TrialRecord.from_dict(data))
        return records

    def set_archived(self, trial_name: str, archived: bool = True) -> int:
        """試行名で該当runのアーカイブ状態を切り替える。戻り値は更新run数。

        削除ではない: 台帳の履歴・アーティファクトはそのまま残り、
        fetch_trials(include_archived=True) やMLflow UIからは常に見える。
        """
        runs = mlflow.search_runs(
            experiment_ids=[self._experiment_id],
            filter_string=f"tags.\"mlflow.runName\" = '{trial_name}'",
            output_format="list",
        )
        client = mlflow.MlflowClient(tracking_uri=self.tracking_uri)
        for run in runs:
            client.set_tag(run.info.run_id, ARCHIVED_TAG,
                           "true" if archived else "false")
        return len(runs)


def list_projects(store_dir: str | Path | None = None) -> list[str]:
    """共有ストアに存在するプロジェクト（=MLflow実験）名の一覧。"""
    store = Path(store_dir) if store_dir else DEFAULT_STORE
    db = store / "mlflow.db"
    if not db.exists():
        return []
    uri = "sqlite:///" + db.resolve().as_posix()
    client = mlflow.MlflowClient(tracking_uri=uri)
    return sorted(
        e.name for e in client.search_experiments() if e.name != "Default"
    )


def _clip(v, limit: int = 500):
    s = v if isinstance(v, (int, float, bool)) else str(v)
    if isinstance(s, str) and len(s) > limit:
        s = s[: limit - 3] + "..."
    return s
