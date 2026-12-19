"""Shared DrawingML helpers for xlsx / pptx / docx: shapes -> Mermaid, SmartArt, charts.

anydoc / MarkItDown read cell, slide and paragraph text only. Shapes, connectors,
SmartArt and charts are stored as separate XML parts and are lost. This module
parses those parts directly. XML is matched by *local name* so the same walker
handles ``xdr:`` (Excel), ``p:`` (PowerPoint) and ``wps:`` / ``wpg:`` (Word).

Connector resolution, in order:
1. ``a:stCxn`` / ``a:endCxn`` ids (connector glued to shapes in Office) - exact.
2. Otherwise the connector's endpoints snap to the nearest shape (``SNAP_EMU``).
   Unmatched connectors are counted and reported, never guessed.
"""

from __future__ import annotations

import posixpath
import re
import zipfile
from collections.abc import Callable
from dataclasses import dataclass, field
from xml.etree import ElementTree as ET

try:  # zip members are untrusted input; prefer the hardened parser when available
    from defusedxml import ElementTree as _SafeET  # type: ignore

    fromstring = _SafeET.fromstring
except ImportError:  # pragma: no cover
    fromstring = ET.fromstring

SNAP_EMU = 400_000  # ~1.1 cm: how far an unglued connector end may be from a shape
LABEL_EMU = 900_000  # ~2.5 cm: how far a text box may be from an edge midpoint
LABEL_MAX_CHARS = 8
MAX_CHART_ROWS = 200

_LINE_PRST = re.compile(r"^(line|straightConnector1|(bent|curved)Connector\d)$")
_DECISION = {"flowChartDecision", "diamond"}
_TERMINATOR = {"flowChartTerminator", "flowChartAlternateProcess", "roundRect"}
_ELLIPSE = {"ellipse", "flowChartConnector"}
_DATABASE = {"flowChartMagneticDisk", "can"}
_MARK_PRST = {"noSmoking", "mathMultiply"}  # overlay marks meaning "not used / prohibited"
_MARK_NOTE = "【×印あり】"

# Elements that only wrap shapes; their children are walked in the same coordinate space.
_CONTAINERS = {
    "sld", "cSld", "spTree", "wsDr",
    "twoCellAnchor", "oneCellAnchor", "absoluteAnchor",
    "Choice", "drawing", "anchor", "inline", "graphic", "graphicData", "wpc",
}
_GROUPS = {"grpSp", "wgp"}


# ---------------------------------------------------------------- XML helpers
def lname(el: ET.Element) -> str:
    tag = el.tag
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def child(el: ET.Element | None, name: str) -> ET.Element | None:
    if el is None:
        return None
    for c in el:
        if lname(c) == name:
            return c
    return None


def first(el: ET.Element | None, *names: str) -> ET.Element | None:
    """First direct child matching any of ``names`` (Elements are falsy when empty: never use ``or``)."""
    for n in names:
        c = child(el, n)
        if c is not None:
            return c
    return None


def descendants(el: ET.Element, name: str) -> list[ET.Element]:
    return [e for e in el.iter() if lname(e) == name]


def attr_ns(el: ET.Element, local: str) -> str | None:
    """Attribute value by local name, namespaced one first (``r:id`` beats a plain ``id``)."""
    plain = None
    for k, v in el.attrib.items():
        if k.rsplit("}", 1)[-1] == local:
            if k.startswith("{"):
                return v
            plain = v
    return plain


def text_of(el: ET.Element) -> str:
    """Paragraph text (``a:p``/``a:t`` and ``w:p``/``w:t`` alike), joined by newlines."""
    paras = []
    for p in descendants(el, "p"):
        paras.append("".join(t.text or "" for t in descendants(p, "t")))
    return "\n".join(s for s in paras if s.strip()).strip()


def _int(v: str | None, default: int = 0) -> int:
    try:
        return int(v) if v is not None else default
    except ValueError:
        return default


# ---------------------------------------------------------------- package helpers
def rels(z: zipfile.ZipFile, part: str) -> dict[str, tuple[str, str]]:
    """rId -> (relationship type, absolute zip path) for ``part``."""
    d, base = posixpath.split(part)
    rp = posixpath.join(d, "_rels", base + ".rels")
    if rp not in z.namelist():
        return {}
    out: dict[str, tuple[str, str]] = {}
    for r in fromstring(z.read(rp)):
        tgt = r.get("Target", "")
        full = tgt.lstrip("/") if tgt.startswith("/") else posixpath.normpath(posixpath.join(d, tgt))
        out[r.get("Id", "")] = (r.get("Type", ""), full)
    return out


# ---------------------------------------------------------------- shape graph
@dataclass
class Shape:
    sid: str
    text: str
    prst: str
    x: float
    y: float
    cx: float
    cy: float
    is_textbox: bool = False
    marked: bool = False
    key: str = ""


@dataclass
class Conn:
    st: str | None
    end: str | None
    p1: tuple[float, float]
    p2: tuple[float, float]
    head: bool  # arrowhead at start
    tail: bool  # arrowhead at end
    label: str = ""


@dataclass
class Drawing:
    shapes: list[Shape] = field(default_factory=list)
    conns: list[Conn] = field(default_factory=list)


class Xform:
    """Maps child-space coordinates of nested groups to sheet/slide space."""

    def __init__(self, sx: float = 1.0, sy: float = 1.0, tx: float = 0.0, ty: float = 0.0) -> None:
        self.sx, self.sy, self.tx, self.ty = sx, sy, tx, ty

    def pt(self, x: float, y: float) -> tuple[float, float]:
        return x * self.sx + self.tx, y * self.sy + self.ty

    def child(self, xfrm: ET.Element) -> "Xform":
        off, ext = child(xfrm, "off"), child(xfrm, "ext")
        choff, chext = child(xfrm, "chOff"), child(xfrm, "chExt")
        if off is None or ext is None or choff is None or chext is None:
            return self
        ox, oy = _int(off.get("x")), _int(off.get("y"))
        ex, ey = _int(ext.get("cx")), _int(ext.get("cy"))
        cox, coy = _int(choff.get("x")), _int(choff.get("y"))
        cex, cey = _int(chext.get("cx")) or 1, _int(chext.get("cy")) or 1
        sx, sy = ex / cex, ey / cey
        gx, gy = ox + (0 - cox) * sx, oy + (0 - coy) * sy
        px, py = self.pt(gx, gy)
        return Xform(sx * self.sx, sy * self.sy, px, py)


def walk(node: ET.Element, xf: Xform, out: Drawing) -> None:
    """Collect shapes and connectors below ``node`` into ``out``."""
    for el in node:
        name = lname(el)
        if name == "AlternateContent":
            choice = child(el, "Choice")
            walk(choice if choice is not None else el, xf, out)
        elif name in _CONTAINERS:
            walk(el, xf, out)
        elif name in _GROUPS:
            xfrm = child(child(el, "grpSpPr"), "xfrm")
            walk(el, xf.child(xfrm) if xfrm is not None else xf, out)
        elif name in ("sp", "wsp", "cxnSp"):
            _add_shape(el, xf, out)


def _shape_id(c_pr: ET.Element | None, out: Drawing) -> str:
    sid = c_pr.get("id") if c_pr is not None else None
    return sid or f"_auto{len(out.shapes) + len(out.conns)}"


def _has_arrow(ln: ET.Element | None, tag: str) -> bool:
    e = child(ln, tag)
    return e is not None and e.get("type", "none") != "none"


def _make_conn(
    cxn_pr: ET.Element | None,
    xfrm: ET.Element,
    sp_pr: ET.Element | None,
    p_start: tuple[float, float],
    p_end: tuple[float, float],
) -> Conn:
    st = end = None
    if cxn_pr is not None:
        s, e = child(cxn_pr, "stCxn"), child(cxn_pr, "endCxn")
        st = s.get("id") if s is not None else None
        end = e.get("id") if e is not None else None
    (x1, y1), (x2, y2) = p_start, p_end
    flip_h = xfrm.get("flipH") in ("1", "true")
    flip_v = xfrm.get("flipV") in ("1", "true")
    p1 = (x2 if flip_h else x1, y2 if flip_v else y1)
    p2 = (x1 if flip_h else x2, y1 if flip_v else y2)
    ln = child(sp_pr, "ln")
    return Conn(st, end, p1, p2, _has_arrow(ln, "headEnd"), _has_arrow(ln, "tailEnd"))


def _add_shape(el: ET.Element, xf: Xform, out: Drawing) -> None:
    sp_pr = child(el, "spPr")
    xfrm = child(sp_pr, "xfrm")
    off, ext = child(xfrm, "off"), child(xfrm, "ext")
    if xfrm is None or off is None or ext is None:
        return  # position inherited from a layout/placeholder: not part of a drawn diagram
    ox, oy = _int(off.get("x")), _int(off.get("y"))
    ex, ey = _int(ext.get("cx")), _int(ext.get("cy"))
    x1, y1 = xf.pt(ox, oy)
    x2, y2 = xf.pt(ox + ex, oy + ey)
    prst_el = child(sp_pr, "prstGeom")
    prst = prst_el.get("prst", "") if prst_el is not None else ""

    nv = first(el, "nvSpPr", "nvCxnSpPr")
    c_pr = child(nv, "cNvPr") if nv is not None else child(el, "cNvPr")
    sid = _shape_id(c_pr, out)

    cxn_pr = child(nv, "cNvCxnSpPr") if nv is not None else None
    if cxn_pr is None:
        cxn_pr = child(el, "cNvCnPr")  # Word connectors
    is_conn = lname(el) == "cxnSp" or cxn_pr is not None or bool(_LINE_PRST.match(prst))

    if is_conn:
        out.conns.append(_make_conn(cxn_pr, xfrm, sp_pr, (x1, y1), (x2, y2)))
        return

    cnv_sp = child(nv, "cNvSpPr") if nv is not None else child(el, "cNvSpPr")
    is_tb = cnv_sp is not None and cnv_sp.get("txBox") in ("1", "true")
    out.shapes.append(Shape(sid, text_of(el), prst, x1, y1, x2 - x1, y2 - y1, is_textbox=is_tb))


# ---------------------------------------------------------------- Mermaid rendering
def _dist_to_rect(p: tuple[float, float], s: Shape) -> float:
    dx = max(s.x - p[0], 0, p[0] - (s.x + s.cx))
    dy = max(s.y - p[1], 0, p[1] - (s.y + s.cy))
    return float((dx * dx + dy * dy) ** 0.5)


def _nearest(p: tuple[float, float], shapes: list[Shape]) -> Shape | None:
    best, best_d = None, SNAP_EMU + 1.0
    for s in shapes:
        d = _dist_to_rect(p, s)
        if d < best_d or (d == best_d and best is not None and s.cx * s.cy < best.cx * best.cy):
            best, best_d = s, d
    return best


def _label(text: str) -> str:
    t = text.replace('"', "#quot;").replace("\r", "")
    return t.replace("\n", "<br/>")


def _node_def(key: str, s: Shape) -> str:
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


def _overlap_ratio(m: Shape, s: Shape) -> float:
    w = min(m.x + m.cx, s.x + s.cx) - max(m.x, s.x)
    h = min(m.y + m.cy, s.y + s.cy) - max(m.y, s.y)
    area = m.cx * m.cy
    return (w * h) / area if w > 0 and h > 0 and area > 0 else 0.0


def _apply_marks(d: Drawing, keep: list[Shape]) -> int:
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


def _resolve_edges(
    d: Drawing, nodes: list[Shape]
) -> tuple[list[tuple[Shape, Shape, Conn]], int]:
    """Resolve each connector to (source, target, conn); return edges and unresolved count."""
    by_id = {s.sid: s for s in d.shapes}
    unresolved = 0
    edges: list[tuple[Shape, Shape, Conn]] = []
    for c in d.conns:
        a = by_id.get(c.st) if c.st else None
        b = by_id.get(c.end) if c.end else None
        if a is None:
            a = _nearest(c.p1, nodes)
        if b is None:
            b = _nearest(c.p2, nodes)
        if a is None or b is None or a is b:
            unresolved += 1
            continue
        edges.append((a, b, c))
    return edges, unresolved


def _attach_edge_labels(
    d: Drawing, nodes: list[Shape], edges: list[tuple[Shape, Shape, Conn]]
) -> set[str]:
    """Turn short, unconnected text boxes near an edge midpoint into edge labels."""
    used: set[str] = set()
    for s in nodes:
        if not (s.is_textbox and s.text and len(s.text) <= LABEL_MAX_CHARS):
            continue
        if any(s.sid in (c.st, c.end) for c in d.conns):
            continue
        cxp, cyp = s.x + s.cx / 2, s.y + s.cy / 2
        best, best_d = None, LABEL_EMU + 1.0
        for _a, _b, c in edges:
            mx, my = (c.p1[0] + c.p2[0]) / 2, (c.p1[1] + c.p2[1]) / 2
            dd = ((cxp - mx) ** 2 + (cyp - my) ** 2) ** 0.5
            if dd < best_d and not c.label:
                best, best_d = c, dd
        if best is not None:
            best.label = s.text
            used.add(s.sid)
    return used


def _is_horizontal(keep: list[Shape]) -> bool:
    xs = [s.x + s.cx / 2 for s in keep]
    ys = [s.y + s.cy / 2 for s in keep]
    return (max(xs) - min(xs)) > 1.2 * (max(ys) - min(ys))


def _edge_line(a: Shape, b: Shape, c: Conn) -> str:
    src, dst = (b, a) if (c.head and not c.tail) else (a, b)
    both = c.head and c.tail
    arrow = "<-->" if both else ("-->" if (c.head or c.tail) else "---")
    lab = f'|"{_label(c.label)}"|' if c.label else ""
    return f"    {src.key} {arrow}{lab} {dst.key}"


def _candidate_nodes(d: Drawing) -> list[Shape]:
    """Shapes that carry text or are an endpoint of some connector."""
    return [s for s in d.shapes if s.text or any(s.sid in (c.st, c.end) for c in d.conns)]


def _split_linked(
    nodes: list[Shape], edges: list[tuple[Shape, Shape, Conn]], used: set[str]
) -> tuple[list[Shape], list[str]]:
    """Return (nodes that touch an edge, texts of nodes that touch none and are not labels)."""
    linked = {s.sid for a, b, _ in edges for s in (a, b)}
    keep = [s for s in nodes if s.sid in linked]
    orphans = [s.text for s in nodes if s.sid not in linked and s.sid not in used and s.text]
    return keep, orphans


def _mermaid_text(keep: list[Shape], edges: list[tuple[Shape, Shape, Conn]]) -> str:
    for i, s in enumerate(keep):
        s.key = f"n{i + 1}"
    lines = [f"flowchart {'LR' if _is_horizontal(keep) else 'TD'}"]
    for s in sorted(keep, key=lambda s: (s.y, s.x)):
        lines.append("    " + _node_def(s.key, s))
    lines.extend(_edge_line(a, b, c) for a, b, c in edges)
    return "\n".join(lines)


def render(d: Drawing) -> tuple[str | None, list[str], int, int]:
    """Return (mermaid or None, orphan texts, unresolved connectors, unplaced marks)."""
    nodes = _candidate_nodes(d)
    edges, unresolved = _resolve_edges(d, nodes)
    if not edges:
        return None, [s.text for s in nodes if s.text], unresolved, 0

    used = _attach_edge_labels(d, nodes, edges)
    keep, orphans = _split_linked(nodes, edges, used)
    unplaced = _apply_marks(d, keep)
    return _mermaid_text(keep, edges), orphans, unresolved, unplaced


def shapes_section(label: str, d: Drawing, *, list_orphans: bool) -> str:
    """Markdown for one drawing. ``list_orphans`` is off for pptx/docx (engines already
    extract that text); on for xlsx (engines never see shape text)."""
    if not d.shapes and not d.conns:
        return ""
    mermaid, orphans, unresolved, unplaced = render(d)
    parts = []
    if mermaid:
        parts.append(f"## 図形（フローチャート）: {label}\n\n```mermaid\n{mermaid}\n```")
        if unresolved:
            parts.append(
                f"> [!warning] 接続先を特定できない矢印が {unresolved} 本あり、図から省略しています。原本で確認してください。"
            )
        if unplaced:
            parts.append(
                f"> [!note] 禁止マーク・×印が {unplaced} 個あります。どの箱にも重なっていないため図には反映していません。原本で確認してください。"
            )
        if orphans and list_orphans:
            parts.append("図中のどの矢印にも接続されない図形テキスト:\n\n" + "\n".join(f"- {t}" for t in orphans))
    elif orphans and list_orphans:
        parts.append(f"## 図形内テキスト: {label}\n\n" + "\n".join(f"- {t}" for t in orphans))
        if unresolved:
            parts.append(f"> [!warning] 接続先を特定できない矢印が {unresolved} 本あります。")
    return "\n\n".join(parts)


# ---------------------------------------------------------------- charts
_CHART_KINDS = {
    "bar": "棒", "bar3D": "3D棒", "line": "折れ線", "line3D": "3D折れ線", "pie": "円", "pie3D": "3D円",
    "ofPie": "円", "doughnut": "ドーナツ", "area": "面", "area3D": "3D面", "scatter": "散布図",
    "radar": "レーダー", "bubble": "バブル", "stock": "株価", "surface": "サーフェス",
}


def _cache_values(el: ET.Element | None) -> dict[int, str]:
    out: dict[int, str] = {}
    if el is None:
        return out
    for pt in descendants(el, "pt"):
        v = child(pt, "v")
        if v is not None and v.text is not None:
            out[_int(pt.get("idx"))] = v.text.strip()
    return out


def _cell(v: str) -> str:
    return v.replace("|", "\\|").replace("\n", " ")


def chart_markdown(root: ET.Element) -> str:
    """A chart part (``c:chartSpace``) as a title plus a series table; '' if no cached data."""
    chart = child(root, "chart")
    plot = child(chart, "plotArea")
    if plot is None:
        return ""
    title_el = child(chart, "title")
    title = text_of(title_el).replace("\n", " ") if title_el is not None else ""
    kinds = []
    for el in plot:
        n = lname(el)
        if n.endswith("Chart"):
            kinds.append(_CHART_KINDS.get(n[: -len("Chart")], n))
    series = []
    for i, ser in enumerate(descendants(plot, "ser"), 1):
        tx = child(ser, "tx")
        name = next(iter(_cache_values(tx).values()), "") if tx is not None else ""
        cats = _cache_values(first(ser, "cat", "xVal"))
        vals = _cache_values(first(ser, "val", "yVal"))
        series.append((name or f"系列{i}", cats, vals))
    if not series or not any(v for _n, _c, v in series):
        return ""
    cats = next((c for _n, c, _v in series if c), {})
    n_rows = max(max(cats, default=-1), *(max(v, default=-1) for _n, _c, v in series)) + 1
    shown = min(n_rows, MAX_CHART_ROWS)
    head = "| 項目 | " + " | ".join(_cell(n) for n, _c, _v in series) + " |"
    sep = "| --- |" + " --- |" * len(series)
    rows = [
        f"| {_cell(cats.get(i, str(i + 1)))} | " + " | ".join(_cell(v.get(i, "")) for _n, _c, v in series) + " |"
        for i in range(shown)
    ]
    caption = f"**{title or 'グラフ'}**" + (f"（{'・'.join(dict.fromkeys(kinds))}）" if kinds else "")
    more = f"\n\n（先頭 {shown} 行のみ。全 {n_rows} 行）" if n_rows > shown else ""
    return caption + "\n\n" + "\n".join([head, sep, *rows]) + more


def chart_refs(el: ET.Element) -> list[str]:
    """rIds of charts referenced anywhere below ``el`` (``c:chart r:id``)."""
    return [r for e in descendants(el, "chart") if (r := attr_ns(e, "id"))]


# ---------------------------------------------------------------- SmartArt
def smartart_refs(el: ET.Element) -> list[str]:
    """rIds of SmartArt data parts referenced below ``el`` (``dgm:relIds r:dm``)."""
    return [r for e in descendants(el, "relIds") if (r := attr_ns(e, "dm"))]


def _smartart_nodes(root: ET.Element) -> tuple[str | None, str, dict[str, str]]:
    """(doc point id, lower-cased layout type id, node modelId -> text)."""
    texts: dict[str, str] = {}
    doc_id = None
    doc_layout = ""
    for pt in descendants(root, "pt"):
        typ = pt.get("type", "node")
        mid = pt.get("modelId", "")
        if typ == "doc":
            doc_id = mid
            pr = child(pt, "prSet")
            doc_layout = (pr.get("loTypeId", "") if pr is not None else "").lower()
        elif typ == "node":
            t = child(pt, "t")
            texts[mid] = text_of(t).replace("\n", " ") if t is not None else ""
    return doc_id, doc_layout, texts


def _smartart_children(
    root: ET.Element, texts: dict[str, str], doc_id: str
) -> dict[str, list[tuple[int, str]]]:
    """parent id -> ordered (srcOrd, child id) from ``parOf`` connections."""
    children: dict[str, list[tuple[int, str]]] = {}
    for c in descendants(root, "cxn"):
        if c.get("type", "parOf") != "parOf":
            continue
        src, dst = c.get("srcId", ""), c.get("destId", "")
        if dst in texts and (src in texts or src == doc_id):
            children.setdefault(src, []).append((_int(c.get("srcOrd")), dst))
    for k in children:
        children[k].sort()
    return children


def _smartart_tree_lines(
    tops: list[str],
    children: dict[str, list[tuple[int, str]]],
    keys: dict[str, str],
    node: Callable[[str], str],
) -> list[str]:
    lines = ["flowchart TD"]
    seen: set[str] = set()

    def emit(n: str) -> None:
        if n in seen:
            return
        seen.add(n)
        lines.append("    " + node(n))
        for _o, c in children.get(n, []):
            emit(c)
            lines.append(f"    {keys[n]} --> {keys[c]}")

    for top in tops:
        emit(top)
    return lines


def _smartart_chain_lines(
    tops: list[str], keys: dict[str, str], node: Callable[[str], str], doc_layout: str
) -> list[str]:
    lines = ["flowchart LR"] + ["    " + node(t) for t in tops]
    lines += [f"    {keys[p]} --> {keys[q]}" for p, q in zip(tops, tops[1:], strict=False)]
    if "cycle" in doc_layout and len(tops) > 2:
        lines.append(f"    {keys[tops[-1]]} --> {keys[tops[0]]}")
    return lines


def smartart_markdown(root: ET.Element) -> str:
    """SmartArt data model -> Mermaid (hierarchy / process / cycle) or a bullet list."""
    doc_id, doc_layout, texts = _smartart_nodes(root)
    if doc_id is None or not texts:
        return ""
    children = _smartart_children(root, texts, doc_id)
    tops = [n for _o, n in children.get(doc_id, [])]
    if not tops:
        return ""
    keys = {n: f"s{i + 1}" for i, n in enumerate(texts)}

    def node(n: str) -> str:
        return f'{keys[n]}["{_label(texts[n]) or "&nbsp;"}"]'

    lines: list[str]
    if any(children.get(t) for t in tops):
        lines = _smartart_tree_lines(tops, children, keys, node)
    elif any(w in doc_layout for w in ("process", "chevron", "arrow", "cycle", "timeline")):
        lines = _smartart_chain_lines(tops, keys, node, doc_layout)
    else:
        return "\n".join(f"- {texts[t]}" for t in tops if texts[t])
    return "```mermaid\n" + "\n".join(lines) + "\n```"
