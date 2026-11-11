# タスクリスト: convMD 一次資料保存の完全性担保および仕様整合化

## 事前確認（設計判断の合意）
- [x] **判断1**: インライン画像（`output_dir/images/`）の同名すり替わり防止方式の決定（案A: URLハッシュ付与で確定）
- [x] **判断2**: IIIF（国書DB・NDL・国立公文書館）の `--bilingual` 単独指定時の自動OCR有効化および NDL/NAJ への開放可否（案A: 共通開放で確定）
- [x] **判断3**: 大容量・複数ページのスキャンPDFに対する Gemini OCR 方式の決定（案A: `pypdf` ページ分割並列OCRで確定）
- [x] **判断4**: `routing.py` における AI 自律抽出フォールバックの発動範囲の決定（案A: 単一記事HTMLルートのみ継続・非HTML/マルチファイル除外で確定）

## Phase 1: 出力安全性・同名上書き防止・原典証跡の保全
- [x] **[Step 1-1]** `core/utils.py` の `unique_output_path` をスレッドセーフ化＋`mkdir` 保証し、`office.py` を含む全単一出力パーサーへ適用（+ 回帰テスト）
- [x] **[Step 1-2]** `naj.py` のサブフォルダ分離統一、および `kokusho.py` / `ndl.py` / `naj.py` / `speakerdeck.py` の同名異ソース保護（+ 回帰テスト）
- [x] **[Step 1-3]** `core/download.py` のインライン画像ファイル名衝突防止（判断1反映）およびリトライ/UA統一（+ 回帰テスト）
- [x] **[Step 1-4]** `audio.py` / `podcast.py` / `pipeline.py` での原典 `source_url` 保全と Atom フィード対応（+ 回帰テスト）

## Phase 2: AI誤発動の抑止・ルーティング契約とオプション配線の適正化
- [x] **[Step 2-1]** `core/iiif.py` の `--ocr` 未指定時の無断 Gemini OCR 抑止と `--bilingual` 整合化（判断2反映、`test_iiif.py` 更新）
- [x] **[Step 2-2]** `ndl.py` の戻り値修正、`note.py` / `qiita.py` / `podcast` のマルチファイル契約整理、および `routing.py` の AI フォールバック対象制御（判断4反映 + バッチ脱落防止テスト）
- [x] **[Step 2-3]** `routing.py` から一般サイト・note個別記事・`--ai-extract` への `render_js` 伝播、および画像/IIIFへの `workers` 伝播（+ テスト）
- [x] **[Step 2-4]** PDF OCR 方式改修（判断3反映）、スキャンPDF二重AI抽出に伴う未検証数値素通り防止、および拡張子なし `application/pdf` URL の検知ルーティング（+ テスト）

## Phase 3: キャッシュ・差分検知・検索・設定基盤・エクスポーターの整合化
- [x] **[Step 3-1]** `pipeline.py` (`diff_phase`) / `core/cache.py` で `created_at` を除外した実質本文ハッシュ比較に修正（+ E2E 再取得スキップ・`--diff-only` テスト）
- [x] **[Step 3-2]** `config_file.py` 許可キー追加、`cli.py` の CLI 明示パス優先判定修正、`--dry-run` 時の `mkdir` 抑止、`find_cmd.py` / `mcp_cmd.py` の YAML 設定連携・MCP `embed_phase` 統合（+ テスト）
- [x] **[Step 3-3]** `find_cmd.py` / `browser4.py` / `pandoc_exporter.py` の `subprocess.run` UTF-8 明示と `_rg_search` の `-F` / `--` 安全化（+ テスト）
- [x] **[Step 3-4]** `utils._yaml_format` の辞書対応、`transform.py` (`--auto-link`) の `tags: []` / CRLF 対応と Vault スキャン1回化、`JsonExporter` の YAML パース修正、`vector_db.py` の ID 衝突・ゼロベクトル修正、`gemini.py` の画像 `with` クローズ・`UsageTracker` ロック化（+ テスト）

## Phase 4: 個別パーサーのデータ欠損・文字化け・HTTP規約違反の修正
- [x] **[Step 4-1]** `core/http.py` の `Accept: text/markdown` を `general.py` 限定化し、`iiif.py` / `kokusho.py` / `ndl.py` / `podcast.py` の直接 `httpx` 呼び出しを `core/http.py` に統一、`get_html` ログの `redact()` 適用（+ テスト）
- [x] **[Step 4-2]** `wikipedia.py` の `/` 入り記事名・`m.wikipedia.org` 対応、`#mw-content-text` 抽出・`<script>/<style>` 除去・`.infobox` 保持（+ テスト）
- [x] **[Step 4-3]** `youtube.py` の概要欄チャプター文字化け修正（`json.loads` 化）、SPA誤検知60秒待ち回避、`get_video_id` 厳密化（+ テスト）
- [x] **[Step 4-4]** `edinet.py` のコンテキスト衝突・セル内パイプ対策、`routing.py` の X/note 予約パス除外・個別ポストURL扱い、`reddit.py` / `hackernews.py` / `github.py` / `zenn.py` / `qiita.py` / `ndl.py` の欠損エッジケース修正（+ テスト）

## Phase 5: `doctor` 診断拡充・ドキュメント同期・全体品質ゲート
- [x] **[Step 5-1]** `doctor_cmd.py` に各種 API キー（EDINET, XAI, Firecrawl, Notion, Obsidian REST, SEC UA）および `firecrawl` extra の診断を追加（+ テスト）
- [x] **[Step 5-2]** `README.md` / `SKILL.md` / `CLAUDE.md` の記述を実装と完全同期
- [x] **[Step 5-3]** `ruff check .` / `mypy src` / `pytest` 全件パス確認と `walkthrough.md` 作成
