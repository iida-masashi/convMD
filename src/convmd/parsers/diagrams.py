"""draw.io (.drawio) and Visio (.vsdx) diagrams -> Mermaid.

Both formats name their nodes and connectors explicitly, so edges are exact. The
node/edge model and Mermaid rendering are shared with the Office shape extractor
(``drawingml``): connectors with explicit ids become ``Conn(st, end)``; unglued Visio
connectors fall back to the same nearest-shape snapping.
"""

from __future__ import annotations

import base64
import logging
import re
import urllib.parse
import zipfile
import zlib
from pathlib import Path
from xml.etree import ElementTree as ET

from convmd.parsers import drawingml as dml

logger = logging.getLogger(__name__)

_TAG_RE = re.compile(r"<[^>]+>")
_BR_RE = re.compile(r"<\s*(br|/p|/div)\s*/?>", re.IGNORECASE)
_EMU_PER_PX = 9525  # draw.io geometry is in px; Visio is converted from inches below
_EMU_PER_INCH = 914400
_NOWHERE = (float("inf"), float("inf"))  # dangling draw.io edge: must not snap to a shape


def _plain(html_or_text: str) -> str:
    """draw.io labels are often HTML (``html=1``): drop tags, keep line breaks."""
    s = _BR_RE.sub("\n", html_or_text or "")
    s = _TAG_RE.sub("", s)
    s = s.replace("&nbsp;", " ").replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&")
    return "\n".join(line.strip() for line in s.splitlines() if line.strip())


# ---------------------------------------------------------------- draw.io
def _style(style: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for tok in (style or "").split(";"):
        if not tok:
            continue
        k, _, v = tok.partition("=")
        out[k] = v
    return out


def _drawio_prst(st: dict[str, str]) -> str:
    shape = st.get("shape", "")
    if "rhombus" in st or shape == "rhombus":
        return "flowChartDecision"
    if "ellipse" in st or shape == "ellipse":
        return "ellipse"
    if "cylinder" in shape or "datastore" in shape:
        return "can"
    if "terminator" in shape:
        return "flowChartTerminator"
    if st.get("rounded") == "1":
        return "roundRect"
    return "rect"


def _decode_diagram(diagram: ET.Element) -> ET.Element | None:
    """A ``<diagram>`` holds either a plain ``mxGraphModel`` or a compressed payload."""
    model = dml.child(diagram, "mxGraphModel")
    if model is not None:
        return model
    payload = (diagram.text or "").strip()
    if not payload:
        return None
    try:
        raw = zlib.decompress(base64.b64decode(payload), -15)
        parsed: ET.Element | None = dml.fromstring(urllib.parse.unquote(raw.decode("utf-8")))
        return parsed
    except (ValueError, zlib.error, ET.ParseError):
        return None


def _drawio_page(model: ET.Element) -> dml.Drawing:
    d = dml.Drawing()
    cells = dml.descendants(model, "mxCell")
    # <object>/<UserObject> wrap a cell and carry the label + id
    wrapped: dict[int, ET.Element] = {}
    for w in dml.descendants(model, "object") + dml.descendants(model, "UserObject"):
        inner = dml.child(w, "mxCell")
        if inner is not None:
            wrapped[id(inner)] = w

    def cell_id(c: ET.Element) -> str:
        w = wrapped.get(id(c))
        return (w.get("id") if w is not None else c.get("id")) or ""

    def cell_label(c: ET.Element) -> str:
        w = wrapped.get(id(c))
        return _plain((w.get("label") if w is not None else c.get("value")) or "")

    edge_ids = {cell_id(c) for c in cells if c.get("edge") == "1"}
    labels: dict[str, str] = {}
    for c in cells:
        if c.get("vertex") == "1" and c.get("parent") in edge_ids and cell_label(c):
            labels[c.get("parent", "")] = cell_label(c)

    for c in cells:
        cid = cell_id(c)
        st = _style(c.get("style", ""))
        geo = dml.child(c, "mxGeometry")
        if c.get("edge") == "1":
            src, dst = c.get("source"), c.get("target")
            end_none = st.get("endArrow") == "none"
            start_arrow = st.get("startArrow", "none") != "none"
            d.conns.append(
                dml.Conn(
                    src, dst, _NOWHERE, _NOWHERE,
                    head=start_arrow, tail=not end_none,
                    label=cell_label(c) or labels.get(cid, ""),
                )
            )
        elif c.get("vertex") == "1" and c.get("parent") not in edge_ids:
            x = float(geo.get("x", 0)) if geo is not None else 0.0
            y = float(geo.get("y", 0)) if geo is not None else 0.0
            wd = float(geo.get("width", 0)) if geo is not None else 0.0
            h = float(geo.get("height", 0)) if geo is not None else 0.0
            is_tb = "text" in st and "fillColor" not in st and "strokeColor" not in st
            d.shapes.append(
                dml.Shape(
                    cid, cell_label(c), _drawio_prst(st),
                    x * _EMU_PER_PX, y * _EMU_PER_PX, wd * _EMU_PER_PX, h * _EMU_PER_PX,
                    is_textbox=is_tb,
                )
            )
    return d


def drawio_to_markdown(path: Path) -> str:
    try:
        root = dml.fromstring(path.read_bytes())
    except ET.ParseError as e:
        logger.error(f"Invalid draw.io XML in {path.name}: {e}")
        return ""
    diagrams = dml.descendants(root, "diagram") if dml.lname(root) != "diagram" else [root]
    if not diagrams and dml.lname(root) == "mxGraphModel":
        d = _drawio_page(root)
        return dml.shapes_section(path.stem, d, list_orphans=True)
    sections = []
    for i, dg in enumerate(diagrams, 1):
        model = _decode_diagram(dg)
        if model is None:
            continue
        sec = dml.shapes_section(dg.get("name") or f"ページ {i}", _drawio_page(model), list_orphans=True)
        if sec:
            sections.append(sec)
    return "\n\n".join(sections)


# ---------------------------------------------------------------- Visio
def _cells(shape: ET.Element) -> dict[str, str]:
    return {c.get("N", ""): c.get("V", "") for c in shape if dml.lname(c) == "Cell"}


def _f(v: str | None, default: float = 0.0) -> float:
    try:
        return float(v) if v not in (None, "") else default
    except ValueError:
        return default


def _visio_prst(master_name: str) -> str:
    n = master_name.lower()
    if "decision" in n or "判断" in n:
        return "flowChartDecision"
    if "terminator" in n or "start" in n or "end" in n or "開始" in n or "終了" in n:
        return "flowChartTerminator"
    if "database" in n or "データベース" in n or "cylinder" in n:
        return "can"
    return "rect"


def _visio_masters(z: zipfile.ZipFile) -> dict[str, str]:
    names = set(z.namelist())
    if "visio/masters/masters.xml" not in names:
        return {}
    out: dict[str, str] = {}
    for m in dml.descendants(dml.fromstring(z.read("visio/masters/masters.xml")), "Master"):
        out[m.get("ID", "")] = m.get("NameU") or m.get("Name") or ""
    return out


def _visio_page(root: ET.Element, masters: dict[str, str]) -> dml.Drawing:
    d = dml.Drawing()
    connects = dml.descendants(root, "Connect")
    glue: dict[str, dict[str, str]] = {}
    for c in connects:
        side = "st" if c.get("FromCell", "").startswith("Begin") else "end"
        glue.setdefault(c.get("FromSheet", ""), {})[side] = c.get("ToSheet", "")

    def visit(shapes_el: ET.Element, ox: float, oy: float) -> None:
        for sh in shapes_el:
            if dml.lname(sh) != "Shape":
                continue
            cells = _cells(sh)
            sid = sh.get("ID", "")
            text_el = dml.child(sh, "Text")
            text = re.sub(r"\s+", " ", "".join(text_el.itertext())).strip() if text_el is not None else ""
            if "BeginX" in cells and "EndX" in cells:  # connector
                p1 = ((_f(cells.get("BeginX")) + ox) * _EMU_PER_INCH, -(_f(cells.get("BeginY")) + oy) * _EMU_PER_INCH)
                p2 = ((_f(cells.get("EndX")) + ox) * _EMU_PER_INCH, -(_f(cells.get("EndY")) + oy) * _EMU_PER_INCH)
                g = glue.get(sid, {})
                d.conns.append(
                    dml.Conn(
                        g.get("st"), g.get("end"), p1, p2,
                        head=_f(cells.get("BeginArrow")) > 0, tail=_f(cells.get("EndArrow")) > 0,
                        label=text,
                    )
                )
            elif sh.get("Type") == "Group" and (group_shapes := dml.child(sh, "Shapes")) is not None:
                gx = _f(cells.get("PinX")) - _f(cells.get("LocPinX"))
                gy = _f(cells.get("PinY")) - _f(cells.get("LocPinY"))
                visit(group_shapes, ox + gx, oy + gy)
                if text:
                    d.shapes.append(_visio_shape(sid, text, cells, masters.get(sh.get("Master", ""), ""), ox, oy))
            else:
                d.shapes.append(_visio_shape(sid, text, cells, masters.get(sh.get("Master", ""), ""), ox, oy))

    shapes = dml.child(root, "Shapes")
    if shapes is not None:
        visit(shapes, 0.0, 0.0)
    return d


def _visio_shape(sid: str, text: str, cells: dict[str, str], master: str, ox: float, oy: float) -> dml.Shape:
    w = _f(cells.get("Width")) * _EMU_PER_INCH
    h = _f(cells.get("Height")) * _EMU_PER_INCH
    cx = (_f(cells.get("PinX")) + ox) * _EMU_PER_INCH
    cy = -(_f(cells.get("PinY")) + oy) * _EMU_PER_INCH  # Visio's y axis points up
    return dml.Shape(sid, text, _visio_prst(master), cx - w / 2, cy - h / 2, w, h)


def vsdx_to_markdown(path: Path) -> str:
    try:
        with zipfile.ZipFile(path) as z:
            names = set(z.namelist())
            if "visio/pages/pages.xml" not in names:
                return ""
            masters = _visio_masters(z)
            prels = dml.rels(z, "visio/pages/pages.xml")
            sections = []
            pages = dml.descendants(dml.fromstring(z.read("visio/pages/pages.xml")), "Page")
            for i, pg in enumerate(pages, 1):
                rel = dml.child(pg, "Rel")
                target = prels.get(dml.attr_ns(rel, "id") or "", ("", ""))[1] if rel is not None else ""
                if target not in names:
                    continue
                d = _visio_page(dml.fromstring(z.read(target)), masters)
                sec = dml.shapes_section(pg.get("NameU") or pg.get("Name") or f"ページ {i}", d, list_orphans=True)
                if sec:
                    sections.append(sec)
            return "\n\n".join(sections)
    except (zipfile.BadZipFile, KeyError, ET.ParseError) as e:
        logger.error(f"Could not read {path.name}: {e}")
        return ""
