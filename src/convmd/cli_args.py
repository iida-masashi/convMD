"""CLI argument parsing and the typed RunConfig dataclass.

We deliberately do NOT use argparse subparsers — the legacy CLI shape ``convmd <target>``
is preserved verbatim. The ``find`` subcommand is detected by inspecting the first
positional argument before parsing (see ``cli.main``).
"""

from __future__ import annotations

import argparse
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class RunConfig:
    target: str
    output_dir: Path
    transform: str | None = None
    obsidian_vault: Path | None = None
    open_obsidian: bool = False
    notebooklm: str | None = None
    auto_link: bool = False
    depth: int = 0
    summary: bool = False
    slack_webhook: str | None = None
    interval: int = 0
    format: str = "md"
    bilingual: bool = False
    ocr: bool = False
    ocr_engine: str = "ndlocr-lite"
    ocr_model: str | None = None
    ocr_compare: str | None = None
    ai_extract: bool = False
    schema: str | None = None
    diff_only: bool = False
    no_cache: bool = False
    show_cost: bool = True
    podcast_limit: int = 1
    edinet_days: int = 400
    normalize_tags: bool = False
    tag_similarity_cutoff: float = 0.85
    render_js: bool = False
    input_file: Path | None = None
    retry_failed: bool = False
    workers: int = 4
    origin_line: bool = False
    dry_run: bool = False
    pdf_engine: str = "auto"
    pages: str | None = None
    source_url: str | None = None
    parallel_fallback: bool = False
    evidence_theme: str | None = None
    evidence_auto: bool = False
    crawl_limit: int = 200
    crawl_delay: float = 0.0
    crawl_include: str | None = None
    crawl_exclude: str | None = None
    respect_robots: bool = True
    extra: dict = field(default_factory=dict)


def _regex(value: str) -> str:
    """argparse type: a valid regular expression, kept as a string."""
    try:
        re.compile(value)
    except re.error as e:
        raise argparse.ArgumentTypeError(f"invalid regular expression {value!r}: {e}") from e
    return value


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="convmd", description="Web to Markdown Toolkit")
    parser.add_argument(
        "target",
        nargs="?",
        default=None,
        help="URL, local file path, or directory path to convert. "
        "Not required when using --input-file or --retry-failed.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        help="Directory to write converted files to (default: ./output, or $CONVMD_OUTPUT_DIR).",
    )
    parser.add_argument("--transform", type=str, default=None)
    parser.add_argument(
        "--obsidian-vault",
        type=Path,
        default=None,
        help="Write output directly into this Obsidian vault. Takes precedence over "
        "--output-dir unless --output-dir was itself explicit on the command line "
        "and --obsidian-vault came only from a config file.",
    )
    parser.add_argument("--open-obsidian", action="store_true")
    parser.add_argument("--notebooklm", type=str, default=None)
    parser.add_argument("--auto-link", action="store_true")
    parser.add_argument("--depth", type=int, default=0)
    parser.add_argument(
        "--crawl-limit",
        type=int,
        default=200,
        help="--depth only: maximum number of pages to convert (default: 200, 0 = unlimited).",
    )
    parser.add_argument(
        "--crawl-delay",
        type=float,
        default=0.0,
        metavar="SECONDS",
        help="--depth only: minimum time between page requests (default: 0). A longer "
        "Crawl-delay in the site's robots.txt takes precedence.",
    )
    parser.add_argument(
        "--crawl-include",
        type=_regex,
        default=None,
        metavar="REGEX",
        help="--depth only: follow just the links whose URL matches.",
    )
    parser.add_argument(
        "--crawl-exclude",
        type=_regex,
        default=None,
        metavar="REGEX",
        help="--depth only: skip links whose URL matches.",
    )
    parser.add_argument(
        "--ignore-robots",
        dest="respect_robots",
        action="store_false",
        help="--depth only: follow links even if robots.txt disallows them.",
    )
    parser.add_argument("--summary", action="store_true")
    parser.add_argument("--slack-webhook", type=str, default=None)
    parser.add_argument("--interval", type=int, default=0)
    parser.add_argument("--format", choices=["md", "json", "epub", "pdf", "docx", "html"], default="md")
    parser.add_argument("--bilingual", action="store_true")
    parser.add_argument("--ocr", action="store_true", help="Enable OCR (local NDLOCR-Lite by default; Gemini only with --ocr-engine gemini)")
    parser.add_argument(
        "--ocr-engine",
        choices=["ndlocr-lite", "gemini", "honkoku", "ndl-koten", "kraken"],
        default="ndlocr-lite",
        help="OCR engine: 'ndlocr-lite' (default, local modern-Japanese OCR; needs "
        "convmd-cli[ndlocr]), 'gemini' (Gemini API; explicit opt-in only, never an "
        "automatic fallback), 'honkoku' (local kuzushiji; convmd-cli[honkoku]), "
        "'ndl-koten' (local NDL古典籍OCR-Lite; convmd-cli[ndl-koten]), or 'kraken' "
        "(local Kraken; convmd-cli[kraken] and --ocr-model). Used with --ocr.",
    )
    parser.add_argument(
        "--ocr-compare",
        choices=["ndlocr-lite", "gemini", "honkoku", "ndl-koten", "kraken"],
        default=None,
        help="With --ocr: read each image/page with this second engine too and list where "
        "the two differ (images, IIIF, scanned PDF pages).",
    )
    parser.add_argument(
        "--ocr-model",
        type=str,
        default=None,
        metavar="MODEL",
        help="Kraken recognition model: 'catmus-medieval' (medieval Latin "
        "manuscripts), 'german_print' (Fraktur/German print), a Zenodo DOI, or "
        "a .mlmodel path. Downloaded on first use; only for --ocr-engine kraken.",
    )
    parser.add_argument("--ai-extract", action="store_true", help="Force autonomous extraction via LLM")
    parser.add_argument("--schema", type=str, default=None, help="Custom JSON schema for LLM extraction")
    parser.add_argument("--diff-only", action="store_true")
    parser.add_argument("--no-cache", action="store_true")
    parser.add_argument("--no-cost", dest="show_cost", action="store_false")
    parser.add_argument("--podcast-limit", type=int, default=1)
    parser.add_argument(
        "--edinet-days",
        type=int,
        default=400,
        help="edinet:<証券コード|EDINETコード> の最新報告書を探す遡及日数 (default: 400)",
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=None,
        help="Path to an explicit YAML config file (overrides ~/.convmd.yaml and ./.convmd.yaml).",
    )
    parser.add_argument(
        "--normalize-tags",
        action="store_true",
        help="Normalize generated tags against existing tags in --obsidian-vault.",
    )
    parser.add_argument(
        "--tag-similarity-cutoff",
        type=float,
        default=0.85,
        help="Fuzzy match cutoff for tag normalization (0.0-1.0, default 0.85).",
    )
    parser.add_argument(
        "--render-js",
        action="store_true",
        help="Use Playwright to render JavaScript before extracting HTML.",
    )
    parser.add_argument(
        "--input-file",
        type=Path,
        default=None,
        help="Process multiple targets (one URL or file path per line, '#' comments "
        "and blank lines ignored) instead of a single positional target. If a "
        "positional target is also given, --input-file takes precedence.",
    )
    parser.add_argument(
        "--retry-failed",
        action="store_true",
        help="Reprocess only the targets that failed on a previous --input-file "
        "(or --retry-failed) run. Reads <output-dir>/.convmd_failed.txt, so this "
        "must be run with the same --output-dir as the original run.",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=4,
        help="Max concurrent workers for batch processing, image downloads, IIIF OCR, "
        "--transform and --auto-link (default: 4).",
    )
    parser.add_argument(
        "--pages",
        default=None,
        metavar="SPEC",
        help="PDF and IIIF only: convert (and OCR) just these 1-based pages, e.g. 3-8 or 1,3,5-7. "
        "The output file is named <name>_p<SPEC>.md so a full conversion is never overwritten.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the output directory and what would be processed, then exit without "
        "fetching or writing anything.",
    )
    parser.add_argument(
        "--pdf-engine",
        choices=["auto", "pypdf"],
        default="auto",
        help="PDF text extraction: 'auto' (anydoc/MarkItDown, pypdf as fallback) or 'pypdf' "
        "(plain per-page text with <!-- p.N --> markers; compact for table-heavy filings).",
    )
    parser.add_argument(
        "--origin-line",
        action="store_true",
        help="Insert '> 原典URL: <source>' right after the frontmatter of each output, for "
        "publishers (e.g. Quartz) that do not render the frontmatter 'source:' field.",
    )
    parser.add_argument(
        "--source-url",
        type=str,
        default=None,
        help="Original https URL to record as 'source:' for a local file target "
        "(e.g. a PDF you saved by hand). Ignored for URL targets.",
    )
    parser.add_argument(
        "--parallel-fallback",
        dest="parallel_fallback",
        action="store_true",
        default=False,
        help="Explicitly enable the Parallel MCP (web_fetch) fallback. It is "
        "off by default because its free-quota/paid boundary cannot be "
        "determined locally; enabling it is the explicit opt-in.",
    )
    parser.add_argument(
        "--no-parallel-fallback",
        dest="parallel_fallback",
        action="store_false",
        help="Disable the Parallel MCP fallback (already off by default).",
    )
    parser.add_argument(
        "--evidence-theme",
        type=str,
        default=None,
        metavar="SUBDIR",
        help="Save output under <output-dir>/<SUBDIR>/ (e.g. sources/it/ai_governance) "
        "instead of the output root. Relative path only.",
    )
    parser.add_argument(
        "--evidence-auto",
        action="store_true",
        help="Infer the evidence theme folder (sources/<主題>/...) from the URL/title "
        "using built-in rules plus .convmd-evidence.yaml overrides.",
    )
    parser.add_argument(
        "--sec-user-agent",
        type=str,
        default=None,
        help="User-Agent for sec.gov/fda.gov, which require you to identify yourself "
        "(e.g. 'Your Name your@email'). Same as $CONVMD_SEC_USER_AGENT.",
    )
    return parser


def build_find_parser() -> argparse.ArgumentParser:
    """Parser for the ``find`` subcommand. Used only when first arg is literally 'find'."""
    parser = argparse.ArgumentParser(prog="convmd find", description="Search converted Markdown")
    parser.add_argument("query", help="Search query")
    parser.add_argument("--in", dest="search_dir", type=Path, default=None)
    parser.add_argument("--limit", type=int, default=50)
    parser.add_argument("-i", "--ignore-case", action="store_true")
    parser.add_argument("--frontmatter-only", action="store_true")
    parser.add_argument("-s", "--semantic", action="store_true", help="Perform semantic search using ChromaDB and embeddings")
    parser.add_argument("--domain", type=str, default=None, help="Filter semantic search by source domain/string")
    parser.add_argument("--title", type=str, default=None, help="Filter semantic search by title string")
    return parser


def build_doctor_parser() -> argparse.ArgumentParser:
    """Parser for the ``doctor`` subcommand. Used only when first arg is literally 'doctor'."""
    return argparse.ArgumentParser(
        prog="convmd doctor", description="Run environment health checks"
    )


def build_mcp_parser() -> argparse.ArgumentParser:
    """Parser for the ``mcp`` subcommand. Used only when first arg is literally 'mcp'."""
    parser = argparse.ArgumentParser(
        prog="convmd mcp", description="Run convMD as a Model Context Protocol (MCP) server"
    )
    parser.add_argument(
        "--transport",
        choices=["stdio", "sse", "streamable-http"],
        default="stdio",
        help="MCP transport protocol (default: stdio)",
    )
    return parser


def _typed(
    args: argparse.Namespace,
    name: str,
    default: Any,
    expected_type: type | tuple[type, ...] | None,
) -> Any:
    """Tolerant attribute getter: returns the default if the attribute is missing
    or not of the expected type (e.g. a stray MagicMock from a partially-stubbed args object)."""
    value = getattr(args, name, default)
    if value is None:
        return default
    if expected_type and not isinstance(value, expected_type):
        return default
    return value


def to_run_config(args: argparse.Namespace, output_dir: Path) -> RunConfig:
    target = getattr(args, "target", None)
    return RunConfig(
        target=str(target) if target is not None else "",
        output_dir=output_dir,
        transform=_typed(args, "transform", None, str),
        obsidian_vault=_typed(args, "obsidian_vault", None, Path),
        open_obsidian=_typed(args, "open_obsidian", False, bool),
        notebooklm=_typed(args, "notebooklm", None, str),
        auto_link=_typed(args, "auto_link", False, bool),
        depth=_typed(args, "depth", 0, int),
        summary=_typed(args, "summary", False, bool),
        slack_webhook=_typed(args, "slack_webhook", None, str),
        interval=_typed(args, "interval", 0, int),
        format=_typed(args, "format", "md", str),
        bilingual=_typed(args, "bilingual", False, bool),
        ocr=_typed(args, "ocr", False, bool),
        ocr_engine=_typed(args, "ocr_engine", "ndlocr-lite", str),
        ocr_model=_typed(args, "ocr_model", None, str),
        ocr_compare=_typed(args, "ocr_compare", None, str),
        ai_extract=_typed(args, "ai_extract", False, bool),
        schema=_typed(args, "schema", None, str),
        diff_only=_typed(args, "diff_only", False, bool),
        no_cache=_typed(args, "no_cache", False, bool),
        show_cost=_typed(args, "show_cost", True, bool),
        podcast_limit=_typed(args, "podcast_limit", 1, int),
        edinet_days=_typed(args, "edinet_days", 400, int),
        normalize_tags=_typed(args, "normalize_tags", False, bool),
        tag_similarity_cutoff=_typed(args, "tag_similarity_cutoff", 0.85, float),
        render_js=_typed(args, "render_js", False, bool),
        input_file=_typed(args, "input_file", None, Path),
        retry_failed=_typed(args, "retry_failed", False, bool),
        workers=max(1, _typed(args, "workers", 4, int)),
        origin_line=_typed(args, "origin_line", False, bool),
        dry_run=_typed(args, "dry_run", False, bool),
        pdf_engine=_typed(args, "pdf_engine", "auto", str),
        pages=_typed(args, "pages", None, str),
        source_url=_typed(args, "source_url", None, str),
        parallel_fallback=_typed(args, "parallel_fallback", False, bool),
        evidence_theme=_typed(args, "evidence_theme", None, str),
        evidence_auto=_typed(args, "evidence_auto", False, bool),
        crawl_limit=max(0, _typed(args, "crawl_limit", 200, int)),
        crawl_delay=max(0.0, float(_typed(args, "crawl_delay", 0.0, (int, float)))),
        crawl_include=_typed(args, "crawl_include", None, str),
        crawl_exclude=_typed(args, "crawl_exclude", None, str),
        respect_robots=_typed(args, "respect_robots", True, bool),
    )
