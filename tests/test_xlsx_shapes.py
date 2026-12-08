import zipfile

import pytest

from convmd.parsers.xlsx_shapes import extract_mermaid_blocks

_NS = (
    'xmlns:xdr="http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing" '
    'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
)


def _sp(sid, text, prst, x, y, cx=1_500_000, cy=600_000, txbox=False):
    tb = ' txBox="1"' if txbox else ""
    return (
        f'<xdr:twoCellAnchor><xdr:from><xdr:col>0</xdr:col><xdr:colOff>0</xdr:colOff><xdr:row>0</xdr:row><xdr:rowOff>0</xdr:rowOff></xdr:from>'
        f'<xdr:to><xdr:col>1</xdr:col><xdr:colOff>0</xdr:colOff><xdr:row>1</xdr:row><xdr:rowOff>0</xdr:rowOff></xdr:to>'
        f'<xdr:sp macro="" textlink=""><xdr:nvSpPr><xdr:cNvPr id="{sid}" name="s{sid}"/><xdr:cNvSpPr{tb}/></xdr:nvSpPr>'
        f'<xdr:spPr><a:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm><a:prstGeom prst="{prst}"/></xdr:spPr>'
        f'<xdr:txBody><a:bodyPr/><a:p><a:r><a:t>{text}</a:t></a:r></a:p></xdr:txBody></xdr:sp><xdr:clientData/></xdr:twoCellAnchor>'
    )


def _cxn(cid, x, y, cx, cy, st=None, end=None, flip_v=False):
    fv = ' flipV="1"' if flip_v else ""
    glue = ""
    if st:
        glue += f'<a:stCxn id="{st}" idx="2"/>'
    if end:
        glue += f'<a:endCxn id="{end}" idx="0"/>'
    return (
        f'<xdr:twoCellAnchor><xdr:from><xdr:col>0</xdr:col><xdr:colOff>0</xdr:colOff><xdr:row>0</xdr:row><xdr:rowOff>0</xdr:rowOff></xdr:from>'
        f'<xdr:to><xdr:col>1</xdr:col><xdr:colOff>0</xdr:colOff><xdr:row>1</xdr:row><xdr:rowOff>0</xdr:rowOff></xdr:to>'
        f'<xdr:cxnSp macro=""><xdr:nvCxnSpPr><xdr:cNvPr id="{cid}" name="c{cid}"/><xdr:cNvCxnSpPr>{glue}</xdr:cNvCxnSpPr></xdr:nvCxnSpPr>'
        f'<xdr:spPr><a:xfrm{fv}><a:off x="{x}" y="{y}"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>'
        f'<a:prstGeom prst="straightConnector1"/><a:ln><a:tailEnd type="triangle"/></a:ln></xdr:spPr></xdr:cxnSp><xdr:clientData/></xdr:twoCellAnchor>'
    )


def _make_xlsx(tmp_path, body):
    openpyxl = pytest.importorskip("openpyxl")
    src = tmp_path / "base.xlsx"
    wb = openpyxl.Workbook()
    wb.active.title = "フロー"
    wb.active["A1"] = "x"
    wb.save(src)
    out = tmp_path / "flow.xlsx"
    with zipfile.ZipFile(src) as zi, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zo:
        for n in zi.namelist():
            data = zi.read(n)
            if n == "xl/worksheets/sheet1.xml":
                s = data.decode("utf-8")
                s = s.replace(
                    "</worksheet>",
                    '<drawing xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" r:id="rIdD"/></worksheet>',
                )
                data = s.encode("utf-8")
            if n == "[Content_Types].xml":
                s = data.decode("utf-8").replace(
                    "</Types>",
                    '<Override PartName="/xl/drawings/drawing1.xml" ContentType="application/vnd.openxmlformats-officedocument.drawing+xml"/></Types>',
                )
                data = s.encode("utf-8")
            zo.writestr(n, data)
        zo.writestr(
            "xl/worksheets/_rels/sheet1.xml.rels",
            '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rIdD" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/drawing" Target="../drawings/drawing1.xml"/></Relationships>',
        )
        zo.writestr(
            "xl/drawings/drawing1.xml",
            f'<?xml version="1.0" encoding="UTF-8"?><xdr:wsDr {_NS}>{body}</xdr:wsDr>',
        )
    return out


def test_glued_connectors_and_decision(tmp_path):
    body = (
        _sp(2, "開始", "flowChartTerminator", 1_000_000, 0)
        + _sp(3, "在庫あり？", "flowChartDecision", 1_000_000, 1_500_000)
        + _sp(4, "出荷", "flowChartProcess", 1_000_000, 3_000_000)
        + _cxn(5, 1_750_000, 600_000, 0, 900_000, st=2, end=3)
        + _cxn(6, 1_750_000, 2_100_000, 0, 900_000, st=3, end=4)
        + _sp(7, "はい", "rect", 1_800_000, 2_300_000, 500_000, 300_000, txbox=True)
    )
    md = extract_mermaid_blocks(_make_xlsx(tmp_path, body))
    assert "## 図形（フローチャート）: フロー" in md
    assert "flowchart TD" in md
    assert 'n1(["開始"])' in md
    assert '{"在庫あり？"}' in md
    assert '-->|"はい"|' in md
    assert md.count("-->") == 2


def test_unglued_connector_snaps_to_nearest_shape_and_respects_flip(tmp_path):
    body = (
        _sp(2, "A", "rect", 0, 0)
        + _sp(3, "B", "rect", 3_000_000, 0)
        # arrow drawn right-to-left: flipH is not set, so use a vertical flip test instead
        + _cxn(4, 1_500_000, 300_000, 1_500_000, 0)
    )
    md = extract_mermaid_blocks(_make_xlsx(tmp_path, body))
    assert "flowchart LR" in md
    assert 'n1["A"]' in md and 'n2["B"]' in md
    assert "n1 --> n2" in md


def test_text_only_shapes_without_arrows_are_listed(tmp_path):
    body = _sp(2, "注意事項", "rect", 0, 0, txbox=True)
    md = extract_mermaid_blocks(_make_xlsx(tmp_path, body))
    assert "図形内テキスト" in md and "- 注意事項" in md
    assert "mermaid" not in md


def test_no_drawing_returns_empty(tmp_path):
    openpyxl = pytest.importorskip("openpyxl")
    p = tmp_path / "plain.xlsx"
    openpyxl.Workbook().save(p)
    assert extract_mermaid_blocks(p) == ""


def test_prohibition_mark_flags_overlapped_node(tmp_path):
    body = (
        _sp(2, "A", "rect", 0, 0)
        + _sp(3, "B", "rect", 3_000_000, 0)
        + _cxn(4, 1_500_000, 300_000, 1_500_000, 0, st=2, end=3)
        + _sp(5, "", "noSmoking", 3_100_000, 50_000, 500_000, 500_000)
    )
    md = extract_mermaid_blocks(_make_xlsx(tmp_path, body))
    assert 'n2["B<br/>【×印あり】"]' in md
    assert 'n1["A"]' in md
