"""arXiv paper (``arxiv.org/abs|pdf/<id>``): metadata from the API, body from the PDF.

The converted body is split into main text and a separate ``## 参考文献`` section, and
figure/table captions are also collected into ``## 図表キャプション`` (the originals stay
in place in the body). Splitting is heuristic: when no reference heading is found the
body is left untouched.
"""

from __future__ import annotations

import logging
import re
import tempfile
import urllib.parse
from pathlib import Path

from convmd.core.http import download_binary, get_html
from convmd.parsers.common import save_markdown
from convmd.parsers.office import _convert_to_markdown_text

logger = logging.getLogger(__name__)

_ID_RE = re.compile(r"^/(?:abs|pdf)/((?:\d{4}\.\d{4,5}|[a-z\-]+(?:\.[A-Z]{2})?/\d{7}))(v\d+)?(?:\.pdf)?/?$")
_REF_HEADING_RE = re.compile(r"^\s{0,3}(?:#{1,6}\s*)?(?:\d+\.?\s*)?(References|REFERENCES|Bibliography|参考文献)\s*$")
_CAPTION_RE = re.compile(r"^\s*(?:\*\*)?((?:Figure|Fig\.|Table|図|表)\s*\d+[.:：]?.*)$")
_ATOM = {"a": "http://www.w3.org/2005/Atom", "x": "http://arxiv.org/schemas/atom"}


def split_references(md: str) -> tuple[str, str]:
    """Return (body, references). Uses the *last* reference heading so a table of contents entry is not mistaken for it."""
    lines = md.splitlines()
    idx = [i for i, ln in enumerate(lines) if _REF_HEADING_RE.match(ln)]
    if not idx:
        return md, ""
    i = idx[-1]
    # a reference list in the first third of the document is almost certainly a false hit
    if i < len(lines) // 3:
        return md, ""
    return "\n".join(lines[:i]).rstrip(), "\n".join(lines[i + 1 :]).strip()


def collect_captions(md: str, limit: int = 200) -> list[str]:
    out: list[str] = []
    for ln in md.splitlines():
        m = _CAPTION_RE.match(ln)
        if m and len(m.group(1)) > 12:
            out.append(m.group(1).strip("* "))
            if len(out) >= limit:
                break
    return out


def _metadata(arxiv_id: str) -> dict:
    from xml.etree import ElementTree as ET

    from convmd.parsers import drawingml as dml

    xml = get_html(f"https://export.arxiv.org/api/query?id_list={urllib.parse.quote(arxiv_id)}")
    if not xml:
        return {}
    try:
        root = dml.fromstring(xml.encode("utf-8") if isinstance(xml, str) else xml)
    except ET.ParseError:
        return {}
    entry = dml.child(root, "entry")
    if entry is None:
        return {}

    def txt(name: str) -> str:
        e = dml.child(entry, name)
        return re.sub(r"\s+", " ", e.text or "").strip() if e is not None else ""

    return {
        "title": txt("title"),
        "abstract": txt("summary"),
        "published": txt("published")[:10],
        "authors": [txt_a for a in dml.descendants(entry, "author") if (txt_a := ((n.text if (n := dml.child(a, "name")) is not None else "") or "").strip())],
        "categories": [c.get("term", "") for c in dml.descendants(entry, "category")],
    }


def convert_arxiv(url: str, output_dir: Path) -> Path | None:
    p = urllib.parse.urlparse(url)
    m = _ID_RE.match(p.path)
    if not m:
        logger.warning(f"Unsupported arXiv URL: {url}")
        return None
    arxiv_id = m.group(1)
    abs_url = f"https://arxiv.org/abs/{arxiv_id}{m.group(2) or ''}"
    meta = _metadata(arxiv_id)
    with tempfile.TemporaryDirectory() as td:
        pdf = Path(td) / f"{arxiv_id.replace('/', '_')}.pdf"
        if not download_binary(f"https://arxiv.org/pdf/{arxiv_id}{m.group(2) or ''}", pdf):
            logger.error(f"Could not download the arXiv PDF for {arxiv_id}")
            return None
        text = _convert_to_markdown_text(pdf)
    if not text:
        return None

    body, refs = split_references(text)
    captions = collect_captions(body)
    title = meta.get("title") or f"arXiv:{arxiv_id}"
    parts: list[str] = []
    info = [f"- arXiv: [{arxiv_id}]({abs_url})"]
    if meta.get("authors"):
        info.append("- 著者: " + ", ".join(meta["authors"]))
    if meta.get("categories"):
        info.append("- 分類: " + ", ".join(meta["categories"]))
    parts.append("\n".join(info))
    if meta.get("abstract"):
        parts.append("## Abstract\n\n" + meta["abstract"])
    parts.append("## 本文\n\n" + body)
    if captions:
        parts.append("## 図表キャプション\n\n" + "\n".join(f"- {c}" for c in captions))
    if refs:
        parts.append("## 参考文献\n\n" + refs)
    return save_markdown(
        title, abs_url, ["arxiv", "paper"], "\n\n".join(parts), output_dir,
        author=", ".join(meta.get("authors", [])[:3]) or None, published_at=meta.get("published") or None,
    )
