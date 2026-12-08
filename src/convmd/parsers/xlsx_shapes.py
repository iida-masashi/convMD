"""Extras the xlsx engines drop: shapes (flowcharts), charts, cell comments, sheet state.

Per sheet, in order: shapes as Mermaid, charts as tables, comments as a list, and a
short note about hidden sheets / merged cells (which Markdown tables cannot express).
"""

from __future__ import annotations

import logging
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

from convmd.parsers import drawingml as dml

logger = logging.getLogger(__name__)

_REL_DRAWING = "/relationships/drawing"
_REL_COMMENTS = "/relationships/comments"
_MAX_MERGED_LISTED = 10


def _comments(root: ET.Element) -> list[str]:
    authors = [dml.text_of(a) or (a.text or "").strip() for a in dml.descendants(root, "author")]
    out = []
    for c in dml.descendants(root, "comment"):
        ref = c.get("ref", "?")
        idx = c.get("authorId")
        author = authors[int(idx)] if idx and idx.isdigit() and int(idx) < len(authors) else ""
        body = "".join(t.text or "" for t in dml.descendants(c, "t")).strip().replace("\n", " ")
        if body:
            out.append(f"- {ref}{f'（{author}）' if author else ''}: {body}")
    return out


def _sheet_sections(z: zipfile.ZipFile, name: str, state: str, sheet_path: str) -> list[str]:
    names = set(z.namelist())
    sheet_rels = dml.rels(z, sheet_path)
    parts: list[str] = []

    for typ, drawing_path in sheet_rels.values():
        if not typ.endswith(_REL_DRAWING) or drawing_path not in names:
            continue
        root = dml.fromstring(z.read(drawing_path))
        d = dml.Drawing()
        dml.walk(root, dml.Xform(), d)
        shapes = dml.shapes_section(name, d, list_orphans=True)
        if shapes:
            parts.append(shapes)
        drels = dml.rels(z, drawing_path)
        for n, rid in enumerate(dml.chart_refs(root), 1):
            target = drels.get(rid, ("", ""))[1]
            if target in names:
                md = dml.chart_markdown(dml.fromstring(z.read(target)))
                if md:
                    parts.append(f"## グラフ: {name}（{n}）\n\n{md}")

    for typ, cpath in sheet_rels.values():
        if typ.endswith(_REL_COMMENTS) and cpath in names:
            lines = _comments(dml.fromstring(z.read(cpath)))
            if lines:
                parts.append(f"## コメント: {name}\n\n" + "\n".join(lines))

    notes = []
    if state in ("hidden", "veryHidden"):
        notes.append("非表示シート")
    merged = [m.get("ref", "") for m in dml.descendants(dml.fromstring(z.read(sheet_path)), "mergeCell")]
    if merged:
        shown = "、".join(merged[:_MAX_MERGED_LISTED])
        extra = f" ほか {len(merged) - _MAX_MERGED_LISTED} 件" if len(merged) > _MAX_MERGED_LISTED else ""
        notes.append(f"結合セル {len(merged)} 件（{shown}{extra}）。表では先頭セルの値だけが入り、他は空欄になる")
    if notes:
        parts.append(f"> [!note] シート「{name}」: " + "。".join(notes))
    return parts


def extract_mermaid_blocks(xlsx_path: Path) -> str:
    """Markdown sections for shapes / charts / comments / sheet notes, or '' if none."""
    try:
        with zipfile.ZipFile(xlsx_path) as z:
            wb = dml.fromstring(z.read("xl/workbook.xml"))
            wb_rels = dml.rels(z, "xl/workbook.xml")
            sections: list[str] = []
            for sh in dml.descendants(wb, "sheet"):
                rid = dml.attr_ns(sh, "id")
                if rid not in wb_rels:
                    continue
                sections.extend(
                    _sheet_sections(z, sh.get("name", "?"), sh.get("state", "visible"), wb_rels[rid][1])
                )
            return "\n\n".join(sections)
    except (zipfile.BadZipFile, KeyError, ET.ParseError) as e:
        logger.warning(f"Could not read extras from {xlsx_path.name}: {e}")
        return ""
