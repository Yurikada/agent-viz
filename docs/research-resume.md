# 固定資料で研究を再開する

研究課題と保存版を指定すると、要約、観測と判断、次の判断条件、根拠への参照を読み出せます。詳細照会は、資料ID・版・SHA-256と参照箇所を照合します。登録済みの関係がある場合は、元の種類・端点・向きも照合します。照合できない参照は理由付きの `held` を返します。

## 合成資料で試す

リポジトリのルートで実行します。[サンプルのカタログ](../examples/research_resume/catalog.json) と資料は合成データです。

```sh
python -m pip install .
agentviz-research-resume --catalog examples/research_resume/catalog.json --fixed-dir examples/research_resume/resources resume DEMO-1
agentviz-research-resume --catalog examples/research_resume/catalog.json --fixed-dir examples/research_resume/resources evidence DEMO-1 relation --edition 2
agentviz-research-resume-server --catalog examples/research_resume/catalog.json --fixed-dir examples/research_resume/resources http
```

画面は最後のコマンドが表示するループバックURLで開きます。カタログから課題を選び、最新版または版を明示して参照します。画面の「固定リンク」は表示中の版を指します。CLI・画面・MCPは同じ照合処理を使います。

## MCPクライアントにつなぐ

```sh
python -m pip install '.[research-resume]'
```

クライアントの stdio サーバー設定に、カタログと資料の絶対パスを指定します。

```json
{
  "command": "agentviz-research-resume-server",
  "args": ["--catalog", "/path/to/catalog.json", "--fixed-dir", "/path/to/resources", "mcp"]
}
```

- `research_resume(issue, edition?)` は固定版の要約、判断条件と参照キーを返します。版を省略した場合はカタログ内の最大版を使います。
- `research_evidence(issue, key, edition)` は、要約が返した版とキーから固定資料の該当箇所を読みます。`version_verification` は、資料本体が版を確認できる場合の `matched` と、資料IDとハッシュまでの `immutable_id_digest_only` を区別します。

この stdio サーバーは登録済みの資料だけを読む信頼済みローカルクライアント向けです。既存のパネルMCPからは独立しています。候補表示は `execution_authorized: false` を返します。

## 入力を用意する

`--catalog` は `agentviz-research-resume-catalog/v1` のJSONを受け取ります。`issues` は課題IDから保存版の配列への対応です。各版は `edition`、`observed_at`、`summary`、`next_condition`、`facts`、`evidence` を持ちます。直前の版を指す `previous_edition` と、候補表示用の `candidate_route` を追加できます。

`evidence` の各キーは `source` と JSON Pointer の `pointer` を持ちます。`source` の必須項目は `project`、`resource_id`（32桁の小文字16進）、`schema`、`version`（正の整数）、`digest` です。`relationship` を指定する場合は `pointer`、`from`、`to`、`relation` と、必要に応じて `id` を記録します。参照元が `supports` または `challenges` を主張→根拠の参照として保存している場合に限り、カタログの関係に `"reference_direction": "claim_to_evidence"` を指定できます。これは投影時の指定です。固定資料の端点やSHA-256は元の値を保持します。

- `--fixed-dir` はカタログに列挙した資料の `<resource_id>.json` を指定されたディレクトリから読みます。資料JSONは `id`、`project`、`schema`、`payload`、`digest` と、記録済みであれば `version` を持ちます。`digest` は順序を揃えた UTF-8 JSON の `payload` に対する SHA-256 です。形式は[合成資料](../examples/research_resume/resources/)を参照してください。
- `--archive` は、カタログに `archive_path` と `archive_sha256` を持つ書き出し資料を読みます。相対パスは指定したディレクトリの配下に限定されます。文書エンベロープの `document_sha256` は内部JSONのUTF-8バイトを照合します。
- `--db` は、書き出し済みでクローズされた Workspace の SQLite スナップショットを読み取り専用で開きます。最新の状態がスナップショットの本体に取り込まれていることを確認してください。`--archive` と併用でき、`--fixed-dir` は単独で使います。

入力パスとカタログは起動者が指定します。カタログと書き出し先は信頼できるローカル環境で管理してください。HTTPはループバックに限り、外部ホストの公開設定は提供しません。

## 関係履歴を書き出す

```sh
agentviz-research-resume --catalog examples/research_resume/catalog.json --fixed-dir examples/research_resume/resources export-history DEMO-1 ./resume-preview
agentviz-research-resume --catalog examples/research_resume/catalog.json --fixed-dir examples/research_resume/resources verify-history DEMO-1 ./resume-preview
```

書き出し先は既存Vaultの外側にある新規ディレクトリです。Markdown、Canvas、Discourseの比較用JSONに、元の版・参照・関係を残します。Canvasは元の端点順を保持します。Discourseも既定では元の端点順を保持し、カタログで `claim_to_evidence` と明示した関係だけを根拠→主張に反転します。再照合で、出力ファイルの改変や取り違えを検出できます。Discourseへのインポートや同期は利用者が別途検討する操作です。
