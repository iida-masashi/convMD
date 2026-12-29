"""Post-conversion output checks and the optional origin-URL line.

``check_output`` only reports problems (the caller logs them as warnings); it never
changes or deletes the file. ``add_origin_line`` is opt-in (``--origin-line``) because
some publishers (e.g. Quartz) do not render the frontmatter ``source:`` field.
"""

from __future__ import annotations

import re
from pathlib import Path

MAX_OUTPUT_BYTES = 1_000_000
_MIN_BODY_CHARS = 20
_CJK_PROBE_CHARS = 2000
_ORIGIN_PREFIX = "> 原典URL:"
_FRONTMATTER_RE = re.compile(r"\A---\r?\n.*?\r?\n---\r?\n", re.DOTALL)
_SOURCE_RE = re.compile(r'^source:\s*"?(https?://[^"\r\n]+)"?\s*$', re.MULTILINE)


def _split_frontmatter(text: str) -> tuple[str, str]:
    m = _FRONTMATTER_RE.match(text)
    if not m:
        return "", text
    return text[: m.end()], text[m.end() :]


def check_output(path: Path) -> list[str]:
    """Return human-readable problems found in a converted Markdown file (empty if none)."""
    from convmd.parsers.office import _is_garbled  # shared mojibake heuristic

    try:
        data = path.read_bytes()
        text = data.decode("utf-8", errors="replace")
    except OSError:
        return []
    problems: list[str] = []
    _, body = _split_frontmatter(text)
    if len(body.strip()) < _MIN_BODY_CHARS:
        problems.append("body is empty or nearly empty")
    if len(data) > MAX_OUTPUT_BYTES:
        problems.append(f"output is {len(data) / 1_000_000:.1f}MB (over {MAX_OUTPUT_BYTES // 1_000_000}MB)")
    if "�" in body[:_CJK_PROBE_CHARS] or _is_garbled(body):
        problems.append("text looks garbled (replacement characters or broken font mapping)")
    return problems


def add_origin_line(path: Path) -> bool:
    """Insert ``> 原典URL: <source>`` after the frontmatter. Returns True if the file changed.

    Does nothing when the file has no ``https`` ``source:`` in its frontmatter or already
    has the line. Preserves the file's existing line endings.
    """
    try:
        text = path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError):
        return False
    front, body = _split_frontmatter(text)
    m = _SOURCE_RE.search(front)
    if not m or _ORIGIN_PREFIX in body[:500]:
        return False
    nl = "\r\n" if "\r\n" in front else "\n"
    rest = body.lstrip("\r\n")
    new_text = f"{front}{nl}{_ORIGIN_PREFIX} {m.group(1)}{nl}{nl}{rest}"
    path.write_bytes(new_text.encode("utf-8"))
    return True


# ---------------------------------------------------------------- conversion quality score
_TABLE_ROW_RE = re.compile(r"^\s*\|.*\|\s*$")
_SEPARATOR_RE = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")
_SHAPE_PATTERNS = {
    ".xlsx": re.compile(rb"<(?:xdr:)?(?:sp|cxnSp)[ >]"),
    ".xlsm": re.compile(rb"<(?:xdr:)?(?:sp|cxnSp)[ >]"),
    ".pptx": re.compile(rb"<p:cxnSp[ >]"),
    ".docx": re.compile(rb"<wps:wsp[ >]"),
}
_MEDIA_DIRS = ("xl/media/", "ppt/media/", "word/media/")
_MIN_CHARS_PER_PAGE = 80


def _cell_count(row: str) -> int:
    inner = row.strip().strip("|")
    return len(re.split(r"(?<!\\)\|", inner))


def count_broken_tables(md: str) -> int:
    """Tables whose rows disagree on column count, or that have no header separator row."""
    broken = 0
    block: list[str] = []

    def check(rows: list[str]) -> bool:
        if len(rows) < 2:
            return False
        if not any(_SEPARATOR_RE.match(r) for r in rows[:3]):
            return True
        return len({_cell_count(r) for r in rows}) > 1

    for line in md.splitlines() + [""]:
        if _TABLE_ROW_RE.match(line):
            block.append(line)
        else:
            if block and check(block):
                broken += 1
            block = []
    return broken


def _source_findings(source: Path, md: str) -> list[str]:
    import zipfile

    flags: list[str] = []
    suffix = source.suffix.lower()
    try:
        if suffix == ".pdf":
            from pypdf import PdfReader

            reader = PdfReader(str(source))
            pages = len(reader.pages)
            if pages and len(md.strip()) / pages < _MIN_CHARS_PER_PAGE:
                flags.append(f"テキストが極端に少ない（{pages} ページ。スキャンPDFの疑い。OCR を検討）")
        elif suffix in _SHAPE_PATTERNS:
            with zipfile.ZipFile(source) as z:
                names = z.namelist()
                media = [n for n in names if n.startswith(_MEDIA_DIRS)]
                shapes = sum(
                    len(_SHAPE_PATTERNS[suffix].findall(z.read(n)))
                    for n in names
                    if n.endswith(".xml") and any(k in n for k in ("drawings/", "slides/slide", "word/document"))
                )
            if shapes and "```mermaid" not in md:
                flags.append(f"図形・コネクタ {shapes} 個が本文に反映されていません（原本で確認）")
            if media:
                flags.append(f"画像 {len(media)} 点は本文に含まれません")
    except Exception:  # a quality hint must never fail the conversion
        return flags
    return flags


def assess_conversion(md: str, source: Path | None = None) -> tuple[int, list[str]]:
    """Heuristic 0-100 score and human-readable flags for reviewing a conversion.

    Not a correctness guarantee: it only points at files worth a manual look
    (empty body, mojibake, broken tables, shapes/images/scans the text cannot carry).
    """
    from convmd.parsers.office import _is_garbled

    flags: list[str] = []
    score = 100
    if len(md.strip()) < _MIN_BODY_CHARS:
        return 0, ["本文がほぼ空"]
    if "�" in md[:_CJK_PROBE_CHARS] or _is_garbled(md):
        flags.append("文字化けの疑い")
        score -= 50
    broken = count_broken_tables(md)
    if broken:
        flags.append(f"表の崩れの疑い（{broken} 箇所）")
        score -= min(30, 10 * broken)
    if source is not None:
        findings = _source_findings(source, md)
        for f in findings:
            score -= 20 if ("反映されていません" in f or "極端に少ない" in f) else 5
        flags += findings
    return max(0, min(100, score)), flags


_UNREADABLE_RE = re.compile(r"[〓□■�]|\[illegible\]")
_UNREADABLE_RATIO = 0.02
_LOW_AGREEMENT = 0.9


def assess_ocr(
    pages: list[tuple[str, str]], agreement: float | None = None
) -> tuple[int, list[str]]:
    """0-100 review score for OCR output, one ``(label, text)`` per page.

    It sees unread pages, mojibake, unreadable-character marks and disagreement between two
    engines. It cannot see a fluent misreading.
    """
    from convmd.parsers.office import _is_garbled

    if not pages:
        return 0, ["OCR対象がありません"]
    flags: list[str] = []
    unread = [label for label, text in pages if not text.strip()]
    score = round(100 * (len(pages) - len(unread)) / len(pages))
    if unread:
        shown = ", ".join(unread[:10]) + (" ほか" if len(unread) > 10 else "")
        flags.append(f"読み取れないページ {len(unread)}/{len(pages)}（{shown}）")
    body = "".join(text for _, text in pages)
    if body and _is_garbled(body):
        flags.append("文字化けの疑い")
        score -= 30
    marks = sum(len(m) for m in _UNREADABLE_RE.findall(body))
    if body and marks / len(body) >= _UNREADABLE_RATIO:
        flags.append("判読不能の記号が多い")
        score -= 20
    if agreement is not None and agreement < _LOW_AGREEMENT:
        flags.append(f"2つのOCRの一致率が低い（{agreement:.0%}）")
        score -= 20
    return max(0, min(100, score)), flags
