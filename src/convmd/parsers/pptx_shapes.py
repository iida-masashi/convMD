"""Extras the pptx engines drop: connector flowcharts, SmartArt, charts (per slide)."""

from __future__ import annotations

import logging
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

from convmd.parsers import drawingml as dml

logger = logging.getLogger(__name__)

_REL_SLIDE = "/relationships/slide"


def extract_pptx_extras(pptx_path: Path) -> str:
    try:
        with zipfile.ZipFile(pptx_path) as z:
            names = set(z.namelist())
            pres = dml.fromstring(z.read("ppt/presentation.xml"))
            prels = dml.rels(z, "ppt/presentation.xml")
            sections: list[str] = []
            slide_no = 0
            for sld in dml.descendants(pres, "sldId"):
                rid = dml.attr_ns(sld, "id")
                target = prels.get(rid or "", ("", ""))[1]
                if not target or target not in names:
                    continue
                slide_no += 1
                root = dml.fromstring(z.read(target))
                label = f"スライド {slide_no}"
                d = dml.Drawing()
                dml.walk(root, dml.Xform(), d)
                shapes = dml.shapes_section(label, d, list_orphans=False)
                if shapes:
                    sections.append(shapes)
                srels = dml.rels(z, target)
                for n, rid2 in enumerate(dml.chart_refs(root), 1):
                    p = srels.get(rid2, ("", ""))[1]
                    if p in names:
                        md = dml.chart_markdown(dml.fromstring(z.read(p)))
                        if md:
                            sections.append(f"## グラフ: {label}（{n}）\n\n{md}")
                for n, rid2 in enumerate(dml.smartart_refs(root), 1):
                    p = srels.get(rid2, ("", ""))[1]
                    if p in names:
                        md = dml.smartart_markdown(dml.fromstring(z.read(p)))
                        if md:
                            sections.append(f"## SmartArt: {label}（{n}）\n\n{md}")
            return "\n\n".join(sections)
    except (zipfile.BadZipFile, KeyError, ET.ParseError) as e:
        logger.warning(f"Could not read extras from {pptx_path.name}: {e}")
        return ""
