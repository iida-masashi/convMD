"""Post-processing pipeline orchestrator: extract → transform → link → summary → dispatch."""

from __future__ import annotations

import hashlib
import json
import logging
import shutil
import time
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING, Callable

from convmd.cli_args import RunConfig
from convmd.constants import Suffix
from convmd.core import cache, gemini
from convmd.core.transform import transform_markdown_with_gemini
from convmd.integrations.notebooklm import upload_to_notebooklm

if TYPE_CHECKING:
    from convmd.core.batch import BatchProgress

logger = logging.getLogger(__name__)


_AUDIO_EXTENSIONS = {".mp3", ".wav", ".m4a", ".mp4", ".flac", ".ogg", ".aac"}


def _copy_markdown_file(target_path: Path, output_dir: Path) -> Path:
    """Copy a local ``.md`` file into ``output_dir`` (no-op when already there)."""
    output_dir.mkdir(parents=True, exist_ok=True)
    dest_path = output_dir / target_path.name
    if target_path.resolve() != dest_path.resolve():
        shutil.copy2(target_path, dest_path)
        logger.info(f"Copied markdown file to {dest_path}")
    return dest_path


def _convert_local_file(
    target_path: Path, output_dir: Path, cfg: RunConfig | None
) -> Path | None:
    """Route an existing local file to the markdown / audio / local-format / office handler."""
    logger.info(f"Processing local file: {target_path}")

    if target_path.suffix.lower() == ".md":
        return _copy_markdown_file(target_path, output_dir)

    if target_path.suffix.lower() in _AUDIO_EXTENSIONS:
        from convmd.parsers.media.audio import convert_audio_file

        return convert_audio_file(
            target_path,
            output_dir,
            source_url=cfg.source_url if cfg else None,
        )

    from convmd.parsers.local_formats import NOT_HANDLED, convert_local_file

    local = convert_local_file(
        target_path,
        output_dir,
        source_url=cfg.source_url if cfg else None,
        ocr=cfg.ocr if cfg else False,
        ocr_engine=getattr(cfg, "ocr_engine", "ndlocr-lite") if cfg else "ndlocr-lite",
        ocr_model=getattr(cfg, "ocr_model", None) if cfg else None,
        ocr_compare=getattr(cfg, "ocr_compare", None),
    )
    if local is not NOT_HANDLED:
        return local

    from convmd.parsers.office import convert_office_file

    return convert_office_file(
        target_path,
        output_dir,
        ai_extract=cfg.ai_extract if cfg else False,
        ocr=cfg.ocr if cfg else False,
        ocr_engine=getattr(cfg, "ocr_engine", "ndlocr-lite") if cfg else "ndlocr-lite",
        ocr_model=getattr(cfg, "ocr_model", None) if cfg else None,
        ocr_compare=getattr(cfg, "ocr_compare", None),
        schema=cfg.schema if cfg else None,
        source_url=cfg.source_url if cfg else None,
        pdf_engine=cfg.pdf_engine if cfg else "auto",
        pages=getattr(cfg, "pages", None) if cfg else None,
    )


# Options that change what a URL converts to; a cached page only stands in for a run with
# the same values.
_OUTPUT_OPTIONS = (
    "bilingual", "ocr", "ai_extract", "schema", "render_js", "origin_line",
    "pdf_engine", "pages", "ocr_compare", "evidence_theme", "evidence_auto",
)  # fmt: skip


def _fingerprint(values: dict[str, object]) -> str:
    return hashlib.sha256(json.dumps(values, sort_keys=True, default=str).encode()).hexdigest()


def _convert_url(target_str: str, output_dir: Path, cfg: RunConfig | None) -> Path | None:
    """Dispatch a URL target, then optionally route the result into the evidence folder."""
    logger.info(f"Analyzing URL: {target_str}")
    from convmd.core import revalidate
    from convmd.routing import dispatch_url, is_single_html_page

    settings = _fingerprint({name: getattr(cfg, name, None) for name in _OUTPUT_OPTIONS})
    revalidates = cfg is not None and not cfg.no_cache and is_single_html_page(target_str)
    if revalidates:
        unchanged = revalidate.unchanged_output(target_str, output_dir, settings)
        if unchanged is not None:
            logger.info(f"Not modified since the last run, keeping {unchanged.name}: {target_str}")
            return unchanged
        revalidate.pop_validators(target_str)

    # Return Path when a real parser produced one; return None when dispatch_url
    # is a mock (preserving test_process_target_url_routes_to_dispatch) or multi-file.
    res = dispatch_url(target_str, output_dir, cfg)
    if isinstance(res, Path) and cfg is not None and (
        getattr(cfg, "evidence_theme", None) or getattr(cfg, "evidence_auto", False)
    ):
        from convmd.core.evidence import route_output_to_evidence

        res = route_output_to_evidence(
            res,
            output_dir,
            target_str,
            theme=getattr(cfg, "evidence_theme", None),
            auto=getattr(cfg, "evidence_auto", False),
        )
    if not isinstance(res, Path):
        return None
    if revalidates:
        revalidate.remember_page(target_str, output_dir, settings, res)
    return res


def process_target(
    target_str: str,
    target_path: Path,
    output_dir: Path,
    cfg: RunConfig | None = None,
) -> Path | None:
    """Process a single target URL or file — preserved as a stable public API for tests."""
    try:
        if target_path.exists() and target_path.is_file():
            return _convert_local_file(target_path, output_dir, cfg)
        return _convert_url(target_str, output_dir, cfg)
    except Exception:
        logger.exception(f"Failed to process target '{target_str}'")
        return None


def _is_pipeline_artifact(name: str) -> bool:
    return (
        name.endswith(Suffix.TRANSFORMED)
        or name.endswith(Suffix.LINKED)
        or name.endswith(Suffix.DIFF)
        or name == Suffix.SUMMARY
    )


def _md_snapshot(output_dir: Path) -> dict[Path, float]:
    return {
        md_file: md_file.stat().st_mtime
        for md_file in output_dir.rglob("*.md")
        if md_file.is_file() and not _is_pipeline_artifact(md_file.name)
    }


def _collect_produced(p: Path | None) -> list[Path]:
    """Files named by a ``process_target`` result (a file, or the .md files under a directory)."""
    produced: list[Path] = []
    if isinstance(p, Path):
        if p.is_dir():
            produced.extend(
                md_file
                for md_file in p.rglob("*.md")
                if md_file.is_file() and not _is_pipeline_artifact(md_file.name)
            )
        else:
            produced.append(p)
    return produced


def _add_snapshot_changes(
    produced: list[Path], before: dict[Path, float], output_dir: Path
) -> None:
    """Append files in ``output_dir`` that are new or modified since ``before``."""
    after = _md_snapshot(output_dir)
    for path, mtime in after.items():
        if (path not in before or mtime != before[path]) and path not in produced:
            produced.append(path)


def _process_single_batch_target(
    target: str, cfg: RunConfig, *, exclusive: bool = True
) -> tuple[str, list[Path], bool]:
    """Process one batch target and return ``(target, produced_files, succeeded)``.

    Parsers that write several files return a directory or None. When this is the only
    target running (``exclusive``), their files are found by comparing the output directory
    before and after. In parallel that would also pick up other targets' files and hide
    failures, so only the paths handed out to this thread count.
    """
    from convmd.core.utils import track_outputs

    before = _md_snapshot(cfg.output_dir) if exclusive else {}
    with track_outputs() as tracked:
        p = process_target(target, Path(target), cfg.output_dir, cfg)
    produced = _collect_produced(p)
    if not produced or (isinstance(p, Path) and p.is_dir()):
        if exclusive:
            _add_snapshot_changes(produced, before, cfg.output_dir)
        else:
            produced.extend(
                f for f in dict.fromkeys(tracked) if f.is_file() and f not in produced
            )

    if not produced:
        logger.warning(f"No output produced for '{target}'; marking as failed.")
        return target, [], False
    return target, produced, True


def _process_batch(
    targets: list[str], cfg: RunConfig, progress: BatchProgress | None = None
) -> tuple[list[Path], list[str]]:
    """Process each target, tracking which ones produced no new output file.

    When ``cfg.workers > 1`` and multiple targets are provided, targets are
    dispatched across a ``ThreadPoolExecutor``.
    """
    from concurrent.futures import ThreadPoolExecutor

    workers = max(1, getattr(cfg, "workers", 4))
    exclusive = workers <= 1 or len(targets) <= 1

    def run(target: str) -> tuple[str, list[Path], bool]:
        outcome = _process_single_batch_target(target, cfg, exclusive=exclusive)
        if progress is not None:
            progress.finished(target, outcome[1])
        return outcome

    if exclusive:
        outcomes = [run(target) for target in targets]
    else:
        with ThreadPoolExecutor(max_workers=workers) as executor:
            outcomes = list(executor.map(run, targets))

    results = list(dict.fromkeys(f for _, produced, _ in outcomes for f in produced))
    return results, [target for target, _, ok in outcomes if not ok]


def _postprocess_outputs(files: list[Path], cfg: RunConfig) -> None:
    """Optional origin-URL line, then the output quality gate (warnings only)."""
    from convmd.core.quality import add_origin_line, check_output

    for path in files:
        if cfg.origin_line:
            add_origin_line(path)
        for problem in check_output(path):
            logger.warning(f"Quality check: {path.name}: {problem}")


def _extract_batch(cfg: RunConfig) -> list[Path]:
    """--input-file / --retry-failed: process a list of targets, record failures."""
    from convmd.core.batch import (
        BatchProgress,
        read_converted,
        read_failed_targets,
        read_targets_file,
        write_failed_targets,
    )

    if cfg.retry_failed and cfg.input_file:
        logger.warning("Both --input-file and --retry-failed given; using --retry-failed.")

    converted: dict[str, list[Path]] = {}
    if cfg.retry_failed:
        targets = read_failed_targets(cfg.output_dir)
        converted = read_converted(cfg.output_dir)
        if converted:
            logger.info(f"Resuming: {len(converted)} targets were already converted.")
    else:
        assert cfg.input_file is not None  # guaranteed by the caller's branch condition
        targets = read_targets_file(cfg.input_file)
    logger.info(f"Batch mode: processing {len(targets)} targets.")
    progress = BatchProgress(cfg.output_dir, targets, converted)
    results, failed = _process_batch([t for t in targets if t not in converted], cfg, progress)
    results = [f for files in converted.values() for f in files] + results
    write_failed_targets(cfg.output_dir, failed)
    if failed:
        logger.warning(
            f"{len(failed)}/{len(targets)} targets failed; see "
            f"{cfg.output_dir / '.convmd_failed.txt'} (rerun with --retry-failed)."
        )
    batch_md = sorted({p for p in results if p.suffix.lower() == ".md"})
    _postprocess_outputs(batch_md, cfg)
    return batch_md


def _process_many(
    items: list[tuple[str, Path]], cfg: RunConfig, workers: int, *, delay: float = 0.0
) -> list[Path]:
    """Run ``process_target`` over (target, path) pairs, in parallel when worthwhile.

    ``delay`` is the minimum number of seconds between the start of two targets.
    """
    from concurrent.futures import ThreadPoolExecutor

    from convmd.core.crawler import StartGate

    gate = StartGate(delay)

    def run(item: tuple[str, Path]) -> Path | None:
        target, path = item
        gate.wait()
        return process_target(target, path, cfg.output_dir, cfg)

    if workers <= 1 or len(items) <= 1:
        outputs = [run(item) for item in items]
    else:
        with ThreadPoolExecutor(max_workers=workers) as executor:
            outputs = list(executor.map(run, items))
    return [p for p in outputs if p]


def _extract_targets(cfg: RunConfig) -> list[Path]:
    """Process a directory, a crawled URL set, or a single target."""
    target_path = Path(cfg.target)
    workers = max(1, getattr(cfg, "workers", 4))

    if target_path.exists() and target_path.is_dir():
        logger.info(f"Detected directory input. Processing files recursively in: {target_path}")
        dir_files = [
            fp
            for fp in target_path.rglob("*")
            if fp.is_file() and not any(part.startswith(".") for part in fp.parts)
        ]
        return _process_many([(str(fp), fp) for fp in dir_files], cfg, workers)

    is_url = not (target_path.exists() and target_path.is_file())
    if is_url and cfg.depth > 0:
        logger.info(
            f"Depth > 0 specified. Crawling URLs from {cfg.target} up to depth {cfg.depth}..."
        )
        from convmd.core.crawler import CrawlPolicy, crawl_urls

        policy = CrawlPolicy(
            limit=cfg.crawl_limit,
            delay=cfg.crawl_delay,
            include=cfg.crawl_include,
            exclude=cfg.crawl_exclude,
            respect_robots=cfg.respect_robots,
        )
        crawled = crawl_urls(cfg.target, cfg.depth, policy)
        return _process_many(
            [(url, Path(url)) for url in crawled], cfg, workers, delay=policy.delay
        )

    return _process_many([(cfg.target, target_path)], cfg, workers)


def extract_phase(cfg: RunConfig, start_time: float) -> list[Path]:
    """Run parsers and return newly generated Markdown files."""
    if cfg.retry_failed or cfg.input_file:
        return _extract_batch(cfg)

    results = _extract_targets(cfg)

    # Backup: scan for newly created files (handles multi-file outputs like crawling)
    new_md_set: set[Path] = {p for p in results if p.suffix.lower() == ".md"}
    for md_file in cfg.output_dir.rglob("*.md"):
        if md_file.is_file() and md_file.stat().st_mtime >= start_time:
            if not _is_pipeline_artifact(md_file.name):
                new_md_set.add(md_file)

    new_md = sorted(new_md_set)
    logger.info(f"Found {len(new_md)} generated markdown files for pipeline processing.")
    _postprocess_outputs(new_md, cfg)
    return new_md


def _map_files(
    func: Callable[[Path], Path | None], files: list[Path], cfg: RunConfig
) -> list[Path]:
    """Apply an AI step to every file in parallel, keeping order; failures keep the input."""
    from concurrent.futures import ThreadPoolExecutor

    workers = max(1, getattr(cfg, "workers", 4))
    if workers <= 1 or len(files) <= 1:
        outputs = [func(f) for f in files]
    else:
        with ThreadPoolExecutor(max_workers=workers) as executor:
            outputs = list(executor.map(func, files))
    return [out if out else f for f, out in zip(files, outputs, strict=True)]


def transform_phase(files: list[Path], cfg: RunConfig) -> list[Path]:
    instruction = cfg.transform
    if not instruction:
        return list(files)
    return _map_files(lambda f: transform_markdown_with_gemini(f, instruction), files, cfg)


def link_phase(files: list[Path], cfg: RunConfig) -> list[Path]:
    if not cfg.auto_link:
        return list(files)
    from convmd.core.transform import apply_obsidian_links

    vault = cfg.obsidian_vault if cfg.normalize_tags else None
    existing_tags: set[str] | None = None
    if vault is not None and len(files) > 1:
        from convmd.integrations.vault_tags import scan_vault_tags

        existing_tags = scan_vault_tags(vault)
    kwargs: dict[str, object] = {
        "vault_path": vault,
        "tag_similarity_cutoff": cfg.tag_similarity_cutoff,
    }
    if existing_tags is not None:
        kwargs["existing_vault_tags"] = existing_tags
    return _map_files(
        lambda f: apply_obsidian_links(f, **kwargs),  # type: ignore[arg-type]
        files,
        cfg,
    )


def summary_phase(files: list[Path], cfg: RunConfig) -> Path | None:
    if not (cfg.summary and files):
        return None
    from convmd.core.transform import generate_executive_summary

    combined = ""
    for md_file in files:
        combined += f"\n\n--- Source: {md_file.name} ---\n\n"
        combined += md_file.read_text(encoding="utf-8")
    return generate_executive_summary(combined, cfg.output_dir)


def embed_phase(files: list[Path], cfg: RunConfig) -> None:
    """Upsert generated markdown files into ChromaDB for semantic search."""
    if cfg.no_cache:
        return  # --no-cache: leave no .chroma_db behind in the output directory
    import os

    if os.environ.get("CONVMD_EMBED") != "1":
        return  # Gemini embeddings are paid-service use: explicit opt-in only
    if not gemini.is_configured():
        return  # no embeddings without a key; don't load chromadb or create its database
    valid_files = [f for f in files if f.exists() and not f.name.endswith(Suffix.DIFF)]
    if not valid_files:
        return

    try:
        from convmd.core.vector_db import ChromaManager
        manager = ChromaManager(cfg.output_dir)
        for path in valid_files:
            try:
                body = path.read_text(encoding="utf-8")
                manager.upsert_document(path, body)
            except OSError as e:
                logger.warning(f"Could not read {path.name} for embedding: {e}")
    except ImportError:
        logger.warning("chromadb not installed. Skipping embedding phase.")
    except Exception as e:
        logger.error(f"Embedding phase failed: {e}")


def _export_to_obsidian_api(files: list[Path]) -> None:
    """Push files to the Obsidian Local REST API when both env vars are set."""
    import os

    obsidian_api_url = os.environ.get("OBSIDIAN_REST_API_URL")
    obsidian_api_key = os.environ.get("OBSIDIAN_REST_API_KEY")

    if obsidian_api_url and obsidian_api_key:
        from convmd.integrations.obsidian_rest import export_to_obsidian_api

        for md_file in files:
            logger.info(f"Exporting to Obsidian via API: {md_file.name}")
            export_to_obsidian_api(md_file, obsidian_api_url, obsidian_api_key, target_folder="Clippings")


def _export_to_notion(files: list[Path]) -> None:
    """Push files to a Notion database when both env vars are set."""
    import os

    notion_api_token = os.environ.get("NOTION_API_TOKEN")
    notion_database_id = os.environ.get("NOTION_DATABASE_ID")

    if notion_api_token and notion_database_id:
        from convmd.integrations.notion import export_to_notion

        for md_file in files:
            logger.info(f"Exporting to Notion: {md_file.name}")
            export_to_notion(md_file, notion_api_token, notion_database_id)


def _export_format(files: list[Path], cfg: RunConfig) -> None:
    """Convert outputs to ``cfg.format`` (non-md); failures are logged, not raised."""
    if cfg.format != "md" and files:
        try:
            from convmd.exporters import export_files

            export_files(cfg.format, files, cfg.output_dir)
        except Exception as e:
            logger.warning(f"Export to {cfg.format} failed: {e}")


def _open_in_obsidian(cfg: RunConfig) -> None:
    """Open the configured vault in Obsidian, or warn when no vault path is given."""
    if cfg.obsidian_vault:
        from convmd.integrations.obsidian import open_in_obsidian

        open_in_obsidian(cfg.obsidian_vault)
    else:
        logger.warning(
            "To use --open-obsidian, please provide the path to your vault with --obsidian-vault."
        )


def dispatch_phase(files: list[Path], summary_path: Path | None, cfg: RunConfig) -> None:
    _export_to_obsidian_api(files)
    _export_to_notion(files)

    if cfg.slack_webhook and summary_path and summary_path.exists():
        from convmd.integrations.slack import send_to_slack

        send_to_slack(cfg.slack_webhook, summary_path.read_text(encoding="utf-8"))

    if cfg.notebooklm:
        for md_file in files:
            upload_to_notebooklm(cfg.notebooklm, md_file)

    _export_format(files, cfg)

    if cfg.open_obsidian:
        _open_in_obsidian(cfg)


def _processing_key(cfg: RunConfig) -> str:
    """Identify the AI steps a file goes through; empty when there are none."""
    if not (cfg.transform or cfg.auto_link):
        return ""
    return _fingerprint({"transform": cfg.transform, "auto_link": cfg.auto_link})


def _needs_processing(cfg: RunConfig, path: Path) -> bool:
    """True if an unchanged file still lacks the AI steps requested by ``cfg``."""
    expected = _processing_key(cfg)
    if not expected:
        return False
    # None: recorded by a version that did not track this; assume it was processed.
    return cache.get_processed_key(cfg.output_dir, str(path)) not in (None, expected)


def record_ai_results(
    sources: list[Path], transformed: list[Path], linked: list[Path], cfg: RunConfig
) -> list[Path]:
    """Remember which files completed the AI steps, and return the files to pass on.

    A file whose AI step failed stays marked and is tried again on the next run. Its
    unprocessed text is passed on the first time only: repeating that on every retry would
    export the same page to Notion etc. again and again.
    """
    key = _processing_key(cfg)
    if not key or cfg.no_cache:
        return linked
    keep: list[Path] = []
    for source, mid, final in zip(sources, transformed, linked, strict=True):
        failed = bool(cfg.transform and mid == source) or bool(cfg.auto_link and final == mid)
        if not failed:
            cache.set_processed_key(cfg.output_dir, str(source), key)
        elif cache.get_processed_key(cfg.output_dir, str(source)) == cache.RETRY:
            logger.warning(f"AI processing of {source.name} failed again; will retry next run.")
            continue
        else:
            logger.warning(f"AI processing of {source.name} failed; will retry next run.")
        keep.append(final)
    return keep


def diff_phase(files: list[Path], cfg: RunConfig) -> list[Path]:
    """Compare each newly-generated Markdown body against the cached previous version.

    For each changed file:
      * always record the new body in the cache
      * if cfg.diff_only is True, write a sibling ``*_diff.md`` containing the unified diff
    Files whose content hash matches the previous version are skipped, unless their AI steps
    failed last time or a different ``--transform`` / ``--auto-link`` is requested now.
    """
    if cfg.no_cache:
        return list(files)

    survivors: list[Path] = []
    for path in files:
        try:
            body = path.read_text(encoding="utf-8")
        except OSError:
            survivors.append(path)
            continue

        prev_hash, prev_body = cache.get_previous(cfg.output_dir, str(path))
        new_hash = cache.hash_text(body)
        if prev_hash == new_hash:
            if _needs_processing(cfg, path):
                cache.set_processed_key(cfg.output_dir, str(path), cache.RETRY)
                survivors.append(path)
                continue
            logger.info(f"No content change for {path.name}; skipping downstream.")
            continue

        if cfg.diff_only and prev_body is not None:
            diff_text = cache.diff(prev_body, body, url=str(path))
            if diff_text:
                diff_path = path.parent / f"{path.stem}{Suffix.DIFF}"
                diff_path.write_text(diff_text + "\n", encoding="utf-8")
                logger.info(f"Wrote diff to {diff_path}")
                survivors.append(diff_path)

        cache.record(
            cfg.output_dir,
            str(path),
            body=body,
            output_path=path,
            etag=None,
            last_modified=None,
            processed_key=cache.PENDING if _processing_key(cfg) else "",
        )
        survivors.append(path)
    return survivors


def _extraction_failed(cfg: RunConfig, files: list[Path]) -> bool:
    """True if the extract phase failed in a way the caller should see as an exit code.

    Batch runs fail if any target is on the failed list. A single URL/file target fails
    if it produced no Markdown. Directory and crawl runs are not judged: they legitimately
    contain inputs that yield nothing.
    """
    if cfg.retry_failed or cfg.input_file:
        from convmd.core.batch import read_failed_targets

        return bool(read_failed_targets(cfg.output_dir))
    target_path = Path(cfg.target)
    if target_path.is_dir() or cfg.depth > 0:
        return False
    if not files:
        logger.error(f"No Markdown was produced for '{cfg.target}'.")
        return True
    return False


def run_once(cfg: RunConfig) -> bool:
    """Run all phases once. Returns False if extraction failed (see ``_extraction_failed``)."""
    start_time = time.time()
    files = extract_phase(cfg, start_time)
    ok = not _extraction_failed(cfg, files)
    files = diff_phase(files, cfg) if not cfg.no_cache else files
    transformed = transform_phase(files, cfg)
    linked = link_phase(transformed, cfg)
    files = record_ai_results(files, transformed, linked, cfg)
    files_with_summary = list(files)
    summary_path = summary_phase(files, cfg)
    if summary_path:
        files_with_summary.append(summary_path)
    embed_phase(files_with_summary, cfg)
    dispatch_phase(files_with_summary, summary_path, cfg)
    return ok


def _describe_target(target: str) -> str:
    if target.startswith("edinet:"):
        return "EDINET"
    if target.startswith(("http://", "https://")):
        return "URL"
    path = Path(target)
    if path.is_dir():
        return "directory"
    if path.is_file():
        return "local file"
    return "unresolved (not an existing path or URL)"


def print_dry_run_plan(cfg: RunConfig) -> None:
    """Print where output would go and what would be processed. Touches no network or disk."""
    print(f"[dry-run] output directory: {cfg.output_dir.resolve()}")
    if cfg.retry_failed or cfg.input_file:
        from convmd.core.batch import read_failed_targets, read_targets_file

        targets = (
            read_failed_targets(cfg.output_dir)
            if cfg.retry_failed
            else read_targets_file(cfg.input_file)  # type: ignore[arg-type]
        )
    else:
        targets = [cfg.target]
    print(f"[dry-run] {len(targets)} target(s):")
    for t in targets:
        print(f"  - {_describe_target(t)}: {t}")
    print("[dry-run] nothing was fetched or written.")


def run_pipeline(cfg: RunConfig) -> bool:
    """Run the pipeline once, or repeatedly when ``cfg.interval > 0``.

    Returns False if a one-shot run's extraction failed; daemon mode always returns True.
    """
    if cfg.dry_run:
        print_dry_run_plan(cfg)
        return True
    if cfg.interval > 0:
        logger.info(f"Starting daemon mode. Running pipeline every {cfg.interval} minutes.")
        try:
            while True:
                run_once(cfg)
                logger.info(f"Sleeping for {cfg.interval} minutes...")
                time.sleep(cfg.interval * 60)
        except KeyboardInterrupt:
            logger.info("Daemon mode stopped by user.")
        return True
    ok = run_once(cfg)
    if cfg.show_cost and not gemini.usage_tracker().is_empty():
        _print_cost_summary()
    return ok


# model: [(effective from, (input, output)), ...] in chronological order
_PRICE_USD_PER_1M_TOKENS: dict[str, list[tuple[date, tuple[float, float]]]] = {
    # prompts <=200k tokens; (4.00, 18.00) above
    "gemini-3.1-pro-preview": [(date.min, (2.00, 12.00))],
    "gemini-3.8-flash": [(date.min, (0.75, 3.75)), (date(2027, 1, 1), (1.50, 7.50))],
}


def _price_for(model: str, day: date) -> tuple[float, float]:
    """USD per 1M (input, output) tokens in force on ``day``; zero for unknown models."""
    price = (0.0, 0.0)
    for effective_from, rates in _PRICE_USD_PER_1M_TOKENS.get(model, []):
        if effective_from <= day:
            price = rates
    return price


def _print_cost_summary() -> None:
    tracker = gemini.usage_tracker()
    total = 0.0
    print("\n[Cost]")
    for model, usage in tracker.by_model.items():
        in_rate, out_rate = _price_for(model, date.today())
        cost = (usage.input_tokens * in_rate + usage.output_tokens * out_rate) / 1_000_000
        total += cost
        print(
            f"  {model}: calls={usage.calls} "
            f"in={usage.input_tokens} out={usage.output_tokens} ≈ ${cost:.4f}"
        )
    if total:
        print(f"  total ≈ ${total:.4f}")
