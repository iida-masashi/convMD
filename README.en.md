# ConvMD

English | [日本語](README.md)

**ConvMD** converts web pages and Japanese business documents to Markdown
while preserving provenance — original URL, retrieval time, extraction route,
quality flags, and whether an external (paid) service was used — so converted
files remain traceable research material. It is aimed at Japanese-language
business-document and web-research users, primarily consultants, analysts, and
other research professionals.

![Python Version](https://img.shields.io/badge/python-3.11%2B-blue.svg)
![License](https://img.shields.io/badge/license-MIT-green.svg)

```bash
uv tool install convmd-cli
# or: pipx install convmd-cli

convmd https://laws.e-gov.go.jp/law/322AC0000000049
```

The CLI is the primary public surface. The Python library (`import convmd`)
and the MCP server (`convmd mcp`) are auxiliary.

## Example (real public source)

Converting the Labor Standards Act (Act No. 49 of 1947) from e-Gov produces
Markdown preceded by provenance frontmatter (excerpt, retrieved 2026-12-29):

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

The body preserves the article hierarchy as Markdown.

## Provenance schema v1

Every output carries these core frontmatter keys; additional keys are free-form.

| Key | Meaning |
|---|---|
| `title` / `source` / `created_at` / `tags` | Title, original URL or local path, retrieval time (UTC), tags |
| `schema_version` | Schema version (currently `1`) |
| `convmd_version` | ConvMD version that produced the file |
| `extraction` | Route (`direct` / `ocr` / `ai` / `parallel_web_fetch`, ...) |
| `evidence_type` | Source type (`primary_source` / `ai_mediated` / `unspecified`, ...) |
| `quality_score` / `quality_flags` | Conversion-quality indicator and warnings (`null` / `[]` if unassessed) |
| `ocr_engine` | OCR engine name (only for OCR, else `null`) |
| `external_service` | External service used (else `null`) |
| `paid_service_used` | Whether a paid service was used |

## External services and OCR policy

- OCR is local-first. `--ocr` defaults to **NDLOCR-Lite**
  (`convmd-cli[ndlocr]`) for modern Japanese.
- For kuzushiji, use **honkoku** (`convmd-cli[honkoku]`,
  `--ocr-engine honkoku`) or NDL古典籍OCR-Lite (`convmd-cli[ndl-koten]`);
  for medieval Latin / Fraktur, Kraken (`convmd-cli[kraken]`). honkoku
  remains available as an option and reads PDFs, image files, and IIIF
  canvases. Kraken model licenses: `catmus-medieval` is CC BY 4.0
  ([Zenodo 10.5281/zenodo.15030337](https://doi.org/10.5281/zenodo.15030337))
  and `german_print` is CC0 1.0
  ([Zenodo 10.5281/zenodo.10519596](https://doi.org/10.5281/zenodo.10519596));
  other user-specified models are not verified — check each record.
  See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
- **Gemini is used only when explicitly specified** (`--ocr-engine gemini`,
  `--ai-extract`, `--transform`, `--bilingual`, ...). There is no automatic
  fallback; merely having an API key configured changes nothing.
- Paid services are explicit opt-in only. Services whose free-quota/paid
  boundary cannot be determined locally (Parallel, Firecrawl, Gemini
  embeddings) are off by default and require explicit opt-in
  (`--parallel-fallback`, `CONVMD_FIRECRAWL=1`, `CONVMD_EMBED=1`).

## Extras

| Extra | Contents |
|---|---|
| `convmd-cli[ndlocr]` | NDLOCR-Lite (modern Japanese OCR, default engine) |
| `convmd-cli[honkoku]` | honkoku-ocr (kuzushiji OCR) |
| `convmd-cli[ndl-koten]` | NDL古典籍OCR-Lite |
| `convmd-cli[ocr]` | ndlocr + ndl-koten + honkoku |
| `convmd-cli[kraken]` | Kraken (heavy; explicit only, not in `all`) |
| `convmd-cli[all]` | Standard features + ndlocr |
| Others | `whisper` / `render` / `firecrawl` / `notebooklm` / `image` / `scripts` / `mcp` |

## Features

- Web extraction (trafilatura, `Accept: text/markdown` negotiation) plus
  dedicated parsers: Zenn, Qiita, note, Wikipedia, GitHub, Bluesky, Mastodon,
  arXiv, e-Gov laws, National Diet records, EDINET securities filings,
  Japanese digital archives (Kokusho, NDL Digital Collections, National
  Archives of Japan via IIIF), Reddit, Hacker News, Hatena Blog, Substack,
  Medium, SpeakerDeck, podcasts/RSS, YouTube transcripts.
- Local PDF/Office conversion (anydoc + MarkItDown), including shapes,
  SmartArt, and embedded charts to Mermaid/tables; images, `.eml`, Visio,
  draw.io, Jupyter notebooks, EPUB/RTF/ODF.
- Local audio/video transcription with faster-whisper (extra).
- Batch processing, failure classification with `.convmd_failed.txt`,
  cache/diff tracking, full-text and semantic search, `convmd doctor`.
- Output formats: Markdown, JSON, and EPUB/PDF/DOCX/HTML via pandoc.

See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for third-party
licenses and [SECURITY.md](SECURITY.md) for security reporting. Issue
handling is best-effort. The Japanese README is maintained as an equal
counterpart; update both in the same PR.
