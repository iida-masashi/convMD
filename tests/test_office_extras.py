import zipfile

import pytest

from convmd.parsers import drawingml as dml
from convmd.parsers.docx_shapes import extract_docx_extras
from convmd.parsers.pptx_shapes import extract_pptx_extras
from convmd.parsers.xlsx_shapes import extract_mermaid_blocks


# ------------------------------------------------------------------ pptx
def _pptx_with_flow(tmp_path):
    pptx = pytest.importorskip("pptx")
    from pptx.chart.data import CategoryChartData
    from pptx.enum.chart import XL_CHART_TYPE
    from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
    from pptx.util import Emu

    prs = pptx.Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    a = slide.shapes.add_shape(MSO_SHAPE.FLOWCHART_TERMINATOR, Emu(1_000_000), Emu(500_000), Emu(1_500_000), Emu(600_000))
    a.text_frame.text = "受注"
    b = slide.shapes.add_shape(MSO_SHAPE.FLOWCHART_DECISION, Emu(1_000_000), Emu(2_000_000), Emu(1_500_000), Emu(900_000))
    b.text_frame.text = "在庫あり？"
    c = slide.shapes.add_shape(MSO_SHAPE.FLOWCHART_PROCESS, Emu(1_000_000), Emu(3_500_000), Emu(1_500_000), Emu(600_000))
    c.text_frame.text = "出荷"
    for src, dst in ((a, b), (b, c)):
        cx = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, 0, 0, 0, 0)
        cx.begin_connect(src, 2)
        cx.end_connect(dst, 0)
        ln = cx.line._get_or_add_ln()
        from lxml import etree

        tail = etree.SubElement(ln, "{http://schemas.openxmlformats.org/drawingml/2006/main}tailEnd")
        tail.set("type", "triangle")
    cd = CategoryChartData()
    cd.categories = ["1月", "2月"]
    cd.add_series("売上", (10, 20))
    cd.add_series("原価", (6, 12))
    slide.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Emu(4_000_000), Emu(500_000), Emu(4_000_000), Emu(3_000_000), cd)
    out = tmp_path / "flow.pptx"
    prs.save(out)
    return out


def test_pptx_connectors_become_mermaid_and_chart_becomes_table(tmp_path):
    md = extract_pptx_extras(_pptx_with_flow(tmp_path))
    assert "## 図形（フローチャート）: スライド 1" in md
    assert 'n1(["受注"])' in md and '{"在庫あり？"}' in md
    assert md.count("-->") == 2
    assert "## グラフ: スライド 1（1）" in md
    assert "| 項目 | 売上 | 原価 |" in md
    assert "| 1月 | 10 | 6 |" in md and "| 2月 | 20 | 12 |" in md


def test_pptx_plain_text_slide_adds_nothing(tmp_path):
    pptx = pytest.importorskip("pptx")
    prs = pptx.Presentation()
    s = prs.slides.add_slide(prs.slide_layouts[1])
    s.shapes.title.text = "題"
    p = tmp_path / "plain.pptx"
    prs.save(p)
    assert extract_pptx_extras(p) == ""


def _with_chart_cache(src, dst):
    """openpyxl writes chart references without cached values (Excel always writes them)."""
    import re

    caches = {
        "B1": "<strCache><ptCount val=\"1\"/><pt idx=\"0\"><v>売上</v></pt></strCache>",
        "$B$2:$B$3": "<numCache><ptCount val=\"2\"/><pt idx=\"0\"><v>10</v></pt><pt idx=\"1\"><v>20</v></pt></numCache>",
        "$A$2:$A$3": "<strCache><ptCount val=\"2\"/><pt idx=\"0\"><v>1月</v></pt><pt idx=\"1\"><v>2月</v></pt></strCache>",
    }

    def add(m):
        f = m.group(1)
        for k, v in caches.items():
            if f.endswith(k):
                return m.group(0) + v
        return m.group(0)

    with zipfile.ZipFile(src) as zi, zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zo:
        for n in zi.namelist():
            data = zi.read(n)
            if n.startswith("xl/charts/chart"):
                data = re.sub(r"<f>(.*?)</f>", add, data.decode("utf-8")).encode("utf-8")
            zo.writestr(n, data)
    return dst


# ------------------------------------------------------------------ xlsx
def test_xlsx_chart_comment_hidden_and_merged(tmp_path):
    openpyxl = pytest.importorskip("openpyxl")
    from openpyxl.chart import BarChart, Reference
    from openpyxl.comments import Comment

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "売上"
    ws.append(["月", "売上"])
    ws.append(["1月", 10])
    ws.append(["2月", 20])
    ch = BarChart()
    ch.title = "月次売上"
    ch.add_data(Reference(ws, min_col=2, min_row=1, max_row=3), titles_from_data=True)
    ch.set_categories(Reference(ws, min_col=1, min_row=2, max_row=3))
    ws.add_chart(ch, "D2")
    ws["B2"].comment = Comment("確定値", "経理")
    ws.merge_cells("F1:G1")
    hid = wb.create_sheet("メモ")
    hid.sheet_state = "hidden"
    raw = tmp_path / "raw.xlsx"
    wb.save(raw)
    p = _with_chart_cache(raw, tmp_path / "x.xlsx")

    md = extract_mermaid_blocks(p)
    assert "## グラフ: 売上（1）" in md and "**月次売上**" in md
    assert "| 1月 | 10 |" in md and "| 2月 | 20 |" in md
    assert "## コメント: 売上" in md and "- B2（経理）: 確定値" in md
    assert "結合セル 1 件（F1:G1）" in md
    assert "シート「メモ」: 非表示シート" in md


# ------------------------------------------------------------------ docx
_W = (
    'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
    'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
    'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
    'xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape" '
    'xmlns:wpg="http://schemas.microsoft.com/office/word/2010/wordprocessingGroup"'
)


def _wsp(sid, text, prst, x, y, cx=1_500_000, cy=600_000):
    return (
        f'<wps:wsp><wps:cNvPr id="{sid}" name="s{sid}"/><wps:cNvSpPr/>'
        f'<wps:spPr><a:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm><a:prstGeom prst="{prst}"/></wps:spPr>'
        f'<wps:txbx><w:txbxContent><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:txbxContent></wps:txbx></wps:wsp>'
    )


def _wcxn(cid, x, y, cx, cy, st, end):
    return (
        f'<wps:wsp><wps:cNvPr id="{cid}" name="c{cid}"/><wps:cNvCnPr><a:stCxn id="{st}" idx="2"/><a:endCxn id="{end}" idx="0"/></wps:cNvCnPr>'
        f'<wps:spPr><a:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm><a:prstGeom prst="straightConnector1"/>'
        f'<a:ln><a:tailEnd type="triangle"/></a:ln></wps:spPr></wps:wsp>'
    )


def test_docx_grouped_flowchart(tmp_path):
    group = (
        '<wpg:wgp><wpg:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="3000000" cy="3000000"/>'
        '<a:chOff x="0" y="0"/><a:chExt cx="3000000" cy="3000000"/></a:xfrm></wpg:grpSpPr>'
        + _wsp(2, "申請", "flowChartProcess", 0, 0)
        + _wsp(3, "承認", "flowChartProcess", 0, 1_500_000)
        + _wcxn(4, 750_000, 600_000, 0, 900_000, 2, 3)
        + "</wpg:wgp>"
    )
    body = (
        f'<w:document {_W}><w:body><w:p><w:r><w:drawing><wp:inline>'
        f'<a:graphic><a:graphicData>{group}</a:graphicData></a:graphic></wp:inline></w:drawing></w:r></w:p></w:body></w:document>'
    )
    p = tmp_path / "f.docx"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("word/document.xml", body)
    md = extract_docx_extras(p)
    assert "## 図形（フローチャート）: 図 1" in md
    assert 'n1["申請"]' in md and 'n2["承認"]' in md and "n1 --> n2" in md


def test_docx_without_drawings(tmp_path):
    p = tmp_path / "t.docx"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("word/document.xml", f"<w:document {_W}><w:body><w:p/></w:body></w:document>")
    assert extract_docx_extras(p) == ""


# ------------------------------------------------------------------ SmartArt
def _dgm(layout, nodes, cxns):
    pts = [f'<dgm:pt modelId="D" type="doc"><dgm:prSet loTypeId="{layout}"/></dgm:pt>']
    for i, t in nodes.items():
        pts.append(f'<dgm:pt modelId="{i}"><dgm:t><a:p><a:r><a:t>{t}</a:t></a:r></a:p></dgm:t></dgm:pt>')
    pts.append('<dgm:pt modelId="P1" type="pres"/>')
    cx = "".join(
        f'<dgm:cxn modelId="c{k}" srcId="{s}" destId="{d}" srcOrd="{o}"/>' for k, (s, d, o) in enumerate(cxns)
    )
    return dml.fromstring(
        '<dgm:dataModel xmlns:dgm="http://schemas.openxmlformats.org/drawingml/2006/diagram" '
        'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
        f"<dgm:ptLst>{''.join(pts)}</dgm:ptLst><dgm:cxnLst>{cx}</dgm:cxnLst></dgm:dataModel>"
    )


def test_smartart_hierarchy():
    md = dml.smartart_markdown(
        _dgm("urn:x/layout/hierarchy1", {"1": "社長", "2": "部長", "3": "課長"}, [("D", "1", 0), ("1", "2", 0), ("1", "3", 1)])
    )
    assert "flowchart TD" in md and "s1 --> s2" in md and "s1 --> s3" in md


def test_smartart_process_is_chain_and_plain_list_is_bullets():
    nodes = {"1": "調査", "2": "設計", "3": "実装"}
    chain = dml.smartart_markdown(_dgm("urn:x/layout/process1", nodes, [("D", "1", 0), ("D", "2", 1), ("D", "3", 2)]))
    assert "flowchart LR" in chain and "s1 --> s2" in chain and "s2 --> s3" in chain
    lst = dml.smartart_markdown(_dgm("urn:x/layout/default", nodes, [("D", "1", 0), ("D", "2", 1), ("D", "3", 2)]))
    assert lst.splitlines() == ["- 調査", "- 設計", "- 実装"]
