"""Extract drawing shapes (flowcharts etc.) from .xlsx sheets as Mermaid.

anydoc / MarkItDown only read cell values, so shapes placed on a sheet
(xl/drawings/drawingN.xml: boxes, diamonds, connectors, text boxes) are lost.
This module parses that XML directly and renders nodes and arrows as a Mermaid
``flowchart``.

Edge resolution, in order:
1. ``a:stCxn`` / ``a:endCxn`` ids (connector glued to shapes in Excel) - exact.
2. Otherwise the connector's endpoints are matched to the nearest shape
   (``_SNAP_EMU`` tolerance). Unmatched connectors are counted and reported.

Heuristics (documented in the output when they apply):
- Short text-only boxes (``txBox``) sitting next to an edge are used as edge labels.
- Group transforms are applied (nested groups included); rotation is ignored.
"""

from __future__ import annotations

import logging
import posixpath
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from xml.etree import ElementTree as ET

try:  # zip members are untrusted input; prefer the hardened parser when available
    from defusedxml import ElementTree as SafeET  # type: ignore

    _fromstring = SafeET.fromstring
except ImportError:  # pragma: no cover
    _fromstring = ET.fromstring

logger = logging.getLogger(__name__)

NS = {
    "xdr": "http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing",
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
    "rel": "http://schemas.openxmlformats.org/package/2006/relationships",
    "mc": "http://schemas.openxmlformats.org/markup-compatibility/2006",
}
_REL_DRAWING = "/relationships/drawing"

_SNAP_EMU = 400_000  # ~1.1 cm: how far an unglued connector end may be from a shape
_LABEL_EMU = 900_000  # ~2.5 cm: how far a text box may be from an edge midpoint
_LABEL_MAX_CHARS = 8

_LINE_PRST = re.compile(r"^(line|straightConnector1|(bent|curved)Connector\d)$")
_DECISION = {"flowChartDecision", "diamond"}
_TERMINATOR = {"flowChartTerminator", "flowChartAlternateProcess", "roundRect"}
_ELLIPSE = {"ellipse", "flowChartConnector"}
_DATABASE = {"flowChartMagneticDisk", "can"}
_MARK_PRST = {"noSmoking", "mathMultiply"}  # overlay marks meaning "not used / prohibited"
_MARK_NOTE = "【×印あり】"


@dataclass
class _Shape:
    sid: str
    text: str
    prst: str
    x: float
    y: float
    cx: float
    cy: float
    is_textbox: bool = False
    marked: bool = False
    # filled in by resolve
    key: str = ""


@dataclass
class _Conn:
    st: str | None
    end: str | None
    p1: tuple[float, float]
    p2: tuple[float, float]
    head: bool  # arrowhead at start
    tail: bool  # arrowhead at end
    label: str = ""


@dataclass
class _Drawing:
    shapes: list[_Shape] = field(default_factory=list)
    conns: list[_Conn] = field(default_factory=list)


def _q(tag: str) -> str:
    p, t = tag.split(":")
    return f"{{{NS[p]}}}{t}"


def _text_of(el: ET.Element) -> str:
    paras = []
    for p in el.iterfind(".//" + _q("a:p")):
        paras.append("".join(t.text or "" for t in p.iterfind(".//" + _q("a:t"))))
    return "\n".join(s for s in paras if s.strip()).strip()


def _int(v: str | None, default: int = 0) -> int:
    try:
        return int(v) if v is not None else default
    except ValueError:
        return default


class _Xform:
    """Maps child-space coordinates of nested groups to sheet space."""

    def __init__(self, sx=1.0, sy=1.0, tx=0.0, ty=0.0):
        self.sx, self.sy, self.tx, self.ty = sx, sy, tx, ty

    def pt(self, x: float, y: float) -> tuple[float, float]:
        return x * self.sx + self.tx, y * self.sy + self.ty

    def child(self, xfrm: ET.Element) -> "_Xform":
        off, ext = xfrm.find(_q("a:off")), xfrm.find(_q("a:ext"))
        choff, chext = xfrm.find(_q("a:chOff")), xfrm.find(_q("a:chExt"))
        if off is None or ext is None or choff is None or chext is None:
            return self
        ox, oy = _int(off.get("x")), _int(off.get("y"))
        ex, ey = _int(ext.get("cx")), _int(ext.get("cy"))
        cox, coy = _int(choff.get("x")), _int(choff.get("y"))
        cex, cey = _int(chext.get("cx")) or 1, _int(chext.get("cy")) or 1
        sx, sy = ex / cex, ey / cey
        # child point -> group space -> parent space
        gx = ox + (0 - cox) * sx
        gy = oy + (0 - coy) * sy
        px, py = self.pt(gx, gy)
        return _Xform(sx * self.sx, sy * self.sy, px, py)


def _walk(node: ET.Element, xf: _Xform, out: _Drawing) -> None:
    for el in node:
        tag = el.tag
        if tag == _q("mc:AlternateContent"):
            # prefer Choice (modern shapes); fall back to Fallback
            choice = el.find(_q("mc:Choice"))
            _walk(choice if choice is not None else el, xf, out)
        elif tag in (_q("xdr:twoCellAnchor"), _q("xdr:oneCellAnchor"), _q("xdr:absoluteAnchor")):
            _walk(el, xf, out)
        elif tag == _q("mc:Choice") or tag == _q("mc:Fallback"):
            _walk(el, xf, out)
        elif tag == _q("xdr:grpSp"):
            sp_pr = el.find(_q("xdr:grpSpPr"))
            xfrm = sp_pr.find(_q("a:xfrm")) if sp_pr is not None else None
            _walk(el, xf.child(xfrm) if xfrm is not None else xf, out)
        elif tag == _q("xdr:sp"):
            _add_sp(el, xf, out)
        elif tag == _q("xdr:cxnSp"):
            _add_cxn(el, xf, out)


def _geom(el: ET.Element, xf: _Xform):
    sp_pr = el.find(_q("xdr:spPr"))
    if sp_pr is None:
        return None
    xfrm = sp_pr.find(_q("a:xfrm"))
    if xfrm is None:
        return None
    off, ext = xfrm.find(_q("a:off")), xfrm.find(_q("a:ext"))
    if off is None or ext is None:
        return None
    x1, y1 = xf.pt(_int(off.get("x")), _int(off.get("y")))
    x2, y2 = xf.pt(_int(off.get("x")) + _int(ext.get("cx")), _int(off.get("y")) + _int(ext.get("cy")))
    prst_el = sp_pr.find(_q("a:prstGeom"))
    prst = prst_el.get("prst", "") if prst_el is not None else ""
    flip_h = xfrm.get("flipH") in ("1", "true")
    flip_v = xfrm.get("flipV") in ("1", "true")
    return x1, y1, x2, y2, prst, flip_h, flip_v, sp_pr


def _add_sp(el: ET.Element, xf: _Xform, out: _Drawing) -> None:
    g = _geom(el, xf)
    nv = el.find(_q("xdr:nvSpPr"))
    c = nv.find(_q("xdr:cNvPr")) if nv is not None else None
    if g is None or c is None:
        return
    x1, y1, x2, y2, prst, flip_h, flip_v, sp_pr = g
    if _LINE_PRST.match(prst):
        _append_conn(sp_pr, x1, y1, x2, y2, flip_h, flip_v, out, None, None)
        return
    tx = el.find(_q("xdr:txBody"))
    text = _text_of(tx) if tx is not None else ""
    cnv = nv.find(_q("xdr:cNvSpPr"))
    is_tb = cnv is not None and cnv.get("txBox") in ("1", "true")
    out.shapes.append(
        _Shape(c.get("id", ""), text, prst, x1, y1, x2 - x1, y2 - y1, is_textbox=is_tb)
    )


def _add_cxn(el: ET.Element, xf: _Xform, out: _Drawing) -> None:
    g = _geom(el, xf)
    if g is None:
        return
    x1, y1, x2, y2, _prst, flip_h, flip_v, sp_pr = g
    nv = el.find(_q("xdr:nvCxnSpPr"))
    c_pr = nv.find(_q("xdr:cNvCxnSpPr")) if nv is not None else None
    st = end = None
    if c_pr is not None:
        s, e = c_pr.find(_q("a:stCxn")), c_pr.find(_q("a:endCxn"))
        st = s.get("id") if s is not None else None
        end = e.get("id") if e is not None else None
    _append_conn(sp_pr, x1, y1, x2, y2, flip_h, flip_v, out, st, end)


def _append_conn(sp_pr, x1, y1, x2, y2, flip_h, flip_v, out, st, end) -> None:
    p1 = (x2 if flip_h else x1, y2 if flip_v else y1)
    p2 = (x1 if flip_h else x2, y1 if flip_v else y2)
    ln = sp_pr.find(_q("a:ln"))

    def has_arrow(tag: str) -> bool:
        e = ln.find(_q(tag)) if ln is not None else None
        return e is not None and e.get("type", "none") != "none"

    out.conns.append(_Conn(st, end, p1, p2, has_arrow("a:headEnd"), has_arrow("a:tailEnd")))


def _dist_to_rect(p: tuple[float, float], s: _Shape) -> float:
    dx = max(s.x - p[0], 0, p[0] - (s.x + s.cx))
    dy = max(s.y - p[1], 0, p[1] - (s.y + s.cy))
    return (dx * dx + dy * dy) ** 0.5


def _nearest(p: tuple[float, float], shapes: list[_Shape]) -> _Shape | None:
    best, best_d = None, _SNAP_EMU + 1.0
    for s in shapes:
        d = _dist_to_rect(p, s)
        # when inside several shapes prefer the smallest
        if d < best_d or (d == best_d and best is not None and s.cx * s.cy < best.cx * best.cy):
            best, best_d = s, d
    return best


def _label(text: str) -> str:
    t = text.replace('"', "#quot;").replace("\r", "")
    return t.replace("\n", "<br/>")


def _node_def(key: str, s: _Shape) -> str:
    label = _label(s.text) or "&nbsp;"
    if s.marked:
        label += f"<br/>{_MARK_NOTE}"
    if s.prst in _DECISION:
        return f'{key}{{"{label}"}}'
    if s.prst in _TERMINATOR:
        return f'{key}(["{label}"])'
    if s.prst in _ELLIPSE:
        return f'{key}(("{label}"))'
    if s.prst in _DATABASE:
        return f'{key}[("{label}")]'
    return f'{key}["{label}"]'


def _overlap_ratio(m: _Shape, s: _Shape) -> float:
    """Fraction of mark ``m`` covered by shape ``s``."""
    w = min(m.x + m.cx, s.x + s.cx) - max(m.x, s.x)
    h = min(m.y + m.cy, s.y + s.cy) - max(m.y, s.y)
    area = m.cx * m.cy
    return (w * h) / area if w > 0 and h > 0 and area > 0 else 0.0


def _apply_marks(d: _Drawing, keep: list[_Shape]) -> int:
    """Flag nodes that a prohibition/cross mark overlaps; return marks that hit no node."""
    unplaced = 0
    for m in (s for s in d.shapes if s.prst in _MARK_PRST and not s.text):
        scored = [(_overlap_ratio(m, s), s) for s in keep]
        ratio, hit = max(scored, key=lambda t: t[0], default=(0.0, None))
        if hit is not None and ratio >= 0.3:
            hit.marked = True
        else:
            unplaced += 1
    return unplaced


def _render(d: _Drawing) -> tuple[str | None, list[str], int, int]:
    """Return (mermaid or None, orphan texts, unresolved connectors, unplaced marks)."""
    # text boxes that look like edge labels are pulled out later
    nodes = [s for s in d.shapes if s.text or any(s.sid in (c.st, c.end) for c in d.conns)]
    by_id = {s.sid: s for s in d.shapes}
    unresolved = 0
    edges: list[tuple[_Shape, _Shape, _Conn]] = []
    glue_pool = [s for s in nodes if not s.is_textbox or s.text]
    for c in d.conns:
        a = by_id.get(c.st) if c.st else None
        b = by_id.get(c.end) if c.end else None
        if a is None:
            a = _nearest(c.p1, glue_pool)
        if b is None:
            b = _nearest(c.p2, glue_pool)
        if a is None or b is None or a is b:
            unresolved += 1
            continue
        edges.append((a, b, c))

    if not edges:
        return None, [s.text for s in nodes if s.text], unresolved, 0

    # edge labels from short text boxes near an edge midpoint
    used: set[str] = set()
    for s in nodes:
        if not (s.is_textbox and s.text and len(s.text) <= _LABEL_MAX_CHARS):
            continue
        if any(s.sid in (c.st, c.end) for c in d.conns):
            continue
        cxp, cyp = s.x + s.cx / 2, s.y + s.cy / 2
        best, best_d = None, _LABEL_EMU + 1.0
        for a, b, c in edges:
            mx, my = (c.p1[0] + c.p2[0]) / 2, (c.p1[1] + c.p2[1]) / 2
            dd = ((cxp - mx) ** 2 + (cyp - my) ** 2) ** 0.5
            if dd < best_d and not c.label:
                best, best_d = c, dd
        if best is not None:
            best.label = s.text
            used.add(s.sid)

    linked = {s.sid for a, b, _ in edges for s in (a, b)}
    keep = [s for s in nodes if s.sid in linked]
    orphans = [s.text for s in nodes if s.sid not in linked and s.sid not in used and s.text]

    unplaced = _apply_marks(d, keep)
    for i, s in enumerate(keep):
        s.key = f"n{i + 1}"
    xs = [s.x + s.cx / 2 for s in keep]
    ys = [s.y + s.cy / 2 for s in keep]
    horizontal = (max(xs) - min(xs)) > 1.2 * (max(ys) - min(ys))
    lines = [f"flowchart {'LR' if horizontal else 'TD'}"]
    for s in sorted(keep, key=lambda s: (s.y, s.x)):
        lines.append("    " + _node_def(s.key, s))
    for a, b, c in edges:
        src, dst = (b, a) if (c.head and not c.tail) else (a, b)
        both = c.head and c.tail
        arrow = "<-->" if both else ("-->" if (c.head or c.tail) else "---")
        lab = f'|"{_label(c.label)}"|' if c.label else ""
        lines.append(f"    {src.key} {arrow}{lab} {dst.key}")
    return "\n".join(lines), orphans, unresolved, unplaced


def _rels(z: zipfile.ZipFile, path: str) -> dict[str, tuple[str, str]]:
    """rId -> (type, absolute-in-zip target) for the part at ``path``."""
    d, base = posixpath.split(path)
    rp = posixpath.join(d, "_rels", base + ".rels")
    if rp not in z.namelist():
        return {}
    root = _fromstring(z.read(rp))
    res: dict[str, tuple[str, str]] = {}
    for r in root:
        tgt = r.get("Target", "")
        full = tgt.lstrip("/") if tgt.startswith("/") else posixpath.normpath(posixpath.join(d, tgt))
        res[r.get("Id", "")] = (r.get("Type", ""), full)
    return res


def extract_mermaid_blocks(xlsx_path: Path) -> str:
    """Markdown sections (one per sheet with shapes) or '' when none/unreadable."""
    try:
        with zipfile.ZipFile(xlsx_path) as z:
            names = set(z.namelist())
            if not any(n.startswith("xl/drawings/") and n.endswith(".xml") for n in names):
                return ""
            wb = _fromstring(z.read("xl/workbook.xml"))
            wb_rels = _rels(z, "xl/workbook.xml")
            sections: list[str] = []
            for sh in wb.iterfind(".//" + _q("m:sheet")):
                rid = sh.get(_q("r:id"))
                if rid not in wb_rels:
                    continue
                sheet_path = wb_rels[rid][1]
                for typ, drawing_path in _rels(z, sheet_path).values():
                    if not typ.endswith(_REL_DRAWING) or drawing_path not in names:
                        continue
                    d = _Drawing()
                    _walk(_fromstring(z.read(drawing_path)), _Xform(), d)
                    sections.append(_section(sh.get("name", "?"), d))
            return "\n\n".join(s for s in sections if s)
    except (zipfile.BadZipFile, KeyError, ET.ParseError) as e:
        logger.warning(f"Could not read shapes from {xlsx_path.name}: {e}")
        return ""


def _section(sheet: str, d: _Drawing) -> str:
    if not d.shapes and not d.conns:
        return ""
    mermaid, orphans, unresolved, unplaced = _render(d)
    parts = []
    if mermaid:
        parts.append(f"## 図形（フローチャート）: {sheet}\n\n```mermaid\n{mermaid}\n```")
        if unresolved:
            parts.append(
                f"> [!warning] 接続先を特定できない矢印が {unresolved} 本あり、図から省略しています。原本で確認してください。"
            )
        if unplaced:
            parts.append(f"> [!note] 禁止マーク・×印が {unplaced} 個あります。どの箱にも重なっていないため図には反映していません。原本で確認してください。")
        if orphans:
            parts.append("図中のどの矢印にも接続されない図形テキスト:\n\n" + "\n".join(f"- {t}" for t in orphans))
    elif orphans:
        parts.append(
            f"## 図形内テキスト: {sheet}\n\n" + "\n".join(f"- {t}" for t in orphans)
        )
        if unresolved:
            parts.append(f"> [!warning] 接続先を特定できない矢印が {unresolved} 本あります。")
    return "\n\n".join(parts)
