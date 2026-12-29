# ConvMD

[English](README.en.md) | 日本語

**ConvMD** は、Webページや日本語ビジネス文書をMarkdown化するだけでなく、原典URL・取得日時・取得経路・品質・外部サービス利用の有無まで一緒に残し、後から出典をたどれる調査資料にするCLIツールです。日本語圏のビジネス文書・Web調査利用者、とくにコンサルタント・アナリスト等の調査専門職を主対象としています。

![Python Version](https://img.shields.io/badge/python-3.11%2B-blue.svg)
![License](https://img.shields.io/badge/license-MIT-green.svg)

```bash
uv tool install convmd-cli
# または: pipx install convmd-cli

convmd https://laws.e-gov.go.jp/law/322AC0000000049
```

CLIが主公開面です。Pythonライブラリ（`import convmd`）とMCPサーバー（`convmd mcp`）は補助として提供します。

## 変換例（実在の公開資料）

e-Gov法令検索の労働基準法（昭和二十二年法律第四十九号）を変換すると、本文の前に出典・証跡frontmatterが付きます（2026-12-29取得例、抜粋）。

```yaml
---
title: "労働基準法"
source: "https://laws.e-gov.go.jp/law/322AC0000000049"
created_at: "2026-12-28T21:11:33Z"
tags:
  - "egov"
  - "law"
schema_version: 1
convmd_version: "0.1.0"
extraction: "direct"
evidence_type: "primary_source"
quality_score: null
quality_flags: []
ocr_engine: null
external_service: null
paid_service_used: false
---
```

本文は条文の階層構造を保ったMarkdownになります。

## 出典・証跡スキーマ v1

全出力のfrontmatterに以下の中核項目を常に出力します。追加項目は自由です。

| 項目 | 意味 |
|---|---|
| `title` / `source` / `created_at` / `tags` | 題名、原典URLまたはローカルパス、取得日時（UTC）、タグ |
| `schema_version` | スキーマ版（現在 `1`） |
| `convmd_version` | 変換したConvMDの版 |
| `extraction` | 取得経路（`direct` / `ocr` / `ai` / `parallel_web_fetch` 等） |
| `evidence_type` | 資料種別（`primary_source` / `ai_mediated` / `unspecified` 等） |
| `quality_score` / `quality_flags` | 変換品質の目安と警告フラグ（未評価時は `null` / `[]`） |
| `ocr_engine` | OCRエンジン名（OCR時のみ、それ以外は `null`） |
| `external_service` | 利用した外部サービス名（未利用時は `null`） |
| `paid_service_used` | 有料サービスを利用したか |

## 外部サービスとOCRの方針

- OCRはローカル優先です。`--ocr` の既定エンジンは現代日本語向けの **NDLOCR-Lite**（`convmd-cli[ndlocr]`）です。
- くずし字は **honkoku**（`convmd-cli[honkoku]`、`--ocr-engine honkoku`）またはNDL古典籍OCR-Lite（`convmd-cli[ndl-koten]`）、中世ラテン文字・FrakturはKraken（`convmd-cli[kraken]`）を明示指定できます。honkokuはオプションとして残しています。
- **Geminiは明示指定時のみ**使います（`--ocr-engine gemini`、`--ai-extract`、`--transform`、`--bilingual` 等）。自動フォールバックはしません。APIキーが設定されているだけでは挙動は変わりません。
- 有料サービスは明示指定時のみ利用します。無料枠と課金の境界をローカルで判定できないサービス（Parallel、Firecrawl、Gemini埋め込み等）は既定で無効とし、明示的なオプトイン（`--parallel-fallback`、`CONVMD_FIRECRAWL=1`、`CONVMD_EMBED=1`）を要求します。

## extras

| extra | 内容 |
|---|---|
| `convmd-cli[ndlocr]` | NDLOCR-Lite（現代日本語OCR、既定エンジン） |
| `convmd-cli[honkoku]` | honkoku-ocr（くずし字OCR） |
| `convmd-cli[ndl-koten]` | NDL古典籍OCR-Lite |
| `convmd-cli[ocr]` | ndlocr + ndl-koten + honkoku |
| `convmd-cli[kraken]` | Kraken（重い依存のため明示指定時のみ。`all` には含みません） |
| `convmd-cli[all]` | 通常機能一式 + ndlocr |
| その他 | `whisper` / `render` / `firecrawl` / `notebooklm` / `image` / `scripts` / `mcp` |

第三者ライセンス表示は [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)、セキュリティ報告は [SECURITY.md](SECURITY.md) を参照してください。Issue対応はベストエフォートです。

## 🚀 主な機能と対応プラットフォーム

URLやファイルパスを引数に渡すだけで、システムが自動的にプラットフォームを判別し、最適な変換エンジンを適用します。

### 📱 SNS・メディア (Web sources)
- **Zenn (`zenn.dev`)**: 記事のMarkdown抽出。
- **Qiita (`qiita.com`)**: 記事本文の抽出、およびユーザーごとの最新記事一括取得。
- **note (`note.com`)**: クリエイターの最新記事一覧の一括取得、および記事URL（`/<urlname>/n/<key>`）の単体取得（note API経由。著者・公開日・ハッシュタグ・アイキャッチをfrontmatterへ。有料・限定公開記事は無料公開部分のみの可能性がある旨を明記）。
- **X / Twitter (`x.com` / `twitter.com`)**: xAI Grok API (`x_search`) 経由でユーザーの最近の投稿を取得（`XAI_API_KEY` が必要）。投稿本文はAIによって再構成されるため、出力はAI生成コンテンツとして要検証タグが付与されます。
- **Wikipedia (`wikipedia.org`)**: ナビゲーション等を除去したクリーンな本文抽出（他言語対応）。
- **国立公文書館デジタルアーカイブ (`digital.archives.go.jp`)**: ビューワーURLからのIIIFマニフェスト自動解析、高画質画像のダウンロード、およびAI OCRによる翻刻。
- **GitHub (`github.com`)**: README / Issue / Pull Request 本文＋コメントを取得（`GITHUB_TOKEN` で認証可）。
- **Bluesky (`bsky.app`)**: 投稿とスレッド（返信ツリー）を公開 AppView 経由で取得。
- **Mastodon 系 (`/@user/<id>` 形式の status URL)**: 投稿と返信を取得（認証不要）。
- **arXiv (`arxiv.org/abs|pdf`)**: メタデータ＋本文PDF。参考文献を分離し、図表キャプションを保持。
- **e-Gov 法令 (`laws.e-gov.go.jp/law/`)**: 条文を階層構造のまま Markdown 化。
- **国会会議録 (`kokkai.ndl.go.jp`)**: 会議の全発言を発言者つきで取得。
- GitHub は Issue / Pull Request（レビュー・差分概要）/ Discussion（`GITHUB_TOKEN` 必須）まで対応。
- 未対応: Threads（ログイン必須）、官報（PDF は通常のPDF経路）、J-PlatPat（公開APIなし）。
- **Reddit (`reddit.com`)**: スレッド本文＋トップレベルコメント取得。
- **Hacker News (`news.ycombinator.com`)**: 投稿本文＋上位コメント階層の取得。
- **はてなブログ (`hatenablog.com` / `hatenablog.jp` / `b.hatena.ne.jp`)**, **Substack (`*.substack.com`)**, **Medium (`medium.com`)**: 本文抽出。
- **SpeakerDeck (`speakerdeck.com`)**: 全スライド画像のダウンロード。`--ocr` 指定時はローカルOCR（既定NDLOCR-Lite）、Gemini OCRは `--ocr-engine gemini` 明示指定時のみ文字起こしします。
- **Podcast / RSS (`*.rss`, `*.xml`, `/feed`)**: 最新エピソードのMP3を自動取得し、`faster-whisper` で文字起こし。

### 🏛️ デジタルアーカイブ・画像文字起こし (IIIF & OCR)
- **国書データベース (`kokusho.nijl.ac.jp`)**: 古典籍の書誌データ抽出と、IIIFマニフェストからの高画質画像の自動ダウンロード。
- **国立国会図書館デジタルコレクション (`dl.ndl.go.jp`)**: IIIFマニフェスト経由での高画質画像ダウンロードとAI OCR翻刻（国書データベースと同様の仕組み）。
- **古文書OCR**: `--ocr` フラグを指定すると、ダウンロードした画像をローカルOCR（既定はNDLOCR-Lite、くずし字は `--ocr-engine honkoku` / `ndl-koten`）で文字起こしします。Gemini OCRは `--ocr-engine gemini` の明示指定時のみです（未指定時は画像ダウンロードのみ）。

### 📊 有価証券報告書・決算データ (EDINET API v2)
- **`edinet:<書類管理番号>` / `edinet:<証券コード>` / `edinet:<EDINETコード>`**: 金融庁 EDINET API v2 の XBRL→CSV データ（`type=5`）を取得し、「主要な経営指標等」「財務諸表（J-GAAP/IFRS）」「その他の数値項目」を、期間（PL・CF）と時点（BS）に分けた Markdown 表にします（列は当期→前期→前々期の順。連結・個別が混在する書類は区分ごとに分割）。タイトルは表紙の書類名（例: 半期報告書）を使います。値は CSV のまま転記（単位換算なし）するため、AI抽出と違い数値の取り違えが起きません。会社指定時は直近の有価証券報告書・四半期報告書・半期報告書（CSVあり・取下げなし）を自動で探します（要 `EDINET_API_KEY`）。

### 🎥 動画・音声 (Media & Audio)
- **YouTube**: 動画URLからの字幕（トランスクリプト）全抽出。
- **ローカル音声/動画ファイル (`.mp3`, `.m4a`, `.mp4` など)**: `faster-whisper` を用いたオフラインでの高精度な自動文字起こし（※要FFmpeg）。

### 📄 ローカルファイル・汎用抽出
- **Office / PDF文書**: `anydoc`（Firecrawl社製、Rust製で高速・高品質）を優先的に利用し、非対応の場合（スキャンPDF等）は Microsoft `markitdown` エンジンにフォールバックして PowerPoint, Excel, Word 等からのテキスト・Markdown抽出を行う。さらに PDF で抽出テキストが空（スキャン画像PDF）または文字化け（フォント埋め込み不備）と判定された場合、`--ocr --ocr-engine gemini` または `--ai-extract` 指定時は **Gemini ページ分割並列 OCR**（`--ocr` のみではローカルNDLOCR-Lite）（`pypdf` で1ページ単位に分割して並列送信し、各ページに `<!-- p.N -->` マーカーと AI/OCR 検証用の注意喚起を付与。単一ページで20MB超の場合は Files API 自動アップロード）へ自動フォールバックし、段組・表・図表を含むページ全体を直接 Markdown 化する。なお、後述のWeb抽出フォールバック「Firecrawl」（クロール/スクレイピングAPI）とは別のライブラリ。`anydoc` は 0.1 系に固定している（0.2 系は和暦書式 `[$-411]ge.m.d` の Excel 日付セルをシリアル値（例: `19682`）で出力するため）。`markitdown` も 0.1.5 に固定している（0.1.6 以降は縦書きPDFの読み順が崩れるため）。
- **IIIFマニフェストの直接指定**: URLに `iiif` を含み `/manifest` か `/manifest.json` で終わるURLは、Presentation API v2・v3のマニフェストとして画像を取得します。国書・NDL・国立公文書館のURLでも v3 を読めます。
- **IIIFのページ指定**: `--pages 3-8,12` で、そのコマだけを取得・OCRします。出力名に `_p3-8,12` が付き、全コマの出力は上書きしません。
- **2つのOCRの突き合わせ**: `--ocr --ocr-compare <エンジン>` で、同じ画像・ページを2つ目のエンジンでも読み、食い違う箇所と一致率を末尾の「OCR突き合わせ」に記録します（本文は `--ocr-engine` の結果のまま）。資料に合うエンジン同士で使ってください（`ndl-koten` と `honkoku` は古典籍向けで、活字の現代文を読ませると一致率が10%前後以下になりました）。一致していても、両方が同じ誤読をすることがあります。画像ファイル、IIIF、スキャンPDFが対象です。`gemini` を指定すると有料です。
- **OCR結果の品質点**: 画像とIIIFのOCRにも `quality_score` / `quality_flags` を付けます（読めないページ、文字化け、判読不能の記号、2つのOCRの不一致）。文章として自然な誤読は検出できません。
- **本文のあるPDFに混ざったスキャンページ**: テキストのないページ（画像などを描いていて、文字が20字未満）を検出します。`--ocr` 指定時は、そのページだけを指定のエンジンでOCRし、末尾の「テキストのないページのOCR」に追記します（`ocr_pages` に記録）。指定しない場合は読まず、`quality_flags` にページ番号を残します。文字をアウトライン化したページは検出できないことがあります。
- **Office の図形・図表**: xlsx / pptx / docx 内の図形とコネクタを Mermaid フローチャートに変換（禁止マークは `【×印あり】`）。SmartArt は階層/手順/箇条書き、埋め込みグラフは数値表、Excel のコメント・非表示シート・結合セルは注記として出力します。
- **追加の入力形式**: 画像（Gemini による OCR・図の読み取り。frontmatter は `evidence_type: ai_mediated`）、`.eml`、Visio `.vsdx`、draw.io `.drawio`（Mermaid化）、Jupyter `.ipynb`（出力セルつき）。EPUB / RTF / ODF も変換できます。
- **変換品質スコア**: Office / PDF の frontmatter に `quality_score`（0-100）と `quality_flags`（空本文・文字化け・表の崩れ・スキャンPDFの疑い・未反映の図形/画像）を付与します。目安であり正しさの保証ではありません。
- **一般的なWebサイト**: HTTPリクエスト時に `Accept: text/markdown` Content Negotiation を行い、サーバー（Cloudflare Markdown for Agents 対応サイト等）が直接 Markdown を返す場合は HTML パースを介さずネイティブ取得する。HTML の場合は **[trafilatura](https://trafilatura.readthedocs.io/)** を第1抽出エンジンとして使用し（失敗時は `beautifulsoup4` + `markdownify` に自動フォールバック）、表・コードブロック・リンク構造を保ったクリーンな本文抽出を行う。

### ✨ ハイブリッド自律抽出エンジン (Hybrid Extraction)
- **Tier 1 (Static)**: `Accept: text/markdown` ネゴシエーション、`trafilatura`、`beautifulsoup4`、および専用パーサーによる高速・低コストな抽出。
- **Tier 2 (AI-Driven)**: `--ai-extract` 明示指定時にのみ、Gemini がDOM構造を解析して Markdown 化します（失敗時の自動AIフォールバックはしません）（本質的なコンテンツの抽出、メタデータの自動付与）。OCR・タグ抽出・DOM抽出などの定型Flashタスクには `ThinkingConfig(thinking_level="LOW")` を適用し、推論トークンコストと応答レイテンシを最小化しています。
- **AI抽出の数値照合**: AI抽出したファイルには frontmatter に `extraction: "ai"` が付きます。本文中の3桁以上の数値が元ページに見つからない場合（AIの計算・単位換算・誤り）は `unverified_numbers` に列挙し、本文冒頭に CAUTION を表示します。桁区切りカンマと全角数字の違いは同一視します。
- **空抽出の検知**: 本文が100文字未満の結果は失敗として記録します。有料AI抽出への自動切り替えはせず、`--ai-extract` 明示指定時のみAI抽出します。
- **カスタムスキーマ**: `--schema` オプションに JSON 形式で抽出したい項目を指定することで、特定の情報を構造化データとして引き出すことが可能です（抽出されたカスタム項目は YAML frontmatter の `extra:` に出力されます）。
- **トランスフォーム**: 生成されたMarkdownファイルに対して、`--transform` オプションで任意の指示（例：「現代語訳して」「要約して」）を与え、Gemini API を使って内容を自動変換できます。
- `--auto-link` で重要キーワードを Obsidian の内部リンク `[[ ]]` に自動変換、`--summary` で複数ファイル横断のエグゼクティブサマリーを生成。

### 🔁 差分追跡・コスト可視化・全文検索・並列実行・MCPサーバー
- HTTP取得は一時的なエラー（タイムアウト・接続エラー・429/5xx）を自動的にリトライ（指数バックオフ、最大3回再試行）。永続的なエラー（404等）は即座に失敗として扱われます。
- `--workers <N>`（既定 `4`）により、バッチ処理（`--input-file`）・ディレクトリ一括変換・同一ドメインクロール・記事内インライン画像ダウンロード・IIIF 連番画像ダウンロード＆OCR、`--transform`・`--auto-link` をマルチスレッドで並列実行します。
- 出力ディレクトリ配下に SQLite (`.convmd.db`) を持ち、URL ごとの本文ハッシュをキャッシュ。同一 URL を再取得した際に内容が変わっていなければスキップ。
- `--diff-only` 指定時は、変化があった場合のみ `*_diff.md` を別途生成（unified diff 形式）。
- **未更新ページの再取得を省略**: 単一記事のHTMLページは、サーバーが返した ETag / Last-Modified を記録し、次回は条件付きリクエストで確認します。未更新（304）なら既存の Markdown をそのまま使います。出力を編集・削除した場合や変換オプションを変えた場合は再取得します。
- **AI処理の再試行**: `--transform` / `--auto-link` が失敗したファイルは、内容が同じでも次回の実行で再試行します。指示文を変えた場合も再処理します。
- 実行末尾に Gemini API のトークン使用量と概算コストを表示（`--no-cost` で抑止可）。
- `convmd find "<キーワード>"` で既存の出力フォルダ配下を全文検索（ripgrep があれば自動使用）。`--semantic` 指定時は ChromaDB + Gemini Embedding（最大100チャンク単位のバッチリクエスト対応）で意味検索を実行。
- `convmd mcp` で **Model Context Protocol (MCP) サーバー**を起動し、Claude Desktop・Cursor・Antigravity 等のAIエージェントに `convert_target` / `search_markdown` ツールを公開。
- `convmd doctor` で環境診断（pandoc/ffmpeg の有無、Gemini APIキー、オプション依存関係、設定ファイルなど）を実行。
- `--input-file <path>` で複数URL/ファイルパスを一括処理し、失敗したものだけ `--retry-failed` で再試行。
- **Parallelフォールバック（明示オプトイン）**: `--parallel-fallback` 指定時のみ、直接取得が失敗した単一ページ/PDFをParallel MCP（`web_fetch`）で再取得します。既定は無効です（無料枠／課金の境界をローカルで判定できないため）。保存ファイルには `extraction: "parallel_web_fetch"` と「原典ではない」旨＋原典URLが付きます。
- **取得失敗の分類**: 失敗理由（`http_403`/`http_404`/`http_429`/`http_5xx`/`timeout`/`dns_error`/`tls_error`/`mojibake`/`empty_extraction`等）を記録し、`.convmd_failed.txt` に `URL<TAB>分類<TAB>詳細` 形式で残します（旧形式のURLのみの行も読み込み可）。
- **エビデンス主題フォルダ振り分け**: `--evidence-theme sources/it/ai_governance` で出力先配下の主題フォルダへ保存。`--evidence-auto` はURL・タイトルから主題（`sources/edi`・`sources/sap`・`sources/it/ai_governance`等）を推定し、未分類は `sources/misc/` へ。出力先またはカレントの `.convmd-evidence.yaml`（`キーワード: サブフォルダ`）でルールを上書きできます。日付・バッチ名フォルダは作りません。

### 📤 出力フォーマット (`--format`)
- `md`（既定）、`json`（フロントマター + 本文を構造化した配列）、`epub` / `pdf` / `docx` / `html`（要 `pandoc`、PDF は xelatex が必要）。

---

## 🛠 インストール方法

モダンなPythonパッケージマネージャーである **[uv](https://docs.astral.sh/uv/)** の利用を推奨しています。

```bash
# リポジトリのクローン
git clone https://github.com/iida-masashi/convMD.git
cd convMD

# uv を用いた依存関係の同期（仮想環境の自動作成、コア機能のみ）
uv sync
```

### AI エージェント（Claude Code / Gemini CLI）のスキルとして登録する場合

本リポジトリにはルート直下に [SKILL.md](SKILL.md) が同梱されているため、スキルのディレクトリへクローンまたはシンボリックリンク（Windows はジャンクション）を張るだけで、AI エージェントから `convmd` スキルとしてそのまま呼び出せます。

```bash
# macOS / Linux の場合（シンボリックリンク）
ln -s "$(pwd)" ~/.claude/skills/convmd
ln -s "$(pwd)" ~/.gemini/skills/convmd
```
```powershell
# Windows PowerShell の場合（ジャンクション）
cmd /c mklink /J "$HOME\.claude\skills\convmd" (Get-Location).Path
cmd /c mklink /J "$HOME\.gemini\skills\convmd" (Get-Location).Path
```

### オプション機能のインストール

デフォルトの `uv sync` はコア機能（Web/SNS変換・画像埋め込み・全文検索など）のみを導入します。以下の機能は追加インストールが必要です。

| 機能 | インストールコマンド | 備考 |
|---|---|---|
| ローカル音声ファイルの文字起こし | `uv sync --extra whisper` | 別途 FFmpeg が必要（下記） |
| JavaScript動的レンダリング（`--render-js`） | `uv sync --extra render` | `uv run playwright install` でブラウザバイナリの追加インストールが必要 |
| Firecrawlフォールバック（Playwright/browser4-cli失敗時の最終手段） | `uv sync --extra firecrawl` | `FIRECRAWL_API_KEY` の設定が必要（課金あり） |
| NotebookLM連携 | `uv sync --extra notebooklm` | 別途ブラウザCookie認証が必要（`notebooklm login --browser-cookies chrome`） |
| Gemini画像OCR | `uv sync --extra image` | |
| ローカルくずし字OCR（honkoku-ocr） | `uv sync --extra honkoku` | APIキー不要。モデル約289MB（CC BY 4.0）を初回ダウンロード。専用venvの実行ファイルを使う場合は環境変数 `CONVMD_HONKOKU_CMD` で指定 |
| ローカル古典籍OCR（NDL古典籍OCR-Lite） | `uv sync --extra ndl-koten` | APIキー不要。くずし字・変体仮名・漢籍対応。上流アプリ＋モデル（約77MB、CC BY 4.0）は初回使用時に `~/.cache/convmd/` へダウンロード（インストール時には取得しない）。既存チェックアウトを使う場合は `CONVMD_NDL_KOTEN_HOME`、専用venvのPythonを使う場合は `CONVMD_NDL_KOTEN_PYTHON` で指定 |
| ローカル歴史文字OCR（Kraken） | `uv sync --extra kraken` | APIキー不要。中世ラテン文字写本・Fraktur対応。重い依存（torch等、LinuxではCPU版wheel）を含むため必要時のみ。認識モデルは初回使用時にダウンロード。専用venvの実行ファイルを使う場合は環境変数 `CONVMD_KRAKEN_CMD` で指定 |
| MCP サーバー（`convmd mcp`） | `uv sync --extra mcp` | Claude Desktop / Cursor / Antigravity 等から MCP ツールとして呼び出し可能 |
| `scripts/` 内の補助スクリプト（YouTube字幕取得等） | `uv sync --extra scripts` | パッケージ本体（CLI）は利用不可、`scripts/*.py` 単体で実行 |
| NDLOCR-Lite（現代日本語OCR、既定） | `uv sync --extra ndlocr` | APIキー不要。モデル約157MBを初回OCR時にダウンロード（SHA-256検証）。外部実行ファイルは `CONVMD_NDLOCR_CMD` |
| OCR一式 | `uv sync --extra ocr` | ndlocr + ndl-koten + honkoku（Krakenは含まない） |
| 全部まとめて | `uv sync --extra all` | 通常機能 + ndlocr。Krakenは含まない |

- **docx/epub/pdf/html 変換（`--format`）**:
  外部ツール **[pandoc](https://pandoc.org/installing.html)** が必要です。
  - **Windows (winget)**: `winget install --id JohnMacFarlane.Pandoc`
  - **macOS (Homebrew)**: `brew install pandoc`

### 必要な環境変数・外部ツール
一部の高度な機能を利用するためには、以下のセットアップが必要です。

- **AI連携機能（OCR, トランスフォーム）**:
  Gemini API を利用するため、環境変数にAPIキーを設定してください。
  ```powershell
  # Windows PowerShellの場合
  $env:GOOGLE_API_KEY="your_api_key_here"
  # または GEMINI_API_KEY でも可
  ```

- **音声文字起こし機能**:
  ローカル音声ファイルの文字起こし（`faster-whisper`、`uv sync --extra whisper` で導入）を利用する場合は、システムに **FFmpeg** がインストールされている必要があります。
  - **Windows (winget)**: `winget install ffmpeg`
  - **macOS (Homebrew)**: `brew install ffmpeg`

- **EDINET（有価証券報告書）取得機能**:
  `edinet:` ターゲットには EDINET API キーが必要です（EDINET 閲覧サイトの「ログイン」からアカウントを作成して発行。手順は金融庁「[EDINET API仕様書（Version 2）](https://disclosure2dl.edinet-fsa.go.jp/guide/static/disclosure/download/ESE140206.pdf)」2-3節）。キーはログに出力されません（`Subscription-Key=***` にマスク）。
  ```powershell
  # Windows PowerShellの場合
  $env:EDINET_API_KEY="your_edinet_api_key_here"
  ```

- **X / Twitter 投稿取得機能**:
  X.com / Twitter のユーザー投稿取得は xAI Grok API 経由のため、環境変数にAPIキーが必要です。
  ```powershell
  # Windows PowerShellの場合
  $env:XAI_API_KEY="your_xai_api_key_here"
  ```

- **Firecrawlフォールバック**:
  Playwright と browser4-cli の両方が失敗/未導入の場合の最終手段として [Firecrawl](https://github.com/firecrawl/firecrawl) を利用します（`uv sync --extra firecrawl` で導入）。未設定の場合はこのフォールバックが無効になるだけで、他の機能には影響しません。
  ```powershell
  # Windows PowerShellの場合
  $env:FIRECRAWL_API_KEY="your_firecrawl_api_key_here"
  ```

- **Notion連携機能**:
  変換したMarkdownを Notion データベースに直接ページとして書き出す場合は、環境変数に API トークンと対象データベースIDを設定してください。
  ```powershell
  # Windows PowerShellの場合
  $env:NOTION_API_TOKEN="your_notion_integration_token"
  $env:NOTION_DATABASE_ID="your_notion_database_id"
  ```
  データベースに `Source`（URL型）や `Tags`（マルチセレクト型）のプロパティがあれば自動的に設定されます（無ければスキップされ、失敗にはなりません）。

- **Obsidian Local REST API 連携**:
  Obsidian の Local REST API プラグイン経由で、生成した Markdown を直接 Vault の `Clippings` フォルダへ書き込む場合は、環境変数にURLとAPIキーを設定してください。
  ```powershell
  # Windows PowerShellの場合
  $env:OBSIDIAN_REST_API_URL="https://127.0.0.1:27124"
  $env:OBSIDIAN_REST_API_KEY="your_local_rest_api_key"
  ```
  両方が未設定、または通信に失敗した場合は通常の `output/` 保存にフォールバックし、処理は継続します。

---

## 💻 使い方

`uv run python -m convmd.cli` コマンドの後に、変換したいターゲットの URL または ファイルパス を指定します。

### 基本コマンド
```bash
uv run python -m convmd.cli <対象のURL または ファイルパス>
```

### 実行例

**1. デジタルアーカイブ（国書データベース）の取得**
```bash
uv run python -m convmd.cli https://kokusho.nijl.ac.jp/biblio/100243699/ --ocr
# (--ocr を指定すると、全画像のダウンロードと同時に漢文の文字起こしが行われます)
```

**2. Zenn や Qiita の記事を取得**
```bash
uv run python -m convmd.cli https://zenn.dev/username/articles/slug
```

**3. YouTubeの文字起こしを取得**
```bash
uv run python -m convmd.cli https://youtu.be/xxxxxxxxxxx
```

**4. 音声ファイルから議事録を作成**
```bash
uv run python -m convmd.cli ./meeting_record.m4a
```

### 出力先の変更
デフォルトでは、実行したディレクトリ配下の `output/` フォルダに保存されます。
出力先を変更したい場合は `--output-dir` オプションを使用するか、環境変数 `CONVMD_OUTPUT_DIR` を設定してください。

```bash
uv run python -m convmd.cli https://example.com --output-dir "C:/Users/username/Documents/Obsidian"
```

### AIトランスフォーム（変換）機能
ローカルのMarkdownファイルを指定し、`--transform` オプションに指示を渡すことで、AIによるテキストの加工（現代語訳、要約など）が可能です。

```bash
uv run python -m convmd.cli ./output/article.md --transform "要点を箇条書きで3つにまとめてください"
```
（※結果は `article_transformed.md` として保存されます）

### 古典籍の現代語訳併記モード (`--bilingual`)
国書データベース・国立国会図書館デジタルコレクション・国立公文書館デジタルアーカイブ（IIIF）に対して `--bilingual` を渡すと、自動的に `--ocr` も有効化され、翻刻した古典日本語/漢文の直後に Gemini が生成した現代語訳を blockquote で併記します。

```bash
uv run python -m convmd.cli https://kokusho.nijl.ac.jp/biblio/100243699/ --bilingual
```

### 差分追跡 (`--diff-only`) / 全文検索 (`convmd find`)

```bash
# 1 回目（通常通り output/ に保存）
uv run python -m convmd.cli https://example.com/news

# 2 回目以降、内容が変わったときだけ *_diff.md を出力
uv run python -m convmd.cli https://example.com/news --diff-only

# 既存の出力フォルダ全体を全文検索
uv run python -m convmd.cli find "国書" --ignore-case --limit 20

# 検索対象ディレクトリを指定し、フロントマターのみを対象に検索
uv run python -m convmd.cli find "tags: 阿波説" --in ./output --frontmatter-only

# セマンティック検索（ChromaDB + Gemini Embedding、キーワード一致ではなく意味の近さで検索）
uv run python -m convmd.cli find "阿波説に関する記述" --semantic --domain example.com --title 国書
```

### 環境診断 (`convmd doctor`)
Python バージョン、`pandoc` / `ffmpeg` の PATH 有無、Gemini APIキーの設定状況、`faster-whisper` / `playwright` / `notebooklm-py` / `pillow` / `yt-dlp` / `mcp` などオプション依存関係のインストール状況、`playwright` を入れている場合はブラウザバイナリ（`playwright install`）の有無、`.convmd.yaml` の存在とキー内容（`obsidian_vault` が設定されている場合は `--output-dir` との優先順位の注意も表示）、`CONVMD_OUTPUT_DIR` 環境変数の設定状況をまとめて確認できます。

```bash
uv run python -m convmd.cli doctor
```

各行は `[OK]` / `[WARN]` / `[FAIL]` / `[MISSING]` のいずれかで始まります（`[MISSING]` は必須ではない任意機能が未設定なだけで、必ずしも問題ではありません）。診断ツールのため、問題があっても終了コードは 0 のままです。

### MCP サーバーモード (`convmd mcp`)
`uv sync --extra mcp` を導入すると、`convMD` を **Model Context Protocol (MCP) サーバー**として起動できます。Claude Desktop・Cursor・Antigravity などのAIエージェントから以下の2つのツールを直接呼び出せます。
- `convert_target`: URL またはローカルファイルを Markdown に変換し、生成された本文を返却します（`ocr`, `ai_extract`, `render_js`, `transform`, `output_dir` 指定可）。
- `search_markdown`: 変換済みの Markdown 群に対して全文検索（ripgrep / Python）またはセマンティック検索（`semantic=True`）を実行します。

```bash
# stdio トランスポート（既定）で MCP サーバーを起動
uv run python -m convmd.cli mcp

# トランスポートを指定する場合（`--transport stdio|sse|streamable-http`、既定 stdio）
uv run python -m convmd.cli mcp --transport streamable-http
```

Claude Desktop 等の `mcpServers` 設定例:
```json
{
  "mcpServers": {
    "convmd": {
      "command": "uv",
      "args": ["--directory", "/path/to/convMD", "run", "convmd", "mcp"]
    }
  }
}
```

### バッチ処理・並列実行と失敗リトライ (`--input-file` / `--workers` / `--retry-failed`)
複数の URL・ファイルパスを 1 行 1 件のテキストファイルにまとめて一括処理できます（`#` で始まる行・空行は無視）。`--workers <N>`（既定 `4`）により複数ターゲットが並列に処理されます。

```bash
# urls.txt: 1行1URL、#はコメント（8ワーカーで並列取得）
uv run python -m convmd.cli --input-file urls.txt --output-dir ./output --workers 8
```

処理後、何も出力を生成できなかったターゲットは `<output-dir>/.convmd_failed.txt` に `URL<TAB>失敗分類<TAB>詳細` 形式で記録されます（分類は `http_403`・`http_404`・`timeout`・`mojibake`・`empty_extraction` 等）。次回は `--retry-failed` を指定すると、その失敗リストだけを再処理します（**同じ `--output-dir` を指定する必要があります**）。全て成功すればファイルは自動的に削除されます。

処理が途中で中断された場合も `--retry-failed` で再開できます。実行中のリストには、未処理のターゲットが `pending`、変換済みのターゲットが `converted`（出力ファイルのパスつき）として残り、変換済みのものは再取得せずに後段の処理へ渡します。

```bash
uv run python -m convmd.cli --retry-failed --output-dir ./output
```

失敗したターゲットが残った場合、および単一ターゲットで Markdown が1件も生成されなかった場合、convMD は終了コード `1` で終了します（ディレクトリ入力・`--depth` クロールは対象外）。スクリプトから呼ぶ場合は終了コードで成否を判定できます。

`--input-file` と `--retry-failed` を同時に指定した場合は `--retry-failed` が優先されます。なお `core/http.py` のリトライ（一時的なネットワークエラーに対する自動再試行）とは独立した仕組みで、こちらは「1回の実行内で自動リトライしても最終的に失敗したターゲット」を、実行をまたいで再試行するためのものです。

### 同名ファイルの扱い
すべてのパーサーの出力ファイル（および IIIF・SpeakerDeck のサブフォルダ、記事内インライン画像）は、保存先に同名ファイルがあっても frontmatter の `source:`（画像は取得元URLのSHA-256ハッシュ8桁）が異なれば上書きせず `_2`, `_3` … を付けて別ファイルに保存します（同じ `source:` なら上書き更新）。タイトルが共通のページや複数記事の図表を一括取得しても結果が消えません。

### EDINET 有価証券報告書の取込 (`edinet:`)
```bash
# 書類管理番号を直接指定
uv run python -m convmd.cli edinet:S100XXXX
# 証券コード（4桁/5桁）または EDINET コードで、直近の報告書を自動検索
uv run python -m convmd.cli edinet:2914
uv run python -m convmd.cli edinet:E00492 --edinet-days 200
```
EDINET API には会社別の検索がないため、日次の提出書類一覧を今日から遡って探します（土日は除外、1日1リクエスト）。`--edinet-days`（既定 `400`）で遡る日数を指定できます。訂正報告書は自動検索の対象外で、書類管理番号を直接指定すれば取得できます。出力の `source:` は API の書類URL（キーなし）、frontmatter には `doc_id`・`edinet_code`・`sec_code`・`period_end`・`extraction: "xbrl"` が入ります。

### 同一ドメインのクロール取得 (`--depth`)
指定したURLと同一ドメイン内のリンクをBFS（幅優先探索）でたどり、複数ページを一括取得します。`--depth 0`（既定）はクロールせず単一ページのみ処理します。

```bash
uv run python -m convmd.cli https://example.com/blog --depth 2
uv run python -m convmd.cli https://example.com/ --depth 2 --crawl-include "/docs/" --crawl-exclude "\.zip$" --crawl-delay 1
```

- `--crawl-limit <N>`: 変換する最大ページ数（既定 `200`、`0` で無制限）。上限に達すると警告を表示します。
- `--crawl-delay <秒>`: ページ取得の最小間隔（既定 `0`）。robots.txt の `Crawl-delay` の方が長ければそちらに従います（最大30秒）。
- `--crawl-include <正規表現>` / `--crawl-exclude <正規表現>`: たどるリンクを URL で絞り込みます（開始URLは常に対象）。
- `--ignore-robots`: 既定では robots.txt が禁止するリンクをたどりません。この指定で無視します（YAML では `respect_robots: false`）。

### 定期実行・デーモンモード (`--interval`)
`--interval` に分数を指定すると、同じ処理を指定間隔で繰り返し実行し続けます（既定は `0` で1回のみ実行）。

```bash
uv run python -m convmd.cli https://example.com/news --interval 30   # 30分ごとに再実行
```

### その他の実行オプション
- `--workers <N>`: バッチ変換・ディレクトリ処理・インライン画像ダウンロード・IIIF連番OCR・AI変換の並列ワーカー数（既定 `4`）。
- `--notebooklm <ノートブックID>`: 変換した Markdown を NotebookLM のソースとして追加します（`uv sync --extra notebooklm` と `notebooklm login` が必要）。
- `--open-obsidian`: 処理完了後、`--obsidian-vault` で指定したVaultをObsidian URIスキーム（`obsidian://open?vault=<Vault名>`）で開きます。`--obsidian-vault` 未指定の場合は警告を表示します。
- `--no-cache`: `.convmd.db` によるキャッシュ・差分スキップを無効化し、常に再取得・再処理します。出力先に `.convmd.db` と `.chroma_db`（埋め込み）を作りません。
- `--origin-line`: 各出力の frontmatter 直後に `> 原典URL: <source>` を挿入します（frontmatter の `source:` を表示しない公開環境向け。`.convmd.yaml` の `origin_line: true` でも指定可）。
- `--pdf-engine pypdf`: PDF を pypdf の素のページ別テキスト（`<!-- p.N -->` つき）で取り込みます。表が多い有価証券報告書では、既定（anydoc/MarkItDown）より出力が小さく、grep しやすくなります（既定は `auto`）。
- `--ocr-engine honkoku`: 画像PDF・画像ファイル・IIIF画像のOCRを Gemini API ではなくローカルの honkoku-ocr（みんなで翻刻OCR、くずし字対応）で行います（`--ocr` と併用。既定は `gemini` で従来どおり）。暗号化PDF・`--pages` 指定にも対応し、出力には「OCR翻刻・未校閲」の警告と `ocr_engine: honkoku` が付きます。
- `--ocr-engine ndl-koten`: 画像PDF・画像ファイルのOCRをローカルの NDL古典籍OCR-Lite（くずし字・変体仮名・漢籍対応、APIキー不要）で行います（`--ocr` と併用、`uv sync --extra ndl-koten` が必要。未インストール時はインストール方法を案内して終了します）。暗号化PDF・`--pages` 指定にも対応し、出力には「OCR翻刻・未校閲」の警告と `ocr_engine: ndl-koten` が付きます。例: `uv run convmd 古文書.pdf --ocr --ocr-engine ndl-koten --pages 3-8`／`uv run convmd ページ.jpg --ocr --ocr-engine ndl-koten`
- `--ocr-engine kraken --ocr-model <モデル>`: 画像PDF・画像ファイルのOCRをローカルの Kraken で行います（`--ocr` と併用、`uv sync --extra kraken` が必要。未インストール時はインストール方法を案内して終了します）。モデルは `--ocr-model` で必ず指定します: `catmus-medieval`（中世ラテン文字写本、略字は展開されません）／`german_print`（Fraktur・ドイツ語／ラテン語印刷物）／Zenodo DOI（`10.5281/zenodo.<id>`）／`.mlmodel` ファイルのパス。モデルは初回使用時にのみダウンロードされます。ライセンスは `catmus-medieval` が CC BY 4.0（[Zenodo 10.5281/zenodo.15030337](https://doi.org/10.5281/zenodo.15030337)）、`german_print` が CC0 1.0（[Zenodo 10.5281/zenodo.10519596](https://doi.org/10.5281/zenodo.10519596)）で、利用者指定の他モデルは未確認のため各レコードで確認してください。出力には「OCR翻刻・未校閲」の警告と `ocr_engine: kraken`・`ocr_model: <指定値>` が付きます。例: `uv run convmd 写本.pdf --ocr --ocr-engine kraken --ocr-model catmus-medieval`／`uv run convmd 新聞.jpg --ocr --ocr-engine kraken --ocr-model german_print`
- ローカルOCR（honkoku／ndl-koten／kraken）はオプション機能です。既定の `uv sync` や `uv sync --extra all` ではインストールされず、モデルもダウンロードされません。必要なエンジンだけを `--extra` で追加してください。
- `--pages <SPEC>`: PDF のみ。指定ページだけを変換・OCR します（例 `3-8`、`1,3,5-7`。1始まり）。出力は `<名前>_p<SPEC>.md` となり、全文変換を上書きしません。
- `--dry-run`: 出力先の絶対パスと処理対象（URL・ローカル・EDINET の別）を表示して終了します。取得も書き込みもしません。
- `--source-url <URL>`: ローカルファイル（手元で保存した PDF など）を変換するとき、frontmatter の `source:` に記録する原典 https URL。
- `--sec-user-agent "氏名 メール"`: sec.gov・fda.gov が要求する、連絡先つきの User-Agent（環境変数 `CONVMD_SEC_USER_AGENT` でも指定可。未指定だと 403 になることがあります）。
- 変換後の品質チェック: 本文が空、1MB 超、文字化けの疑いがある出力は警告ログに出ます（終了コードは変わりません）。PDF はエンジンの出力が文字化け・日本語欠落のとき pypdf のテキスト（`<!-- p.N -->` つき）に自動で切り替わります。
- `--slack-webhook <URL>`: `--summary` で生成したエグゼクティブサマリーを、指定したSlack Incoming Webhook URLに通知します。
- `--podcast-limit <N>`: Podcast/RSSフィードから取得する最新エピソード数（既定 `1`）。
- `--edinet-days <N>`: `edinet:<証券コード|EDINETコード>` で直近の報告書を探す遡及日数（既定 `400`）。

### 出力フォーマットの切替 (`--format`)
```bash
uv run python -m convmd.cli https://zenn.dev/.../slug --format json   # 構造化JSON
uv run python -m convmd.cli ./output/*.md --format epub               # pandoc 必須
uv run python -m convmd.cli ./output/*.md --format docx               # pandoc 必須
uv run python -m convmd.cli ./output/*.md --format html               # pandoc 必須
```

### YAML 設定ファイル (`--config`)
CLI 引数が多くなる場合、YAML ファイルにデフォルトを書いておけます。優先度は **CLI 引数 > `--config <path>` > `./.convmd.yaml` > `~/.convmd.yaml`** です。

```yaml
# ~/.convmd.yaml もしくは ./.convmd.yaml
output_dir: ./output
workers: 4
auto_link: true
normalize_tags: true
tag_similarity_cutoff: 0.9
slack_webhook: https://hooks.slack.com/services/...
podcast_limit: 3

# Obsidian Vault に直接書き出したい場合のみ設定する。
# 設定すると --output-dir より優先されるので、Obsidian を使わない場合は書かないこと。
# obsidian_vault: ~/Obsidian/MyVault
```

キー名は CLI のフラグ名(`--obsidian-vault` → `obsidian_vault`)と同じ snake_case を使います。未知のキーは警告ログを出して無視されます。

**注意**: `obsidian_vault` を設定ファイルに書いた状態でも、コマンドラインで明示的に `--output-dir` を指定すればそちらが優先されます（`--obsidian-vault` を CLI でも指定した場合を除く）。

### Obsidian Vault のタグ正規化 (`--normalize-tags`)
`--auto-link` で AI 生成タグを使う際、`--normalize-tags` を有効にすると **既存 Vault のタグ集合と照合してタグを正規化** します。

- 大文字小文字違い: `python` → `Python`(既存 Vault の表記に統一)
- ハイフン/アンダースコア違い: `machine_learning` → `machine-learning`
- 日本語タグ: 完全一致のみ(fuzzy マッチによる誤マージを回避)

しきい値は `--tag-similarity-cutoff 0.85`(既定)で調整できます。`0.0–1.0`、高いほど厳密。

```bash
uv run python -m convmd.cli https://example.com/article \
    --auto-link --normalize-tags \
    --obsidian-vault ~/Obsidian/MyVault
```

### TLS 設定
既定では証明書検証が有効です。社内ネットワーク等で必要な場合に限り、環境変数 `CONVMD_INSECURE_SSL=1` で検証を無効化できます。

---

## 🏗 アーキテクチャと品質基準

このプロジェクトは `python-safe-coding` 規約に準拠し、以下の基準で実装されています。
- 厳格な型ヒント (Type Hints) の適用と `mypy` (strict) による検証
- `ruff` による高速な静的解析とフォーマット
- 環境非依存（Mac/Windows）のパス操作 (`pathlib.Path`)
- 安全で高速なHTTP通信 (`httpx`)、TLS 検証は既定で有効
- スケーラブルで再利用性の高いモジュール構成（旧 `legacy/` スクリプトの廃止）

### モジュール構成

```
src/convmd/
├── cli.py            # エントリポイント（薄い）
├── cli_args.py       # argparse + RunConfig dataclass
├── pipeline.py       # extract → diff → transform → link → summary → dispatch（並列対応）
├── routing.py        # URL ドメイン別の動的ディスパッチ（プラグイン追加に強い）
├── constants.py      # サフィックス・モデル名・タイムアウトの単一の真実
├── config.py         # 出力先解決（副作用なし）
├── config_file.py    # .convmd.yaml の読み込み
├── exporters/        # md / json / pandoc(epub,pdf,docx,html)
├── commands/         # find / doctor / mcp サブコマンド
├── core/
│   ├── http.py         # 集中化された httpx ヘルパー（TLS設定・リトライ・Accept: text/markdown 対応）
│   ├── gemini.py        # Gemini API 集中化（ThinkingConfig・Native PDF対応）+ UsageTracker
│   ├── cache.py         # SQLite ベースのキャッシュ & unified diff
│   ├── batch.py         # --input-file / --retry-failed の失敗リスト管理（失敗分類付き）
│   ├── frontmatter.py   # frontmatter の読み取り（parse_frontmatter / read_frontmatter_scalar）
│   ├── quality.py       # 変換後の出力チェック / --origin-line
│   ├── browser4.py      # browser4-cli ラッパ（JS描画フォールバック）
│   ├── firecrawl_fallback.py # Firecrawl フォールバック（JS描画の最後の手段、要 FIRECRAWL_API_KEY）
│   ├── failures.py      # 取得失敗の分類（403/404/429/5xx/timeout/DNS/TLS/文字化け/空抽出）と記録
│   ├── parallel_fallback.py # Parallel MCP web_fetch フォールバック（429で停止、原典明記）
│   ├── evidence.py      # エビデンス主題フォルダ振り分け（--evidence-theme / --evidence-auto）
│   ├── crawler.py       # 同一ドメインBFSクローラ
│   ├── iiif.py          # IIIF マニフェスト並列ダウンロード + 任意の bilingual OCR
│   ├── ocr.py           # OCR の薄いラッパ
│   ├── llm_extractor.py # Gemini によるDOM自律解析（Tier 2 抽出 + カスタムスキーマ extra 保持）
│   ├── vector_db.py     # ChromaDB + Gemini バッチ Embedding（`convmd find --semantic`）
│   ├── transform.py     # transform / auto-link / summary
│   ├── download.py      # インライン画像並列取得 / HTML 取得シム
│   └── utils.py         # フロントマター / ファイル名サニタイズ / 同名回避（unique_output_path）
├── parsers/          # 各プラットフォーム別のパーサ群
│   ├── general.py      # trafilatura (Tier 1) + bs4 フォールバック + Content Negotiation
│   ├── common.py       # save_markdown（共通の保存処理）
│   ├── office.py       # anydoc → markitdown → Gemini Native PDF 自動フォールバック
│   ├── media/        # zenn, qiita, wikipedia, kokusho, naj, ndl, audio, hatena, substack, medium, speakerdeck, podcast, edinet, arxiv, egov, kokkai
│   └── sns/          # note, grok(X/Twitter), youtube, github, reddit, hackernews, bluesky, mastodon
└── integrations/     # notebooklm / obsidian(_rest) / notion / slack / vault_tags
```
