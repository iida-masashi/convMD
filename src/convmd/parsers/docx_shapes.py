"""Extras the docx engines drop: drawing-canvas / grouped flowcharts, SmartArt, charts."""

from __future__ import annotations

import logging
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

from convmd.parsers import drawingml as dml

logger = logging.getLogger(__name__)


def extract_docx_extras(docx_path: Path) -> str:
    """One section set per ``w:drawing`` (each is its own diagram), numbered 図 1, 図 2..."""
    try:
        with zipfile.ZipFile(docx_path) as z:
            names = set(z.namelist())
            part = "word/document.xml"
            root = dml.fromstring(z.read(part))
            drels = dml.rels(z, part)
            sections: list[str] = []
            for n, drawing in enumerate(dml.descendants(root, "drawing"), 1):
                label = f"図 {n}"
                d = dml.Drawing()
                dml.walk(drawing, dml.Xform(), d)
                shapes = dml.shapes_section(label, d, list_orphans=False)
                if shapes:
                    sections.append(shapes)
                for rid in dml.chart_refs(drawing):
                    p = drels.get(rid, ("", ""))[1]
                    if p in names:
                        md = dml.chart_markdown(dml.fromstring(z.read(p)))
                        if md:
                            sections.append(f"## グラフ: {label}\n\n{md}")
                for rid in dml.smartart_refs(drawing):
                    p = drels.get(rid, ("", ""))[1]
                    if p in names:
                        md = dml.smartart_markdown(dml.fromstring(z.read(p)))
                        if md:
                            sections.append(f"## SmartArt: {label}\n\n{md}")
            return "\n\n".join(sections)
    except (zipfile.BadZipFile, KeyError, ET.ParseError) as e:
        logger.warning(f"Could not read extras from {docx_path.name}: {e}")
        return ""
