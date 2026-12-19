"""e-Gov 法令検索 (``laws.e-gov.go.jp/law/<法令ID|法令番号>``) via the 法令API Version 2.

The API returns the law body as a JSON tree (``{"tag", "attr", "children"}``). The shape
was confirmed against the live API for the 労働基準法 (法令ID 322AC0000000049).
"""

from __future__ import annotations

import logging
import re
import urllib.parse
from pathlib import Path

from convmd.core.http import get_json
from convmd.parsers.common import save_markdown

logger = logging.getLogger(__name__)

_API = "https://laws.e-gov.go.jp/api/2/law_data/{}?response_format=json"
_PATH_RE = re.compile(r"^/law/([^/]+)")
_HEADING = {"Part": "##", "Chapter": "##", "Section": "###", "Subsection": "####", "Division": "####"}
_SKIP_TEXT = {"Rt"}  # ruby readings


def _text(node: str | dict) -> str:
    if isinstance(node, str):
        return node
    if node.get("tag") in _SKIP_TEXT:
        return ""
    return "".join(_text(c) for c in node.get("children", []))


def _kids(node: dict, tag: str) -> list[dict]:
    return [c for c in node.get("children", []) if isinstance(c, dict) and c.get("tag") == tag]


def _first_text(node: dict, tag: str) -> str:
    k = _kids(node, tag)
    return _text(k[0]).strip() if k else ""


def _items(node: dict, indent: int, out: list[str]) -> None:
    for it in node.get("children", []):
        if not isinstance(it, dict):
            continue
        tag = it.get("tag", "")
        if tag.startswith(("Item", "Subitem")) and not tag.endswith(("Title", "Sentence")):
            title = _first_text(it, tag + "Title")
            sentence = _first_text(it, tag + "Sentence")
            out.append("  " * indent + f"- {title} {sentence}".rstrip())
            _items(it, indent + 1, out)


def _article(node: dict, out: list[str]) -> None:
    title = _first_text(node, "ArticleTitle")
    caption = _first_text(node, "ArticleCaption")
    out.append(f"#### {title}{'　' + caption if caption else ''}".strip())
    for para in _kids(node, "Paragraph"):
        num = _first_text(para, "ParagraphNum")
        sentence = _first_text(para, "ParagraphSentence")
        out.append(f"{num} {sentence}".strip() if num else sentence)
        _items(para, 0, out)
    out.append("")


def _render(node: dict, out: list[str]) -> None:
    for c in node.get("children", []):
        if not isinstance(c, dict):
            continue
        tag = c.get("tag", "")
        if tag == "Article":
            _article(c, out)
        elif tag in _HEADING:
            out.append(f"{_HEADING[tag]} {_first_text(c, tag + 'Title')}\n")
            _render(c, out)
        elif tag in ("MainProvision", "SupplProvision", "Appendix", "EnactStatement", "Preamble"):
            if tag == "SupplProvision":
                out.append(f"## {_first_text(c, 'SupplProvisionLabel') or '附則'}\n")
            elif tag == "EnactStatement":
                out.append(_text(c).strip() + "\n")
            _render(c, out)
        elif tag == "Subsection" or tag == "Paragraph":
            _render(c, out)


def law_tree_to_markdown(law: dict) -> str:
    body = next((c for c in law.get("children", []) if isinstance(c, dict) and c.get("tag") == "LawBody"), None)
    if body is None:
        return ""
    out: list[str] = []
    num = _first_text(law, "LawNum")
    if num:
        out.append(f"{num}\n")
    _render(body, out)
    return "\n".join(out).strip()


def convert_egov(url: str, output_dir: Path) -> Path | None:
    m = _PATH_RE.match(urllib.parse.urlparse(url).path)
    if not m:
        logger.warning(f"Unsupported e-Gov URL (expected /law/<法令ID または法令番号>): {url}")
        return None
    key = urllib.parse.unquote(m.group(1))
    data = get_json(_API.format(urllib.parse.quote(key, safe="")))
    if not data or "law_full_text" not in data:
        logger.error(f"e-Gov law data not available for {key}")
        return None
    tree = data["law_full_text"]
    if not isinstance(tree, dict):
        logger.error("Unexpected e-Gov law_full_text format (expected a JSON tree)")
        return None
    info, rev = data.get("law_info", {}), data.get("revision_info", {})
    title = rev.get("law_title") or key
    head = [f"- 法令番号: {info.get('law_num', '')}", f"- 法令ID: {info.get('law_id', key)}"]
    if info.get("promulgation_date"):
        head.append(f"- 公布日: {info['promulgation_date']}")
    if rev.get("amendment_enforcement_date"):
        head.append(f"- 現行版の施行日: {rev['amendment_enforcement_date']}")
    if rev.get("amendment_law_title"):
        head.append(f"- 直近の改正: {rev.get('amendment_law_title')}（{rev.get('amendment_law_num', '')}）")
    body = law_tree_to_markdown(tree)
    if not body:
        return None
    src = f"https://laws.e-gov.go.jp/law/{info.get('law_id', key)}"
    return save_markdown(
        title, src, ["egov", "law"], "\n".join(head) + "\n\n" + body, output_dir,
        extra={"evidence_type": "primary_source"},
    )
