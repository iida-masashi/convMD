"""Centralized dispatch from a URL to the appropriate parser.

Each route is a ``(predicate, handler)`` pair. The first match wins.

Handlers re-resolve their target function from its module at call time (rather than
binding it at registration time). This keeps patches like
``patch("convmd.parsers.sns.youtube.convert_youtube")`` effective in tests.
"""

from __future__ import annotations

import importlib
import logging
from pathlib import Path
from typing import Any, Callable, cast
from urllib.parse import ParseResult, urlparse

from convmd.cli_args import RunConfig

logger = logging.getLogger(__name__)

Predicate = Callable[[ParseResult], bool]
Handler = Callable[[str, ParseResult, Path, RunConfig], Path | None]

# Module-scope so dispatch_url can also consult it to keep binary URLs out of
# the text-decoding LLM fallback paths.
_OFFICE_SUFFIXES: tuple[str, ...] = (".pdf", ".docx", ".doc", ".pptx", ".ppt", ".xlsx", ".xls")


def _is_binary_url(target_url: str) -> bool:
    """True iff the URL path ends in a known binary office/PDF suffix.

    ``get_html`` would force-decode such bodies as text (mojibake), so the
    ``--ai-extract`` shortcut and semantic-fallback branches must skip them
    and let the office route handle the download.
    """
    return urlparse(target_url).path.lower().endswith(_OFFICE_SUFFIXES)


def _is_edinet_target(target_url: str) -> bool:
    """``edinet:<code>`` is an API target, not a web page; HTML/LLM fallbacks don't apply."""
    return urlparse(target_url).scheme == "edinet"


# A result whose body (frontmatter excluded) is shorter than this is treated as a failed
# extraction and retried with AI. Counting raw file bytes let a frontmatter-only file
# with a long title/URL pass as a success.
_MIN_BODY_CHARS = 100


def _is_too_small(path: Path) -> bool:
    from convmd.core.utils import body_text

    if path.is_dir():
        return not any(path.glob("*.md"))
    try:
        return len(body_text(path.read_text(encoding="utf-8", errors="ignore"))) < _MIN_BODY_CHARS
    except OSError:
        return True


_NOTE_RESERVED_PATHS = {
    "search",
    "explore",
    "login",
    "signup",
    "terms",
    "privacy",
    "settings",
    "hashtag",
    "topic",
    "categories",
    "contests",
    "magazines",
    "membership",
    "info",
    "help",
    "faq",
    "api",
}

_X_RESERVED_PATHS = {
    "search",
    "explore",
    "home",
    "i",
    "hashtag",
    "settings",
    "notifications",
    "messages",
    "compose",
    "intent",
    "login",
    "signup",
    "tos",
    "privacy",
}

_NO_FALLBACK_DOMAINS = (
    "x.com",
    "twitter.com",
    "youtube.com",
    "youtu.be",
    "kokusho.nijl.ac.jp",
    "digital.archives.go.jp",
    "dl.ndl.go.jp",
    "speakerdeck.com",
    "bsky.app",
    "arxiv.org",
    "laws.e-gov.go.jp",
    "kokkai.ndl.go.jp",
)


def _allows_ai_fallback(target_url: str, parsed: ParseResult) -> bool:
    """Return True only for single-article HTML routes where LLM fallback makes sense."""
    return not _is_binary_url(target_url) and _is_single_document(target_url, parsed)


def _is_single_document(target_url: str, parsed: ParseResult) -> bool:
    """One page or file that a fallback can re-fetch (not a feed, listing or API target)."""
    if _is_edinet_target(target_url) or _is_iiif_manifest(parsed):
        return False
    if parsed.path.endswith((".rss", ".xml", "/feed", "/rss")):
        return False
    if _has_domain(*_NO_FALLBACK_DOMAINS)(parsed):
        return False
    parts = [seg for seg in parsed.path.strip("/").split("/") if seg]
    if _has_domain("note.com")(parsed) and _is_note_profile(parts):
        return False  # multi-file creator profile
    if _has_domain("qiita.com")(parsed):
        if "items" not in parts:
            return False  # multi-file user listing or top page
    return True


def _has_domain(*needles: str) -> Predicate:
    def check(p: ParseResult) -> bool:
        # 部分文字列一致は不可: "x.com" が vistex.com / latex.com に誤一致し X(Grok) 経路へ流れた。
        host = (p.hostname or "").lower()
        return any(host == n or host.endswith("." + n) for n in needles)

    return check


def _dynamic_call(module: str, func: str, *args: Any, **kwargs: Any) -> Any:
    mod = importlib.import_module(module)
    fn = getattr(mod, func)
    return fn(*args, **kwargs)


def _route(predicate: Predicate, module: str, func: str, log_message: str | None = None,
           pass_cfg_kwargs: tuple[str, ...] = ()) -> tuple[Predicate, Handler]:
    """Build a route that dynamically resolves ``module.func`` at dispatch time."""

    def handler(url: str, _p: ParseResult, out: Path, cfg: RunConfig) -> Path | None:
        if log_message:
            logger.info(log_message)
        kwargs = {k: getattr(cfg, k) for k in pass_cfg_kwargs}
        return cast("Path | None", _dynamic_call(module, func, url, out, **kwargs))

    return predicate, handler


def _is_note_profile(parts: list[str]) -> bool:
    """A note.com creator page (all their notes), from the URL path segments."""
    return len(parts) == 1 and parts[0].lower() not in _NOTE_RESERVED_PATHS


def _route_note(predicate: Predicate) -> tuple[Predicate, Handler]:
    def handler(url: str, p: ParseResult, out: Path, cfg: RunConfig) -> Path | None:
        parts = [seg for seg in p.path.strip("/").split("/") if seg]
        if _is_note_profile(parts):
            logger.info("Detected note.com creator profile. Fetching all notes...")
            return cast(
                "Path | None",
                _dynamic_call("convmd.parsers.sns.note", "convert_note_com", parts[0], out),
            )
        if (
            len(parts) == 3
            and parts[1] == "n"
            and parts[0].lower() not in _NOTE_RESERVED_PATHS
        ):
            logger.info("Detected note.com article. Fetching via note API...")
            return cast(
                "Path | None",
                _dynamic_call("convmd.parsers.sns.note", "convert_note_article", url, out),
            )
        else:
            kwargs: dict[str, Any] = {}
            if getattr(cfg, "render_js", False):
                kwargs["render_js"] = True
            if getattr(cfg, "workers", 4) != 4:
                kwargs["workers"] = cfg.workers
            return cast(
                "Path | None",
                _dynamic_call("convmd.parsers.general", "convert_general_website", url, out, **kwargs),
            )

    return predicate, handler


def _route_twitter(predicate: Predicate) -> tuple[Predicate, Handler]:
    def handler(url: str, p: ParseResult, out: Path, _cfg: RunConfig) -> Path | None:
        parts = [seg for seg in p.path.strip("/").split("/") if seg]
        if not parts or parts[0].lower() in _X_RESERVED_PATHS:
            logger.warning(f"Unsupported X/Twitter URL (no account handle): {url}")
            return None
        screen_name = parts[0].lstrip("@")
        if len(parts) >= 3 and parts[1].lower() == "status":
            status_id = parts[2]
            logger.info(
                f"Detected X.com status URL for @{screen_name} ({status_id}). Fetching via Grok..."
            )
            return cast(
                "Path | None",
                _dynamic_call(
                    "convmd.parsers.sns.grok",
                    "convert_grok",
                    screen_name,
                    out,
                    status_id=status_id,
                ),
            )
        logger.info(f"Detected X.com account: @{screen_name}. Fetching recent posts via Grok...")
        return cast(
            "Path | None",
            _dynamic_call("convmd.parsers.sns.grok", "convert_grok", screen_name, out),
        )

    return predicate, handler


_IIIF_CFG = ("bilingual", "ocr", "workers", "ocr_engine", "ocr_model", "pages", "ocr_compare")


def _is_iiif_manifest(p: ParseResult) -> bool:
    """A manifest URL: ".../manifest[.json]" with "iiif" somewhere in it."""
    path = p.path.lower().rstrip("/")
    return (
        p.scheme in ("http", "https")
        and path.endswith(("/manifest", "/manifest.json"))
        and "iiif" in f"{p.netloc}{path}".lower()
    )


def _build_routes() -> list[tuple[Predicate, Handler]]:
    routes: list[tuple[Predicate, Handler]] = [
        _route(
            lambda p: p.scheme == "edinet",
            "convmd.parsers.media.edinet",
            "convert_edinet",
            "Detected EDINET target. Fetching XBRL CSV via EDINET API...",
            pass_cfg_kwargs=("edinet_days",),
        ),
        _route_note(_has_domain("note.com")),
        _route_twitter(_has_domain("x.com", "twitter.com")),
        _route(
            _has_domain("youtube.com", "youtu.be"),
            "convmd.parsers.sns.youtube",
            "convert_youtube",
            "Detected YouTube video. Extracting transcript...",
        ),
        _route(
            _has_domain("qiita.com"),
            "convmd.parsers.media.qiita",
            "convert_qiita",
            "Detected Qiita URL. Processing...",
        ),
        _route(
            _has_domain("zenn.dev"),
            "convmd.parsers.media.zenn",
            "convert_zenn",
            "Detected Zenn URL. Processing...",
        ),
        _route(
            _has_domain("wikipedia.org"),
            "convmd.parsers.media.wikipedia",
            "convert_wikipedia",
            "Detected Wikipedia URL. Processing...",
        ),
        _route(
            _has_domain("kokusho.nijl.ac.jp"),
            "convmd.parsers.media.kokusho",
            "convert_kokusho",
            "Detected Kokusho Database URL. Processing...",
            pass_cfg_kwargs=_IIIF_CFG,
        ),
        _route(
            _has_domain("digital.archives.go.jp"),
            "convmd.parsers.media.naj",
            "convert_naj",
            "Detected National Archives of Japan URL. Processing...",
            pass_cfg_kwargs=_IIIF_CFG,
        ),
        _route(
            _is_iiif_manifest,
            "convmd.parsers.media.iiif_manifest",
            "convert_iiif",
            "Detected IIIF manifest. Downloading images...",
            pass_cfg_kwargs=_IIIF_CFG,
        ),
        _route(
            _has_domain("dl.ndl.go.jp"),
            "convmd.parsers.media.ndl",
            "convert_ndl",
            "Detected NDL Digital Collection URL. Processing...",
            pass_cfg_kwargs=_IIIF_CFG,
        ),
        _route(
            _has_domain("bsky.app"),
            "convmd.parsers.sns.bluesky",
            "convert_bluesky",
            "Detected Bluesky URL. Fetching thread via the public API...",
        ),
        _route(
            lambda p: _has_domain("arxiv.org")(p) and p.path.startswith(("/abs/", "/pdf/")),
            "convmd.parsers.media.arxiv",
            "convert_arxiv",
            "Detected arXiv paper. Fetching metadata and PDF...",
        ),
        _route(
            lambda p: _has_domain("laws.e-gov.go.jp")(p) and p.path.startswith("/law/"),
            "convmd.parsers.media.egov",
            "convert_egov",
            "Detected e-Gov law URL. Fetching via the 法令API...",
        ),
        _route(
            _has_domain("kokkai.ndl.go.jp"),
            "convmd.parsers.media.kokkai",
            "convert_kokkai",
            "Detected 国会会議録 URL. Fetching via the 会議録API...",
        ),
        _route(
            _has_domain("github.com"),
            "convmd.parsers.sns.github",
            "convert_github",
            "Detected GitHub URL. Processing...",
        ),
        _route(
            _has_domain("reddit.com"),
            "convmd.parsers.sns.reddit",
            "convert_reddit",
            "Detected Reddit URL. Processing...",
        ),
        _route(
            _has_domain("news.ycombinator.com"),
            "convmd.parsers.sns.hackernews",
            "convert_hackernews",
            "Detected Hacker News item. Processing...",
        ),
        _route(
            _has_domain("hatenablog.com", "b.hatena.ne.jp", "hatenablog.jp"),
            "convmd.parsers.media.hatena",
            "convert_hatena",
            "Detected Hatena URL. Processing...",
        ),
        _route(
            _has_domain("substack.com"),
            "convmd.parsers.media.substack",
            "convert_substack",
            "Detected Substack URL. Processing...",
        ),
        _route(
            _has_domain("medium.com"),
            "convmd.parsers.media.medium",
            "convert_medium",
            "Detected Medium URL. Processing...",
        ),
        _route(
            _has_domain("speakerdeck.com"),
            "convmd.parsers.media.speakerdeck",
            "convert_speakerdeck",
            "Detected SpeakerDeck URL. Processing...",
            pass_cfg_kwargs=("ocr", "ocr_engine", "ocr_model"),
        ),
    ]

    def _mastodon(p: ParseResult) -> bool:
        from convmd.parsers.sns.mastodon import is_mastodon_status_url

        return is_mastodon_status_url(p)

    routes.append(
        _route(
            _mastodon,
            "convmd.parsers.sns.mastodon",
            "convert_mastodon",
            "Detected a Mastodon-style status URL. Fetching thread via the public API...",
        )
    )

    def is_rss(p: ParseResult) -> bool:
        return p.path.endswith((".rss", ".xml", "/feed", "/rss"))

    def podcast_handler(url: str, _p: ParseResult, out: Path, cfg: RunConfig) -> Path | None:
        logger.info("Detected RSS feed. Treating as podcast...")
        return cast(
            "Path | None",
            _dynamic_call(
                "convmd.parsers.media.podcast",
                "convert_podcast",
                url,
                out,
                limit=cfg.podcast_limit,
            ),
        )

    routes.append((is_rss, podcast_handler))

    def is_office_url(p: ParseResult) -> bool:
        return p.path.lower().endswith(_OFFICE_SUFFIXES)

    def office_url_handler(url: str, p: ParseResult, out: Path, cfg: RunConfig) -> Path | None:
        import tempfile
        import urllib.parse
        from pathlib import Path as _P

        from convmd.core.http import download_binary
        from convmd.parsers.office import convert_office_file

        suffix = _P(p.path).suffix.lower()
        filename = _P(urllib.parse.unquote(p.path)).name or f"download{suffix}"
        logger.info(f"Detected {suffix.upper()} URL. Downloading and processing via markitdown...")
        with tempfile.TemporaryDirectory() as td:
            local = _P(td) / filename
            if not download_binary(url, local):
                logger.error(f"Failed to download {url}")
                return None
            return convert_office_file(
                local,
                out,
                ai_extract=cfg.ai_extract if cfg else False,
                ocr=cfg.ocr if cfg else False,
                ocr_engine=getattr(cfg, "ocr_engine", "ndlocr-lite") if cfg else "ndlocr-lite",
                ocr_model=getattr(cfg, "ocr_model", None) if cfg else None,
                schema=cfg.schema if cfg else None,
                source_url=url,
                pdf_engine=cfg.pdf_engine if cfg else "auto",
                workers=getattr(cfg, "workers", 4) if cfg else 4,
                pages=getattr(cfg, "pages", None) if cfg else None,
                ocr_compare=getattr(cfg, "ocr_compare", None),
            )

    routes.append((is_office_url, office_url_handler))

    def fallback_handler(url: str, _p: ParseResult, out: Path, cfg: RunConfig) -> Path | None:
        logger.info("Falling back to general website extraction...")
        kwargs: dict[str, Any] = {}
        if getattr(cfg, "render_js", False):
            kwargs["render_js"] = True
        if getattr(cfg, "workers", 4) != 4:
            kwargs["workers"] = cfg.workers
        return cast(
            "Path | None",
            _dynamic_call("convmd.parsers.general", "convert_general_website", url, out, **kwargs),
        )

    routes.append((lambda _p: True, fallback_handler))
    return routes


_routes_cache: list[tuple[Predicate, Handler]] | None = None


def _routes() -> list[tuple[Predicate, Handler]]:
    global _routes_cache
    if _routes_cache is None:
        _routes_cache = _build_routes()
    return _routes_cache


def _convert_detected_pdf_bytes(
    pdf_bytes: bytes, target_url: str, output_dir: Path, cfg: RunConfig
) -> Path | None:
    import tempfile
    import urllib.parse

    from convmd.parsers.office import convert_office_file

    raw_name = Path(urllib.parse.unquote(urlparse(target_url).path)).name
    if not raw_name.lower().endswith(".pdf"):
        raw_name = f"{raw_name or 'document'}.pdf"
    with tempfile.TemporaryDirectory() as td:
        local = Path(td) / raw_name
        local.write_bytes(pdf_bytes)
        return convert_office_file(
            local,
            output_dir,
            ai_extract=getattr(cfg, "ai_extract", False),
            ocr=getattr(cfg, "ocr", False),
            ocr_engine=getattr(cfg, "ocr_engine", "ndlocr-lite"),
            ocr_model=getattr(cfg, "ocr_model", None),
            schema=getattr(cfg, "schema", None),
            source_url=target_url,
            pdf_engine=getattr(cfg, "pdf_engine", "auto"),
            workers=getattr(cfg, "workers", 4),
            pages=getattr(cfg, "pages", None),
            ocr_compare=getattr(cfg, "ocr_compare", None),
        )


def _allows_parallel_fallback(target_url: str, parsed: ParseResult) -> bool:
    """Parallel web_fetch retry scope: single pages/documents, not listings/APIs.

    Unlike the AI fallback this includes binary PDF/office URLs (Parallel
    recovers broken-font PDFs).
    """
    return _is_single_document(target_url, parsed)


def _try_parallel_fallback(
    target_url: str, output_dir: Path, cfg: RunConfig, parsed: ParseResult
) -> Path | None:
    if not getattr(cfg, "parallel_fallback", False):
        return None
    if not _allows_parallel_fallback(target_url, parsed):
        return None
    from convmd.core import failures

    record = failures.get_failure(target_url)
    if record is not None and not record.parallel_retryable:
        logger.info(
            f"Failure category {record.category} for {target_url} is not "
            "Parallel-retryable; skipping fallback."
        )
        return None
    logger.info(f"Trying Parallel web_fetch fallback for {target_url}...")
    try:
        return cast(
            "Path | None",
            _dynamic_call(
                "convmd.core.parallel_fallback", "convert_via_parallel", target_url, output_dir
            ),
        )
    except Exception:
        logger.exception(f"Parallel fallback failed for {target_url}")
        return None


def _result_is_mojibake(path: Path) -> bool:
    from convmd.core import failures
    from convmd.core.utils import body_text

    if not path.is_file():
        return False
    try:
        return failures.is_mojibake(body_text(path.read_text(encoding="utf-8", errors="ignore")))
    except Exception:
        return False


def _ai_or_pdf_fallback(
    target_url: str, output_dir: Path, cfg: RunConfig, *, log_msg: str | None = None
) -> Path | None:
    """Fetch HTML and run LLM extraction; if no HTML, convert a detected PDF body."""
    from convmd.core.http import get_html, pop_detected_pdf
    from convmd.core.llm_extractor import extract_with_llm

    html = get_html(target_url, render_js=getattr(cfg, "render_js", False))
    if html:
        if log_msg:
            logger.info(log_msg)
        return extract_with_llm(
            html, output_dir, url=target_url, schema=getattr(cfg, "schema", None)
        )
    pdf_bytes = pop_detected_pdf(target_url)
    if pdf_bytes is not None:
        return _convert_detected_pdf_bytes(pdf_bytes, target_url, output_dir, cfg)
    return None


def _remove_stub(path: Path | None) -> None:
    """Best-effort removal of a discarded handler output file."""
    if path and path.is_file():
        try:
            path.unlink()
        except OSError:
            pass


def _record_extraction_failure(target_url: str, mojibake: bool) -> None:
    from convmd.core import failures

    if mojibake:
        failures.record_failure(target_url, failures.MOJIBAKE, "extracted body")
    elif failures.get_failure(target_url) is None:
        failures.record_failure(target_url, failures.EMPTY_EXTRACTION, "empty or too small")


def _recover_unusable_result(
    target_url: str,
    output_dir: Path,
    cfg: RunConfig,
    parsed: ParseResult,
    res_path: Path | None,
    *,
    mojibake: bool,
    too_small: bool,
    can_ai_fallback: bool,
) -> Path | None:
    """Fallback chain for an empty/too-small/mojibake result: Parallel, then AI."""
    _record_extraction_failure(target_url, mojibake)
    parallel_path = _try_parallel_fallback(target_url, output_dir, cfg, parsed)
    if parallel_path is not None:
        if res_path != parallel_path:
            _remove_stub(res_path)
        return parallel_path
    if can_ai_fallback and getattr(cfg, "ai_extract", False) and (not res_path or too_small):
        _remove_stub(res_path)
        logger.info(f"Extraction result for {target_url} was empty or too small. Trying AI...")
        # The stub is gone, so never hand back its (now dangling) path.
        return _ai_or_pdf_fallback(target_url, output_dir, cfg)
    return res_path


def _recover_handler_exception(
    target_url: str, output_dir: Path, cfg: RunConfig, parsed: ParseResult, can_ai_fallback: bool
) -> Path | None:
    """Fallback chain when a route handler raised: Parallel, then AI."""
    parallel_path = _try_parallel_fallback(target_url, output_dir, cfg, parsed)
    if parallel_path is not None:
        return parallel_path
    if not can_ai_fallback or not getattr(cfg, "ai_extract", False):
        # Paid AI extraction is explicit opt-in only (--ai-extract).
        return None
    return _ai_or_pdf_fallback(
        target_url,
        output_dir,
        cfg,
        log_msg=f"Retrying {target_url} with AI autonomous extraction...",
    )


def is_single_html_page(target_url: str) -> bool:
    """True when the target is one HTML article, i.e. its own response decides the output."""
    return _allows_ai_fallback(target_url, urlparse(target_url))


def dispatch_url(target_url: str, output_dir: Path, cfg: RunConfig | None = None) -> Path | None:
    """Dispatch a URL to the first matching parser."""
    if cfg is None:
        cfg = RunConfig(target=target_url, output_dir=output_dir)

    from convmd.core import failures

    # A failure left over from an earlier attempt (daemon mode, retries) must not decide
    # which fallbacks this attempt may use.
    failures.pop_failure(target_url)

    parsed = urlparse(target_url)
    can_ai_fallback = _allows_ai_fallback(target_url, parsed)

    # Force AI extract if requested — but skip for binary office/PDF URLs, EDINET,
    # IIIF archives, and multi-file targets where get_html + extract_with_llm is invalid.
    if cfg.ai_extract and can_ai_fallback:
        return _ai_or_pdf_fallback(target_url, output_dir, cfg)

    for predicate, handler in _routes():
        if not predicate(parsed):
            continue
        try:
            res_path = handler(target_url, parsed, output_dir, cfg)
        except Exception:
            logger.exception(f"Handler failed for {target_url}")
            return _recover_handler_exception(target_url, output_dir, cfg, parsed, can_ai_fallback)

        exists = bool(res_path and res_path.exists())
        too_small = exists and _is_too_small(res_path)  # type: ignore[arg-type]
        mojibake = exists and _result_is_mojibake(res_path)  # type: ignore[arg-type]
        if not res_path or too_small or mojibake:
            try:
                return _recover_unusable_result(
                    target_url,
                    output_dir,
                    cfg,
                    parsed,
                    res_path,
                    mojibake=mojibake,
                    too_small=too_small,
                    can_ai_fallback=can_ai_fallback,
                )
            except Exception:
                logger.exception(f"Handler failed for {target_url}")
                return _recover_handler_exception(
                    target_url, output_dir, cfg, parsed, can_ai_fallback
                )
        return res_path
    logger.error(f"No route matched for {target_url}")
    return None
