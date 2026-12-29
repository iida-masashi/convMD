"""Cross-check two OCR readings of the same pages and list where they disagree.

Agreement says nothing about which engine is right, and two engines can share a mistake.
It only tells a reader where to look at the original image first.
"""

from __future__ import annotations

import difflib
import logging
import unicodedata

logger = logging.getLogger(__name__)

_CONTEXT = 8
_MAX_DIFFS_PER_PAGE = 20
_MAX_EXCERPT = 60


def compare_engine(ocr: bool, ocr_engine: str, ocr_compare: str | None) -> str | None:
    """The second engine to run, or None (with a warning when the request cannot apply)."""
    if not ocr_compare:
        return None
    if not ocr:
        logger.warning("--ocr-compare needs --ocr; ignoring it")
        return None
    if ocr_compare == ocr_engine:
        logger.warning("--ocr-compare is the same engine as --ocr-engine; ignoring it")
        return None
    if ocr_compare == "gemini":
        from convmd.core import gemini

        if not gemini.is_configured():
            logger.warning("Gemini API key is not configured; skipping --ocr-compare")
            return None
    return ocr_compare


def _excerpt(text: str) -> str:
    text = text.replace("`", "")
    return text if len(text) <= _MAX_EXCERPT else text[:_MAX_EXCERPT] + "…"


def _normalize(text: str) -> str:
    """Width and line breaks differ between engines without being reading errors."""
    return "".join(unicodedata.normalize("NFKC", text).split())


def differences(first: str, second: str) -> tuple[int, int, list[tuple[str, str]]]:
    """``(matching characters, characters in both, [(first excerpt, second excerpt)])``."""
    a, b = _normalize(first), _normalize(second)
    matcher = difflib.SequenceMatcher(None, a, b, autojunk=False)
    matched = sum(block.size for block in matcher.get_matching_blocks())
    excerpts = [
        (
            a[max(0, i1 - _CONTEXT) : i2 + _CONTEXT],
            b[max(0, j1 - _CONTEXT) : j2 + _CONTEXT],
        )
        for tag, i1, i2, j1, j2 in matcher.get_opcodes()
        if tag != "equal"
    ]
    return matched, len(a) + len(b), excerpts


def compare_report(
    pages: list[tuple[str, str, str]], first_engine: str, second_engine: str
) -> tuple[str, float | None]:
    """Markdown section for ``[(label, first text, second text)]`` and the agreement (0-1).

    Pages the second engine could not read are listed and left out of the agreement, which
    is None when it read nothing at all.
    """
    matched = total = 0
    blocks = [
        "## OCR突き合わせ",
        f"本文は {first_engine} の結果です。{second_engine} と食い違う箇所を示します"
        "（空白・改行・全角半角の違いは除く）。どちらが正しいかは原画像で確認してください。",
    ]
    for label, first, second in pages:
        if not second.strip():
            blocks.append(f"### {label}\n\n{second_engine} では読み取れませんでした。")
            continue
        page_matched, page_total, excerpts = differences(first, second)
        matched += page_matched
        total += page_total
        if not excerpts:
            continue
        lines = [
            f"- {first_engine}: `{_excerpt(a)}` ／ {second_engine}: `{_excerpt(b)}`"
            for a, b in excerpts[:_MAX_DIFFS_PER_PAGE]
        ]
        if len(excerpts) > _MAX_DIFFS_PER_PAGE:
            lines.append(f"- ほか {len(excerpts) - _MAX_DIFFS_PER_PAGE} 箇所")
        blocks.append(f"### {label}\n\n" + "\n".join(lines))
    agreement = 2 * matched / total if total else None
    if agreement is not None:
        blocks.insert(2, f"一致率: {agreement:.0%}")
    return "\n\n".join(blocks) + "\n", agreement
