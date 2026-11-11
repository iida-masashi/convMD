# 実装計画書: convMD 一次資料保存の完全性担保および仕様整合化

## 1. 背景と目的

[convMD](file:///C:/Users/iidam/gemini/convMD) の全ソースコード（62ファイル）・単体テスト（363件）・ドキュメント（[README.md](file:///C:/Users/iidam/gemini/convMD/README.md) / [SKILL.md](file:///C:/Users/iidam/gemini/convMD/SKILL.md) / [CLAUDE.md](file:///C:/Users/iidam/gemini/convMD/CLAUDE.md)）の突合監査により、単体テストのモック境界をすり抜けている以下の4領域の課題が確認された。

1. **一次資料の上書き破壊・取り違え・文字化け**: 同名ファイル・同名画像の無警告上書き、Wikipediaの `/` 入り記事取り違え、YouTube概要欄チャプターの日本語文字化け、Podcast原典URL消失、拡張子なしPDF配信URLの文字化け等。
2. **AI OCR・AI自律抽出の意図しない誤発動**: IIIFアーカイブで `--ocr` 未指定時も全ページ課金OCRが走る不具合、およびマルチファイル出力・画像主体出力の直後に `extract_with_llm` が誤発動しバッチ処理で本来の出力が脱落する不具合。
3. **キャッシュ・差分検知・検索・エクスポーターの機能不全**: `created_at` タイムスタンプ混入によるキャッシュ100%ミス、`convmd find` / `convmd mcp` での `.convmd.yaml` 無視、`--auto-link` の `tags:` 重複、`--format json` の `tags`/`date` 欠損、ChromaDB チャンクID衝突等。
4. **CLIフラグ・設定ファイル・ドキュメント間の仕様乖離**: `--render-js` / `--workers` の配線漏れ、`.convmd.yaml` の許可キー漏れ、`--dry-run` のディレクトリ作成、`convmd doctor` の検査項目不足等。

本計画は、一次資料の完全性（原文・数値・画像・原典URLの正確な保存）を最優先として、最小限かつ外科的な変更（Surgical Changes）で上記課題を段階的に解消することを目的とする。

---

## 2. 実装前に合意が必要な設計判断（トレードオフと選択肢）

> [!IMPORTANT]
> 以下の4項目は複数の設計アプローチ・トレードオフが存在するため、実装着手前に方針の選択・合意を必要とします。

### 判断1: インライン画像（`output_dir/images/`）の同名すり替わり防止方式
- **処理の概要と背景**: 現在、記事内の画像やYouTubeサムネイルは [`_prepare_image_target`](file:///C:/Users/iidam/gemini/convMD/src/convmd/core/download.py#L76-L92) により `images/<URL末尾のファイル名>`（例: `images/chart1.png`, `images/maxresdefault.jpg`）として保存され、既存ファイルがあるとダウンロードをスキップして流用します。これにより、別記事の図表や2本目以降のYouTubeサムネイルが1件目の画像にすり替わります。
- **選択肢**:
  - **案A（推奨）: 画像URLのSHA-256短縮ハッシュ（8文字）をファイル名に付与する**（例: `images/chart1_a1b2c3d4.png`）
    - メリット: 異なるURLの同名画像は確実に別ファイルとして保存され、同一URLの再取得時は同じファイル名になるため再ダウンロード不要（キャッシュ差分も不変）。既存のフラットな `images/` 構成を維持でき影響範囲が最小。
    - デメリット: 画像ファイル名末尾に `_a1b2c3d4` のような識別子が付く。
  - **案B: 記事ごとのサブフォルダに分離する**（例: `images/<記事ファイル名>/chart1.png`）
    - メリット: 元の画像ファイル名をそのまま維持できる。
    - デメリット: 先に [`unique_output_path`](file:///C:/Users/iidam/gemini/convMD/src/convmd/core/utils.py#L118) で記事の最終ファイル名（`_2` 等の連番含む）を確定させてから画像取得を行う必要があり、全パーサーの処理順序変更が伴う。

### 判断2: IIIFデジタルアーカイブ（国書DB・NDL・国立公文書館）の `--bilingual` 挙動と対応範囲
- **処理の概要と背景**: [`process_iiif_manifest`](file:///C:/Users/iidam/gemini/convMD/src/convmd/core/iiif.py#L58) が `--ocr` 未指定でも `GEMINI_API_KEY` さえあれば全ページOCRを実行してしまうバグを修正します。その際、[README.md](file:///C:/Users/iidam/gemini/convMD/README.md#L224) にある `--bilingual` 単独指定（`--ocr` 省略）の扱いと、[SKILL.md](file:///C:/Users/iidam/gemini/convMD/SKILL.md#L34-L35) で「国書DBと同上」と記載されている NDL・国立公文書館への `--bilingual` 対応範囲を決める必要があります。
- **選択肢**:
  - **案A（推奨）: `--bilingual` 指定時は自動的に翻刻（OCR）も有効化し、NDL・国立公文書館にも `--bilingual` を共通開放する**
    - メリット: [README.md](file:///C:/Users/iidam/gemini/convMD/README.md#L224) のコマンド例と [SKILL.md](file:///C:/Users/iidam/gemini/convMD/SKILL.md#L35) の仕様記述の両方がそのまま正しく機能し、3つの古典籍・公文書アーカイブで操作体系が統一される。
    - デメリット: [`naj.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/parsers/media/naj.py)・[`ndl.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/parsers/media/ndl.py)・[`routing.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/routing.py#L168-L175) にも `bilingual` 引数受け渡しを追加する（各数行の変更）。
  - **案B: `--bilingual` は国書DBのみ・`--ocr` 併用必須とし、README / SKILL.md の記述を縮小修正する**
    - メリット: コード変更が最小。
    - デメリット: 既存の README コマンド例が非互換となり、アーカイブごとに使えるフラグが異なる状態が残る。

### 判断3: 大容量・複数ページのスキャンPDFに対する Gemini OCR 方式
- **処理の概要と背景**: [README.md](file:///C:/Users/iidam/gemini/convMD/README.md#L39) には「20MB以下はインライン送信、20MB超は Files API 自動アップロード」と記載されていますが、[`transcribe_pdf`](file:///C:/Users/iidam/gemini/convMD/src/convmd/core/gemini.py#L167-L198) はインライン一括送信のみです。また、複数ページPDFを1リクエストで一括送信すると途中ページが脱落する問題が [scripts/pdf_ocr_to_md.py](file:///C:/Users/iidam/gemini/convMD/scripts/pdf_ocr_to_md.py#L4-L6) で報告されています。
- **選択肢**:
  - **案A（推奨）: `pypdf` でページ単位に分割して並列OCRし、`<!-- p.N -->` 付きで結合する**
    - メリット: 1ページ単位なら20MB超の大型白書・有報PDFでもサイズ上限に抵触せず、出力トークン上限による後半切り捨てや途中ページ抜けも根本解決できる。`--workers` も活用可能。
    - デメリット: ページ数分のAPIリクエストに分かれる（総入力トークン数は概ね同等。[README.md](file:///C:/Users/iidam/gemini/convMD/README.md#L39) の説明を「ページ分割並列OCR」に更新）。
  - **案B: README記載通り、20MB超のとき Gemini Files API（`client.files.upload` + `delete`）で一括送信する**
    - メリット: 現行 README の文言通りに動作し、API呼び出しが1回で済む。
    - デメリット: 長大PDFで1レスポンスの出力上限（65,536トークン）超過による末尾欠損やページ抜けリスクが残る。
  - **案C: コードは現状維持し、READMEから「20MB超は Files API」の記述を削除して20MB上限と明記する**
    - メリット: 実装変更なし。
    - デメリット: 20MB超のスキャンPDFが変換不能なまま残る。

### 判断4: `routing.py` における AI 自律抽出フォールバックの発動範囲
- **処理の概要と背景**: 現在、[`dispatch_url`](file:///C:/Users/iidam/gemini/convMD/src/convmd/routing.py#L316-L342) は「パーサーの戻り値が `None` または本文100文字未満、もしくは例外発生時」に [`extract_with_llm`](file:///C:/Users/iidam/gemini/convMD/src/convmd/core/llm_extractor.py#L114) を呼び出します。これにより、マルチファイル出力（note・Qiita一覧・Podcast）、画像主体資料（OCRなしIIIF）、APIキー未設定の X(Grok) や字幕なし YouTube まで HTML の AI 抽出が暴発しています。
- **選択肢**:
  - **案A（推奨）: ルート種別ごとに AI フォールバック可否を分離する**
    - 概要: マルチファイル出力（noteプロフィール・Qiitaユーザー・Podcast）および HTML DOM 抽出で代替不能な専用ターゲット（IIIF 3種・X/Grok・YouTube・SpeakerDeck・EDINET・バイナリURL）は AI フォールバック対象外とし、Web記事系ルート（一般サイト・Zenn・Qiita記事・はてな・Medium・Substack・Wikipedia・GitHub・Reddit・HN）のみ失敗/短文時に AI フォールバックを行う。
    - メリット: 誤課金・ゴミファイル生成・バッチ時の出力脱落を完全に防ぎつつ、一般Web記事でのハイブリッド抽出の利便性を維持できる。
  - **案B: 自動 AI フォールバックを全廃し、`--ai-extract` 明示指定時のみ LLM 抽出を実行する**
    - メリット: ユーザーが意図しない AI 課金および AI 再構成テキストの混入が完全にゼロになる（一次情報主義に最も厳格）。
    - デメリット: 静的抽出が失敗する一般Webページでは、ユーザーが `--ai-extract` を付けて再実行する手間が生じる（[README.md](file:///C:/Users/iidam/gemini/convMD/README.md#L46) の仕様変更を伴う）。

---

## 3. 修正対象アーキテクチャ全体像

```mermaid
flowchart TD
    classDef entry fill:#f1f5f9,stroke:#334155,stroke-width:2px,color:#000000;
    classDef guard fill:#dbeafe,stroke:#1d4ed8,stroke-width:2px,color:#000000;
    classDef parser fill:#dcfce7,stroke:#15803d,stroke-width:2px,color:#000000;
    classDef store fill:#fef3c7,stroke:#b45309,stroke-width:2px,color:#000000;

    CLI["CLI・MCP・find: 統一Config解決・dry-run保護"]:::entry
    ROUTE["Routing (dispatch_url): render_js・workers伝播 / ルート別AIフォールバック制御"]:::guard
    HTTP["Core HTTP (core/http.py): 全通信一元化・TLS/UA・redact・PDF Content-Type検知"]:::guard
    PARSE["専用パーサー・General・Office: IIIF明示OCRのみ実行 / Wikipedia・YouTube・EDINET修正"]:::parser
    SAFE["出力安全層 (utils / download): 排他ロック付きunique_output_path / 画像URLハッシュ・サブフォルダ分離"]:::store
    PIPE["Pipeline (diff / transform / embed / export): created_at除外ハッシュ比較 / YAML・JSON・ChromaDB整合化"]:::store

    CLI --> ROUTE
    ROUTE --> HTTP
    ROUTE --> PARSE
    PARSE --> HTTP
    PARSE --> SAFE
    SAFE --> PIPE
```

---

## 4. フェーズ別実装計画（Goal-Driven Execution）

### Phase 1: 出力安全性・同名上書き防止・原典証跡の保全
一次資料ファイルおよび画像の無警告上書き・すり替わり・原典URL欠損を根絶する。

- **[Step 1-1] スレッドセーフな出力パス解決と全パーサーへの適用**
  - 対象: [`src/convmd/core/utils.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/core/utils.py), [`src/convmd/parsers/office.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/parsers/office.py), および `parsers/media/*`, `parsers/sns/*` の各単一ファイル出力パーサー
  - 内容: [`unique_output_path`](file:///C:/Users/iidam/gemini/convMD/src/convmd/core/utils.py#L118-L131) にスレッドロックと `output_dir.mkdir(parents=True, exist_ok=True)` を組み込み（予約またはアトミック作成）、[`convert_office_file`](file:///C:/Users/iidam/gemini/convMD/src/convmd/parsers/office.py#L228-L242) を含む全パーサーの出力先決定を `unique_output_path` 経由に統一する。
  - `-> verify`: 同名・異 `source:` URL を持つ PDF・Wikipedia・GitHub・YouTube 等の連続変換および並列変換テストで `_2.md` に分離され上書きされないことを `pytest` で検証。
- **[Step 1-2] IIIF アーカイブ（国書DB・NDL・国立公文書館）のフォルダ分離・同名異本保護**
  - 対象: [`src/convmd/parsers/media/naj.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/parsers/media/naj.py), [`src/convmd/parsers/media/kokusho.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/parsers/media/kokusho.py), [`src/convmd/parsers/media/ndl.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/parsers/media/ndl.py), [`src/convmd/parsers/media/speakerdeck.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/parsers/media/speakerdeck.py)
  - 内容: [`convert_naj`](file:///C:/Users/iidam/gemini/convMD/src/convmd/parsers/media/naj.py#L38) も `output_dir / safe_title / "images"` サブフォルダ構成に統一する。また同名異本（別 `biblio_id` / `pid` / `item_id` / 別URL）で既存フォルダの `source:` が異なる場合はフォルダ名に ID または連番を付与し、ページ画像の混在・上書きを防止する。
  - `-> verify`: 同一書名・別 `biblio_id` の国書DB 2件および NAJ 2件のテストで、画像と `.md` が別サブフォルダに独立保存されることを検証。
- **[Step 1-3] インライン画像の同名すり替わり防止（※判断1の合意案を適用）**
  - 対象: [`src/convmd/core/download.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/core/download.py#L76-L111)
  - 内容: （案Aの場合）画像URLの SHA-256 先頭8文字をファイル名に付与して別URL画像の衝突と `hash()` のプロセス間非決定性を解消し、HTTP取得を [`download_binary`](file:///C:/Users/iidam/gemini/convMD/src/convmd/core/http.py#L357) 相当のリトライ・UA制御付き処理に統一する。
  - `-> verify`: 異なる2本の YouTube 動画（共に末尾 `/maxresdefault.jpg`）および異なるドメインの同名 `chart.png` で別ファイルとして保存・リンクされることを検証。
- **[Step 1-4] Podcast・ローカル音声の原典 `source:` URL 保全**
  - 対象: [`src/convmd/parsers/media/audio.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/parsers/media/audio.py#L14-L57), [`src/convmd/parsers/media/podcast.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/parsers/media/podcast.py#L59-L75), [`src/convmd/pipeline.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/pipeline.py#L41-L44)
  - 内容: [`convert_audio_file`](file:///C:/Users/iidam/gemini/convMD/src/convmd/parsers/media/audio.py#L14) に `source_url: str | None = None` と `title: str | None = None` を追加し、Podcast 変換時はエンクロージャURL（またはフィードURL）とエピソードタイトルをフロントマターに記録する。ローカル音声でも `cfg.source_url` を伝播する。あわせて Atom フィード（`<entry>`）および音声拡張子の保持に対応する。
  - `-> verify`: Podcast 変換後のフロントマター `source:` に一時ディレクトリパスが残らず `https://...` URL が記録され、`--origin-line` が機能することを検証。

---

### Phase 2: AI誤発動の抑止・ルーティング契約とオプション配線の適正化
意図しない AI 課金・非一次情報の混入・バッチ処理時のファイル脱落を防ぐ。

- **[Step 2-1] IIIF の無断 AI OCR 抑止と `--bilingual` 整合化（※判断2の合意案を適用）**
  - 対象: [`src/convmd/core/iiif.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/core/iiif.py#L58-L86), [`src/convmd/parsers/media/kokusho.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/parsers/media/kokusho.py), [`src/convmd/parsers/media/naj.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/parsers/media/naj.py), [`src/convmd/parsers/media/ndl.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/parsers/media/ndl.py), [`tests/test_iiif.py`](file:///C:/Users/iidam/gemini/convMD/tests/test_iiif.py)
  - 内容: [`process_iiif_manifest`](file:///C:/Users/iidam/gemini/convMD/src/convmd/core/iiif.py#L58) の `do_ocr` 条件を `gemini.is_configured() and ocr_prompt is not None` に修正する。（案Aの場合）`bilingual=True` のときは自動で古典籍 `_OCR_PROMPT` を有効化し、`naj`/`ndl` ルートにも `bilingual` を配線する。
  - `-> verify`: `GEMINI_API_KEY` 設定済み環境で `ocr=False, bilingual=False` のとき Gemini API が 0 回呼び出しになること、`ocr=True` または `bilingual=True` のときのみ呼び出されることを `pytest` で検証。
- **[Step 2-2] パーサー戻り値契約の修正と AI フォールバック制御（※判断4の合意案を適用）**
  - 対象: [`src/convmd/routing.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/routing.py), [`src/convmd/parsers/media/ndl.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/parsers/media/ndl.py#L27-L115), [`src/convmd/parsers/sns/note.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/parsers/sns/note.py#L80), [`src/convmd/parsers/media/qiita.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/parsers/media/qiita.py#L60), [`src/convmd/pipeline.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/pipeline.py#L87-L125)
  - 内容:
    1. [`convert_ndl`](file:///C:/Users/iidam/gemini/convMD/src/convmd/parsers/media/ndl.py#L115) が `md_path`（`Path | None`）を返すよう修正する。
    2. マルチファイル出力の [`convert_note_com`](file:///C:/Users/iidam/gemini/convMD/src/convmd/parsers/sns/note.py#L80) と [`convert_qiita_user`](file:///C:/Users/iidam/gemini/convMD/src/convmd/parsers/media/qiita.py#L60) は `user_dir` ではなく契約通り `None`（または生成ファイルリスト対応）とし、[`routing.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/routing.py) 側でマルチファイルルートおよび非HTML系ルートを AI フォールバック対象から除外する。
    3. 短文で AI フォールバックへ切り替わる記事系パーサー（`zenn`, `medium`, `substack` 等）が失敗前に空同然の `.md` を残さないよう統一する。
  - `-> verify`: NDL・noteクリエイター・Qiitaユーザー・Podcast の各実行（単体および `--input-file` バッチ）で `extract_with_llm` が誤発動せず、生成された全 `.md` が後続フェーズに渡ることを検証。
- **[Step 2-3] `--render-js` および `--workers` の全経路への配線**
  - 対象: [`src/convmd/routing.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/routing.py#L75-L305), [`src/convmd/parsers/general.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/parsers/general.py#L84-L121), 各画像/IIIF利用パーサー
  - 内容: [`fallback_handler`](file:///C:/Users/iidam/gemini/convMD/src/convmd/routing.py#L268)・[`_route_note`](file:///C:/Users/iidam/gemini/convMD/src/convmd/routing.py#L100)・`--ai-extract` 直行パス（[`dispatch_url`](file:///C:/Users/iidam/gemini/convMD/src/convmd/routing.py#L302)）に `render_js=cfg.render_js` を渡す。また `cfg.workers` を [`process_images`](file:///C:/Users/iidam/gemini/convMD/src/convmd/core/download.py#L114) および [`process_iiif_manifest`](file:///C:/Users/iidam/gemini/convMD/src/convmd/core/iiif.py#L34) へ伝播する。
  - `-> verify`: `--render-js` 指定時に一般サイトと `--ai-extract` で `get_html(..., render_js=True)` が呼ばれ、`--workers` 指定値が `process_images` / `process_iiif_manifest` に渡ることをテストで検証。
- **[Step 2-4] PDF OCR 処理の改善（※判断3の合意案を適用）と拡張子なし PDF URL 対応**
  - 対象: [`src/convmd/core/gemini.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/core/gemini.py#L167-L198), [`src/convmd/parsers/office.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/parsers/office.py#L200-L226), [`src/convmd/routing.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/routing.py), [`src/convmd/core/http.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/core/http.py)
  - 内容:
    1. 判断3に基づき [`transcribe_pdf`](file:///C:/Users/iidam/gemini/convMD/src/convmd/core/gemini.py#L167) を改修する。
    2. [`convert_office_file`](file:///C:/Users/iidam/gemini/convMD/src/convmd/parsers/office.py#L200-L226) で既に `used_pdf_ocr=True`（Gemini PDF文字起こし済み）かつ `--schema` 未指定の場合は二重に `extract_with_llm` を呼ばない、または `evidence_type: ai_ocr` と原典未照合の注意書きを明記して偽の「数値照合パス」を防ぐ。
    3. 拡張子なし URL でも HTTP レスポンスの `Content-Type` が `application/pdf` 等のバイナリオフィス形式だった場合はバイナリダウンロード→ `convert_office_file` へルーティングする。
  - `-> verify`: `Content-Type: application/pdf` を返す `/download?id=1` のモックURLが文字化けせず PDF として変換されることを検証。

---

### Phase 3: キャッシュ・差分検知・検索・設定基盤・エクスポーターの整合化
再取得スキップ、全文/意味検索、YAML設定、外部出力フォーマットの一貫性を回復する。

- **[Step 3-1] `created_at` を除外した実質本文ハッシュによるキャッシュ・差分判定**
  - 対象: [`src/convmd/pipeline.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/pipeline.py#L381-L424), [`src/convmd/core/cache.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/core/cache.py)
  - 内容: ハッシュ計算・差分比較時にフロントマター内の動的タイムスタンプ行（`created_at:`）を正規化（除外）して比較するよう修正する。内容不変時は既存の `created_at`（またはキャッシュ状態）を維持して下流フェーズを確実にスキップし、`--diff-only` が実質的な内容変更時のみ `*_diff.md` を生成するようにする。
  - `-> verify`: `generate_frontmatter` を含む実ファイル生成を時間を空けて2回実行し、2回目がスキップされ、`--diff-only` で空振り diff が出ないことを E2E テストで検証。
- **[Step 3-2] YAML 設定・出力先解決の一元化と `--dry-run` 副作用の除去**
  - 対象: [`src/convmd/config_file.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/config_file.py#L26-L64), [`src/convmd/cli.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/cli.py#L33-L69), [`src/convmd/config.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/config.py), [`src/convmd/commands/find_cmd.py`](file:///C:/Users/iidam/gemini/convMD/src/convMD/commands/find_cmd.py#L82-L84), [`src/convmd/commands/mcp_cmd.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/commands/mcp_cmd.py#L24-L70)
  - 内容:
    1. [`_ALLOWED_KEYS`](file:///C:/Users/iidam/gemini/convMD/src/convmd/config_file.py#L36) / [`_COERCERS`](file:///C:/Users/iidam/gemini/convMD/src/convmd/config_file.py#L26) に `edinet_days` (`int`), `sec_user_agent` (`str`), `source_url` (`str`), `input_file` (`Path`), `retry_failed` (`bool`), `dry_run` (`bool`), `tag_similarity_cutoff` (`float`) を追加する。
    2. CLI で `--output-dir` / `--obsidian-vault` が明示指定されたかを `sys.argv` から正確に判定し、YAML の値と偶然一致しても CLI 指定が勝つようにする。
    3. `--dry-run` 指定時は `mkdir` を実行しない（`create=not args.dry_run`）。
    4. `convmd find` および `convmd mcp` でも YAML 設定の `obsidian_vault` / `output_dir` を解決し、MCP の `convert_target_tool` でも `diff_phase` / `embed_phase` を通す。
  - `-> verify`: `.convmd.yaml` に `obsidian_vault` がある状態で `find` / `mcp` が同じ Vault を参照すること、未作成パスへの `--dry-run` でフォルダが作られないことを検証。
- **[Step 3-3] Windows 文字コード安全性（`subprocess`）と `find` 検索挙動の統一**
  - 対象: [`src/convmd/commands/find_cmd.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/commands/find_cmd.py#L29-L59), [`src/convmd/core/browser4.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/core/browser4.py#L56-L112), [`src/convmd/exporters/pandoc_exporter.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/exporters/pandoc_exporter.py#L33)
  - 内容: すべての `subprocess.run(..., text=True)` に `encoding="utf-8", errors="replace"` を明示する。`_rg_search` に `-F`（固定文字列検索、`_python_search` と一致）および `--` セパレータを追加し、`-` 始まりの検索語でもエラーにならないようにする。
  - `-> verify`: 日本語クエリおよび `-1,200` のようなハイフン始まりクエリで `_rg_search` と `_python_search` が同一結果を返すことを検証。
- **[Step 3-4] フロントマター YAML・`--auto-link`・`JsonExporter`・`ChromaDB`・`Gemini` 共通基盤の修正**
  - 対象: [`src/convmd/core/utils.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/core/utils.py#L12-L29), [`src/convmd/core/llm_extractor.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/core/llm_extractor.py#L182-L186), [`src/convmd/core/transform.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/core/transform.py#L120-L135), [`src/convmd/exporters/json_exporter.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/exporters/json_exporter.py#L18-L60), [`src/convmd/core/vector_db.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/core/vector_db.py#L40-L156), [`src/convmd/core/gemini.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/core/gemini.py#L67-L165)
  - 内容:
    1. [`_yaml_format`](file:///C:/Users/iidam/gemini/convMD/src/convmd/core/utils.py#L12) でネストした `Mapping`（辞書）をインデント付き YAML として出力し、`--schema` の追加項目で予約キー（`title`, `source`, `created_at`, `tags`）を上書き・重複させないよう保護する。
    2. [`apply_obsidian_links`](file:///C:/Users/iidam/gemini/convMD/src/convmd/core/transform.py#L128-L132) で `tags: []` の置換および CRLF 改行に対応し、[`link_phase`](file:///C:/Users/iidam/gemini/convMD/src/convmd/pipeline.py#L278-L293) では `scan_vault_tags` を1回だけ事前実行して使い回す。
    3. [`JsonExporter`](file:///C:/Users/iidam/gemini/convMD/src/convmd/exporters/json_exporter.py#L18-L60) で `yaml.safe_load` を用いてブロック配列 `tags` や `created_at` / `published_at` / `extra` を正確に構造化する。
    4. [`ChromaManager.upsert_document`](file:///C:/Users/iidam/gemini/convMD/src/convmd/core/vector_db.py#L142) のチャンク ID をファイル絶対パスのハッシュベースに変更してサブフォルダ間の衝突を解消し、API失敗時はゼロベクトルを書き込まずスキップする。
    5. [`transcribe_image`](file:///C:/Users/iidam/gemini/convMD/src/convmd/core/gemini.py#L148) を `with Image.open(image_path) as img:` に修正し、[`UsageTracker`](file:///C:/Users/iidam/gemini/convMD/src/convmd/core/gemini.py#L67) に `threading.Lock` を追加する。
  - `-> verify`: ネスト辞書フロントマター、`tags: []` への自動リンク、`JsonExporter` 出力配列、サブフォルダ同名ファイルの ChromaDB 登録の各単体テストを追加し検証。

---

### Phase 4: 個別パーサーのデータ欠損・文字化け・HTTP規約違反の修正
各プラットフォーム固有の一次資料欠損バグと HTTP バイパスを修正する。

- **[Step 4-1] `core/http.py` への通信統一と Content Negotiation のスコープ適正化**
  - 対象: [`src/convmd/core/http.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/core/http.py), [`src/convmd/parsers/general.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/parsers/general.py), [`src/convmd/core/iiif.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/core/iiif.py), [`src/convmd/parsers/media/kokusho.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/parsers/media/kokusho.py), [`src/convmd/parsers/media/ndl.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/parsers/media/ndl.py), [`src/convmd/parsers/media/podcast.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/parsers/media/podcast.py)
  - 内容:
    1. `Accept: text/markdown` ヘッダは `accept_markdown: bool = False` オプションとし、[`general.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/parsers/general.py) のみ有効化する（HTML DOM 前提の専用パーサーの破損防止）。また直接 Markdown かの判定にレスポンスの `Content-Type: text/markdown` を活用する。
    2. `iiif.py` / `kokusho.py` / `ndl.py` の生 `httpx.get` を [`get_json`](file:///C:/Users/iidam/gemini/convMD/src/convmd/core/http.py#L125) に、`podcast.py` / `iiif.py` のバイナリ取得を [`download_binary`](file:///C:/Users/iidam/gemini/convMD/src/convmd/core/http.py#L357) に置き換え、リダイレクト追従・リトライ・TLS設定を統一する。
    3. [`get_html`](file:///C:/Users/iidam/gemini/convMD/src/convmd/core/http.py#L349-L353) のエラーログにも `redact()` を適用し、Playwright 起動時にも `_verify_default()`（`ignore_https_errors`）とホスト別 UA を反映する。
  - `-> verify`: リダイレクトを伴う IIIF マニフェスト取得テスト、および専用パーサー呼び出し時に `Accept: text/html` が使われることを検証。
- **[Step 4-2] Wikipedia パーサーの `/` 入り記事名・モバイルURL・本文抽出修正**
  - 対象: [`src/convmd/parsers/media/wikipedia.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/parsers/media/wikipedia.py)
  - 内容: `/wiki/` 以降の全パス（`TCP/IP` 等）を保持し、`ja.m.wikipedia.org` 等のサブドメインから言語コードを正しく抽出する。本文抽出は `#mw-content-text .mw-parser-output`（フォールバック `#mw-content-text`）を対象とし、`<script>` / `<style>` / ナビゲーションを除去しつつ、一次情報である `.infobox` は保持する。
  - `-> verify`: `https://ja.m.wikipedia.org/wiki/TCP/IP` のテストで言語 `"ja"`・記事 `"TCP/IP"` が取得され、`<script>` が除去され `.infobox` の表データが残ることを検証。
- **[Step 4-3] YouTube パーサーのチャプター文字化け・60秒ハング・動画ID抽出の修正**
  - 対象: [`src/convmd/parsers/sns/youtube.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/parsers/sns/youtube.py)
  - 内容:
    1. [`fetch_chapters`](file:///C:/Users/iidam/gemini/convMD/src/convmd/parsers/sns/youtube.py#L82-L93) の `shortDescription` デコードを `json.loads` ベースに変更し、日本語チャプターの文字化けを解消する。また最終字幕以降のチャプターも末尾に出力する。
    2. [`fetch_chapters`](file:///C:/Users/iidam/gemini/convMD/src/convmd/parsers/sns/youtube.py#L67) では SPA 自動 Playwright 起動を無効化（静的HTML内の `<script>` に `ytInitialPlayerResponse` が含まれるため不要）し、60秒タイムアウト待ちを解消する。
    3. [`get_video_id`](file:///C:/Users/iidam/gemini/convMD/src/convmd/parsers/sns/youtube.py#L21-L25) を `urlparse` + `parse_qs`（`v=` パラメータ優先、`/shorts/`, `/embed/`, `/live/`, `youtu.be/` の厳密マッチ）に変更し、[`_fetch_transcript`](file:///C:/Users/iidam/gemini/convMD/src/convmd/parsers/sns/youtube.py#L108) の `requests` 通信にタイムアウトと TLS 設定を付与する。
  - `-> verify`: 日本語タイムスタンプ概要欄を含む HTML からチャプター名が文字化けせず抽出され、Playwright が呼ばれないこと、`/attribution_link?...&v=xxxxxxxxxxx` から正しく ID 抽出されることを検証。
- **[Step 4-4] EDINET および SNS/メディアパーサーの欠損エッジケース修正**
  - 対象: [`src/convmd/parsers/media/edinet.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/parsers/media/edinet.py), [`src/convmd/routing.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/routing.py#L88-L118), [`src/convmd/parsers/sns/reddit.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/parsers/sns/reddit.py), [`src/convmd/parsers/sns/hackernews.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/parsers/sns/hackernews.py), [`src/convmd/parsers/sns/github.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/parsers/sns/github.py), [`src/convmd/parsers/media/zenn.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/parsers/media/zenn.py), [`src/convmd/parsers/media/qiita.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/parsers/media/qiita.py), [`src/convmd/parsers/media/ndl.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/parsers/media/ndl.py#L58-L74)
  - 内容:
    1. `edinet.py`: コンテキストIDの `_NonConsolidatedMember` 有無で `連結・個別` が `"その他"` 同士でも衝突しないよう区別し、`項目名`・`単位` セル内の `|` と改行をエスケープする。
    2. `routing.py` (`_route_twitter` / `_route_note`): ルートURL（`/`）や予約パス（`search`, `explore`, `home`, `i`, `hashtag` 等）をアカウント名と誤認しないよう除外し、個別ポストURL `x.com/<user>/status/<id>` 指定時はタイムライン一括取得にすり替えないよう明示ハンドリング（Grok への該当ポストURL指定または警告）を行う。
    3. `reddit.py`: `raw_json=1` クエリ付与と記述的 User-Agent 設定、リンク投稿時の外部リンクURL（`post["url"]`）出力を追加する。
    4. `hackernews.py`: `<a href="...">` から完全URLを復元して省略URL破損を防ぐ。
    5. `github.py` / `zenn.py` / `qiita.py`: `urlparse` でクエリ・フラグメントを除去してからパス解析し、`qiita.com/items/<id>` 正規URLや GitHub PR レビューコメント・ページネーションに対応する。
    6. `ndl.py`: IIIF マニフェストの多言語 `label` / `metadata` 辞書・空リストに対する `IndexError` 防止ガードを追加する。
  - `-> verify`: 各エッジケース（EDINETセル内パイプ、Redditリンク投稿、HN長尺URL、クエリ付きGitHub/Zenn URL、NDL英語のみlabel）の単体テストを追加し検証。

---

### Phase 5: `doctor` 診断拡充・ドキュメント同期・全体品質ゲート
仕様書・ヘルプ・診断ツールを実装と100%一致させ、全品質ゲートを通過させる。

- **[Step 5-1] `convmd doctor` の診断項目拡充**
  - 対象: [`src/convmd/commands/doctor_cmd.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/commands/doctor_cmd.py)
  - 内容: [SKILL.md](file:///C:/Users/iidam/gemini/convMD/SKILL.md#L68) に記載されている `EDINET_API_KEY`, `XAI_API_KEY`, `FIRECRAWL_API_KEY`, `NOTION_API_TOKEN`, `OBSIDIAN_REST_API_URL`/`KEY`, `CONVMD_SEC_USER_AGENT` の設定確認および `firecrawl` optional extra のインストール確認を追加する。
  - `-> verify`: [`tests/test_doctor_cmd.py`](file:///C:/Users/iidam/gemini/convMD/tests/test_doctor_cmd.py) で新規チェック項目の出力を検証。
- **[Step 5-2] ドキュメント（`README.md` / `SKILL.md` / `CLAUDE.md`）の同期**
  - 対象: [README.md](file:///C:/Users/iidam/gemini/convMD/README.md), [SKILL.md](file:///C:/Users/iidam/gemini/convMD/SKILL.md), [CLAUDE.md](file:///C:/Users/iidam/gemini/convMD/CLAUDE.md)
  - 内容: 合意した設計判断（PDF OCR仕様、AIフォールバック対象、`--bilingual` 範囲、`--edinet-days` の暦日数表記、`--open-obsidian` の挙動、`--schema` 出力形式、サブコマンド `doctor`/`mcp` と `embed_phase` のアーキテクチャ記述）を正確に反映する。
  - `-> verify`: ドキュメント内の全フラグ名・環境変数名・挙動説明が [`cli_args.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/cli_args.py) / [`config_file.py`](file:///C:/Users/iidam/gemini/convMD/src/convmd/config_file.py) と一致することを確認。
- **[Step 5-3] 最終統合テスト・静的解析ゲート**
  - 内容: `uv run ruff check .`、`uv run mypy src`、`uv run pytest`、およびドキュメント内 Mermaid 図の `validate_mermaid.py` 検証を実行し、エラー・警告ゼロを確認する。
  - `-> verify`: 全コマンド終了コード `0` を確認し、`walkthrough.md` に変更差分と検証結果を記録（コミット前にユーザー承認を仰ぐ）。
