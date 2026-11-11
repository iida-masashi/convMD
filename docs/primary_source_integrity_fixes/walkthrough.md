# 修正内容の確認 (Walkthrough): convMD 一次資料保存の完全性担保および仕様整合化

## 1. 実装完了ステータス

- **フェーズ**: Phase 1〜Phase 5 全ステップ完了・品質ゲート通過（Git未コミット・承認待ち）
- **合意された設計判断**: 判断1〜判断4 すべて推奨案（**案A**）を適用
- **関連ドキュメント**:
  - [実装計画書 (implementation_plan.md)](file:///C:/Users/iidam/gemini/convMD/docs/primary_source_integrity_fixes/implementation_plan.md)
  - [タスクリスト (task.md)](file:///C:/Users/iidam/gemini/convMD/docs/primary_source_integrity_fixes/task.md)

---

## 2. フェーズ別の主な修正内容

### Phase 1: 出力安全性・同名上書き防止・原典証跡の保全
1. **全パーサーへの `unique_output_path` 適用とスレッドセーフ化**:
   - [`unique_output_path`](file:///C:/Users/iidam/gemini/convMD/src/convmd/core/utils.py#L140-L166) に排他ロック（`_OUTPUT_PATH_LOCK`）および予約済みパステーブル（`_RESERVED_PATHS`）を導入し、並列バッチ実行時の競合と `FileNotFoundError`（親ディレクトリ自動生成）を解消。
   - [`office.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/parsers/office.py)、[`zenn.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/parsers/media/zenn.py)、[`qiita.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/parsers/media/qiita.py)、[`hatena.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/parsers/media/hatena.py)、[`medium.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/parsers/media/medium.py)、[`substack.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/parsers/media/substack.py)、[`wikipedia.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/parsers/media/wikipedia.py)、[`github.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/parsers/sns/github.py)、[`reddit.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/parsers/sns/reddit.py)、[`hackernews.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/parsers/sns/hackernews.py)、[`youtube.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/parsers/sns/youtube.py)、[`grok.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/parsers/sns/grok.py)、[`note.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/parsers/sns/note.py) のすべてで同名・異ソースの上書き消失を防止。
2. **IIIF / SpeakerDeck のサブフォルダ分離と異ソース保護**:
   - [`unique_output_subdir`](file:///C:/Users/iidam/gemini/convMD/src/convmd/core/utils.py#L179-L200) を新設し、[`naj.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/parsers/media/naj.py)、[`kokusho.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/parsers/media/kokusho.py)、[`ndl.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/parsers/media/ndl.py)、[`speakerdeck.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/parsers/media/speakerdeck.py) で案件別ディレクトリ配下の `images/page_XXXX.jpg` が衝突しないよう統一。
3. **インライン画像の URL ハッシュ付与（判断1・案A）**:
   - [`download.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/core/download.py#L36-L52) の `_prepare_image_target` で画像URLの SHA-256 先頭8桁をファイル名に付与（例: `maxresdefault_a1b2c3d4.jpg`）し、異なる記事や複数の YouTube サムネイル間で画像がすり替わるバグを解消。
4. **音声・Podcast の原典 `source_url` 保全と Atom 対応**:
   - [`audio.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/parsers/media/audio.py#L46-L56) と [`podcast.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/parsers/media/podcast.py#L38-L82) で一時ファイルパス（`file:///.../tmp.../episode.mp3`）ではなく配信元のエンクロージャ URL とエピソードタイトルを frontmatter に記録し、Atom `<entry>` フィードにも対応。

### Phase 2: AI誤発動の抑止・ルーティング契約とオプション配線の適正化
1. **IIIF の無断 Gemini OCR 発火防止と `--bilingual` 共通開放（判断2・案A）**:
   - [`iiif.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/core/iiif.py#L64-L65) の `do_ocr` 条件を `gemini.is_configured() and ocr_prompt is not None` に修正。
   - 国書DB・NDL・国立公文書館の3パーサーすべてで `effective_ocr = ocr or bilingual` とし、`--bilingual` と `--workers` を共通配線。
2. **AI 自律抽出フォールバックの対象制御（判断4・案A）とマルチファイル契約整理**:
   - [`routing.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/routing.py#L140-L185) に `_allows_ai_fallback` を新設し、単一記事の HTML ルートのみ自動 AI フォールバックを許可（EDINET・IIIF・X/YouTube/SpeakerDeck・note/Qiitaユーザー一覧・Podcast 等では誤って一覧 HTML を要約する事故を防止）。フォールバック実行時は 100 文字未満のスタブファイルを事前削除。
   - [`ndl.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/parsers/media/ndl.py#L156) が生成した `md_path` を返すよう修正し、[`pipeline.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/pipeline.py#L110-L143) でディレクトリ戻り値配下の全 `.md` ファイルを回収するよう修正。
3. **スキャンPDFのページ分割並列OCR（判断3・案A）と二重AI抽出防止**:
   - [`gemini.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/core/gemini.py#L156-L240) の `transcribe_pdf` で `pypdf` による1ページ単位分割＋並列 Gemini OCR（`<!-- p.N -->` マーカー付与）を実装。
   - [`office.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/parsers/office.py#L202-L263) で PDF OCR 実施済みの場合は不要な二重 LLM 抽出をスキップし、`extraction: "ocr"` および検証注意喚起コールアウトを付与。
   - [`http.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/core/http.py) と [`general.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/parsers/general.py) で拡張子なしの `application/pdf` レスポンスを自動検知し、`convert_office_file` へルーティング。

### Phase 3: キャッシュ・差分検知・検索・設定基盤・エクスポーターの整合化
1. **`created_at` を除外した実質本文ハッシュ・差分比較**:
   - [`cache.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/core/cache.py#L52-L63) に `normalize_for_hash` を導入し、frontmatter 内の動的タイムスタンプ `created_at:` を除外してハッシュ・diff 比較を実施。再取得時のキャッシュヒットと `--diff-only` が正常に機能するよう修正。
2. **設定ファイル・CLI・検索・MCP の一貫性**:
   - [`config_file.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/config_file.py#L26-L72) に不足していた CLI キーと型変換を追加。
   - [`config.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/config.py#L24-L53) に `resolve_default_search_dir` を追加し、`find` / `mcp` サブコマンドでも `.convmd.yaml` の `obsidian_vault` / `output_dir` を自動参照。`--dry-run` 時はディレクトリを作成しないよう修正。
   - Windows 環境での `cp932` デコードエラーを防ぐため、`subprocess.run(..., text=True)` に `encoding="utf-8", errors="replace"` を徹底し、`find_cmd._rg_search` に `-F` と `--` を追加。
3. **Frontmatter / Auto-Link / JSON Exporter / Vector DB の修正**:
   - [`utils.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/core/utils.py#L13-L108) でネスト辞書の YAML 出力と予約キー重複排除に対応。
   - [`transform.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/core/transform.py#L129-L154) で `tags: []` や CRLF 改行時のタグ重複注入を修正し、[`pipeline.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/pipeline.py#L307-L324) で Vault タグスキャンをバッチ先頭1回に最適化。
   - [`json_exporter.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/exporters/json_exporter.py#L20-L65) で `yaml.safe_load` により複数行 `tags:` リストと `published_at` / `created_at` を保持。
   - [`vector_db.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/core/vector_db.py#L148-L169) でサブディレクトリ間のチャンク ID 衝突を解消し、Embedding API 失敗時にゼロベクトルを DB に残さないようロールバック処理を追加。

### Phase 4 & Phase 5: 個別パーサー修正・`doctor` 診断拡充・ドキュメント同期
- **HTTP ヘッダーとリトライ統一**: `Accept: text/markdown` を `general.py`（`fetch_html`）に限定し、IIIF 取得や YouTube チャプター取得への悪影響を排除。
- **Wikipedia / YouTube / EDINET / SNS パーサーの修正**:
  - [`wikipedia.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/parsers/media/wikipedia.py): `m.wikipedia.org`、スラッシュ入り記事名（`TCP/IP`）、`.infobox` 保持、`#mw-content-text` 抽出に対応。
  - [`youtube.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/parsers/sns/youtube.py): クエリ順序に依存しない `get_video_id`、`check_spa=False` による 60 秒タイムアウト回避、`json.loads` による日本語概要欄チャプターの文字化け解消。
  - [`edinet.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/parsers/media/edinet.py): `連結・個別="その他"` 時の `_NonConsolidatedMember` 衝突回避とセル内 `|` エスケープ。
  - [`reddit.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/parsers/sns/reddit.py)、[`hackernews.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/parsers/sns/hackernews.py)、[`github.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/parsers/sns/github.py)、[`zenn.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/parsers/media/zenn.py)、[`qiita.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/parsers/media/qiita.py) の URL クエリ除去・短縮リンク復元・外部リンク出力を修正。
- **`doctor` 診断とドキュメント同期**: [`doctor_cmd.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/commands/doctor_cmd.py) に各種オプション環境変数・`firecrawl` 診断を追加し、[`README.md`](file:///C:/Users/iidam/gemini/convMD/README.md)・[`SKILL.md`](file:///C:/Users/iidam/gemini/convMD/SKILL.md)・[`CLAUDE.md`](file:///C:/Users/iidam/gemini/convMD/CLAUDE.md) を更新。

---

## 3. 検証結果ログ

- **Linter (`ruff check .`)**: 終了コード `0` (`All checks passed!`)
- **Type Check (`mypy src`)**: 終了コード `0` (`Success: no issues found in 62 source files`)
- **Test Suite (`pytest -q --tb=short`)**: 終了コード `0` (`382 passed, 2 warnings` — 既存 363 件 + 新規回帰テスト 19 件すべてパス)
