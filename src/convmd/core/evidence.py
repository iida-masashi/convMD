"""Evidence-folder routing: save sources under ``<output>/<主題>/<小主題>/``.

Vault evidence must not scatter into date/batch-named folders; it belongs in a
theme folder (e.g. ``sources/it/ai_governance/``). Two opt-in modes:

- ``--evidence-theme sources/it/ai_governance``: explicit relative subfolder.
- ``--evidence-auto``: infer the theme from the URL and the converted title
  using built-in keyword/domain rules, overridable by a
  ``.convmd-evidence.yaml`` mapping (``keyword: subfolder``) in the output
  directory or the current directory. Unmatched items go to ``sources/misc/``
  rather than the output root, so nothing lands unclassified.

Routing is a post-move in the pipeline: parsers keep writing to the output
root, then the produced file (or per-item directory) is moved into the theme
folder once its title is known. Same-name collisions keep both files via a
numbered suffix, mirroring ``unique_output_path``.
"""

from __future__ import annotations

import logging
import re
import shutil
from pathlib import Path
from urllib.parse import urlparse

logger = logging.getLogger(__name__)

_RULES_FILENAME = ".convmd-evidence.yaml"
_DEFAULT_THEME = "sources/misc"

# Built-in theme rules: (keywords matched against URL+title, subfolder).
# Order matters: specific themes before generic ones.
_BUILTIN_RULES: tuple[tuple[tuple[str, ...], str], ...] = (
    (("edi", "流通bms", "ファイネット", "プラネット", "インフォマート", "zedi", "van事業者"), "sources/edi"),
    (("sap", "s/4hana", "s4hana", "ibp", "signavio", "leanix", "cloud alm"), "sources/sap"),
    (("palantir", "foundry", "aip"), "sources/it/palantir"),
    (("ai coe", "ai-coe", "aiガバナンス", "ai governance", "responsible ai"), "sources/it/ai_governance"),
    (("トークン節約", "token saving", "prompt cache", "プロンプトキャッシュ"), "sources/it/token_saving"),
    (("mcp", "model context protocol", "aiエージェント", "ai agent", "llm"), "sources/it/ai_agents"),
    (("bpo", "アウトソーシング"), "sources/bpo"),
    (("scm", "サプライチェーン", "supply chain", "s&op", "需要予測", "在庫"), "sources/scm"),
    (("高血圧", "糖尿病", "睡眠時無呼吸", "チルゼパチド", "tirzepatide", "健康", "医療"), "sources/health"),
    (("arxiv", "doi", "学術", "論文"), "sources/academic"),
    (("決算", "有価証券報告書", "edinet", "業績", "経営計画"), "sources/company"),
    (("市場", "業界", "産業", "market", "industry"), "sources/industry"),
)

_DOMAIN_RULES: tuple[tuple[str, str], ...] = (
    ("arxiv.org", "sources/academic"),
    ("sap.com", "sources/sap"),
    ("note.com", "sources/misc"),
)


def sanitize_theme(theme: str) -> Path | None:
    """Validate an explicit theme as a safe relative subfolder path."""
    stripped = theme.strip()
    # A leading separator is absolute on POSIX but only "rooted" on Windows, so check both.
    if Path(stripped).is_absolute() or stripped.startswith(("/", "\\")):
        logger.warning(f"--evidence-theme must be relative: {theme!r}; ignoring.")
        return None
    cleaned = theme.strip().strip("/")
    if not cleaned:
        return None
    parts = [p for p in cleaned.split("/") if p not in ("", ".")]
    if not parts or any(p == ".." for p in parts):
        logger.warning(f"Invalid --evidence-theme {theme!r}; ignoring.")
        return None
    safe_parts = [re.sub(r'[\x00-\x1f\\:*?"<>|]', "", p).strip(" .") for p in parts]
    if any(not p for p in safe_parts):
        logger.warning(f"Invalid --evidence-theme {theme!r}; ignoring.")
        return None
    return Path(*safe_parts)


def _load_user_rules(output_dir: Path) -> list[tuple[str, str]]:
    """Load ``keyword: subfolder`` rules from .convmd-evidence.yaml, if present."""
    for candidate in (output_dir / _RULES_FILENAME, Path.cwd() / _RULES_FILENAME):
        if candidate.is_file():
            try:
                import yaml

                data = yaml.safe_load(candidate.read_text(encoding="utf-8"))
            except Exception as e:
                logger.warning(f"Failed to parse {candidate}: {e}")
                return []
            if isinstance(data, dict):
                return [
                    (str(k).lower(), str(v))
                    for k, v in data.items()
                    if sanitize_theme(str(v)) is not None
                ]
            return []
    return []


def infer_theme(url: str, title: str = "", *, output_dir: Path | None = None) -> Path:
    """Infer the evidence subfolder for a URL/title. Never returns the root."""
    haystack = f"{url} {title}".lower()
    if output_dir is not None:
        for keyword, theme in _load_user_rules(output_dir):
            if keyword and keyword in haystack:
                resolved = sanitize_theme(theme)
                if resolved is not None:
                    return resolved
    for keywords, theme in _BUILTIN_RULES:
        if any(k in haystack for k in keywords):
            return Path(theme)
    # Domain rules only win when no keyword rule matches.
    host = (urlparse(url).hostname or "").lower()
    for domain, theme in _DOMAIN_RULES:
        if host == domain or host.endswith("." + domain):
            return Path(theme)
    return Path(_DEFAULT_THEME)


def resolve_evidence_dir(
    output_dir: Path,
    url: str,
    title: str = "",
    *,
    theme: str | None = None,
    auto: bool = False,
) -> Path | None:
    """Return the destination directory, or None when routing is off."""
    if theme:
        sub = sanitize_theme(theme)
        return output_dir / sub if sub is not None else None
    if auto:
        return output_dir / infer_theme(url, title, output_dir=output_dir)
    return None


def _frontmatter_title(path: Path) -> str:
    try:
        head = path.read_text(encoding="utf-8", errors="ignore")[:2000]
    except OSError:
        return ""
    m = re.search(r'^title:\s*"?(.*?)"?\s*$', head, re.MULTILINE)
    return m.group(1) if m else ""


def route_output_to_evidence(
    produced: Path,
    output_dir: Path,
    url: str,
    *,
    theme: str | None = None,
    auto: bool = False,
) -> Path:
    """Move a produced file/dir from the output root into its theme folder.

    No-op when routing is off, the item is not directly under ``output_dir``,
    or it already sits in the destination. Collisions get a numbered suffix.
    """
    if not theme and not auto:
        return produced
    try:
        if produced.parent.resolve() != output_dir.resolve():
            return produced
    except OSError:
        return produced
    title = _frontmatter_title(produced) if produced.is_file() else produced.name
    dest_dir = resolve_evidence_dir(output_dir, url, title, theme=theme, auto=auto)
    if dest_dir is None:
        return produced
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / produced.name
    if dest.resolve() == produced.resolve():
        return produced
    n = 2
    while dest.exists():
        dest = dest_dir / f"{produced.stem}_{n}{produced.suffix}"
        n += 1
    shutil.move(str(produced), str(dest))
    logger.info(f"Evidence routing: {produced.name} -> {dest}")
    return dest
