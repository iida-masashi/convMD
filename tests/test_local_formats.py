import base64
import json
import urllib.parse
import zipfile
import zlib

from convmd.parsers import local_formats
from convmd.parsers.diagrams import drawio_to_markdown, vsdx_to_markdown
from convmd.parsers.local_formats import convert_local_file, eml_to_markdown, notebook_to_markdown
from convmd.pipeline import process_target

_MODEL = (
    '<mxGraphModel><root><mxCell id="0"/><mxCell id="1" parent="0"/>'
    '<mxCell id="a" value="開始" style="ellipse;whiteSpace=wrap;" vertex="1" parent="1"><mxGeometry x="0" y="0" width="80" height="40" as="geometry"/></mxCell>'
    '<mxCell id="b" value="&lt;b&gt;在庫あり？&lt;/b&gt;" style="rhombus;html=1;" vertex="1" parent="1"><mxGeometry x="0" y="120" width="80" height="80" as="geometry"/></mxCell>'
    '<mxCell id="c" value="出荷" style="rounded=1;" vertex="1" parent="1"><mxGeometry x="0" y="260" width="80" height="40" as="geometry"/></mxCell>'
    '<mxCell id="e1" style="endArrow=classic;" edge="1" parent="1" source="a" target="b"><mxGeometry relative="1" as="geometry"/></mxCell>'
    '<mxCell id="e2" value="はい" style="endArrow=classic;" edge="1" parent="1" source="b" target="c"><mxGeometry relative="1" as="geometry"/></mxCell>'
    '<mxCell id="e3" style="endArrow=classic;" edge="1" parent="1" source="c"><mxGeometry relative="1" as="geometry"/></mxCell>'
    "</root></mxGraphModel>"
)


def _check_flow(md):
    assert "flowchart TD" in md
    assert 'n1(("開始"))' in md
    assert '{"在庫あり？"}' in md
    assert '(["出荷"])' in md
    assert '-->|"はい"|' in md
    assert "n1 --> n2" in md
    assert "接続先を特定できない矢印が 1 本" in md  # e3 has no target


def test_drawio_plain(tmp_path):
    p = tmp_path / "f.drawio"
    p.write_text(f'<mxfile><diagram name="フロー">{_MODEL}</diagram></mxfile>', encoding="utf-8")
    md = drawio_to_markdown(p)
    assert "## 図形（フローチャート）: フロー" in md
    _check_flow(md)


def test_drawio_compressed(tmp_path):
    comp = zlib.compressobj(wbits=-15)
    raw = comp.compress(urllib.parse.quote(_MODEL, safe="").encode()) + comp.flush()
    p = tmp_path / "c.drawio"
    p.write_text(f'<mxfile><diagram name="圧縮">{base64.b64encode(raw).decode()}</diagram></mxfile>', encoding="utf-8")
    _check_flow(drawio_to_markdown(p))


def test_vsdx_connectors_use_connects(tmp_path):
    ns = 'xmlns="http://schemas.microsoft.com/office/visio/2012/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'

    def box(i, text, y):
        return (
            f'<Shape ID="{i}" Type="Shape"><Cell N="PinX" V="2"/><Cell N="PinY" V="{y}"/><Cell N="Width" V="1.5"/><Cell N="Height" V="0.5"/>'
            f"<Text>{text}</Text></Shape>"
        )

    page = (
        f"<PageContents {ns}><Shapes>"
        + box(1, "受付", 6)
        + box(2, "審査", 4)
        + '<Shape ID="3" Type="Shape"><Cell N="BeginX" V="2"/><Cell N="BeginY" V="5.75"/><Cell N="EndX" V="2"/><Cell N="EndY" V="4.25"/><Cell N="EndArrow" V="4"/></Shape>'
        + '</Shapes><Connects><Connect FromSheet="3" FromCell="BeginX" ToSheet="1" ToCell="PinX"/><Connect FromSheet="3" FromCell="EndX" ToSheet="2" ToCell="PinX"/></Connects></PageContents>'
    )
    p = tmp_path / "v.vsdx"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr(
            "visio/pages/pages.xml",
            f'<Pages {ns}><Page ID="0" NameU="業務"><Rel r:id="rId1"/></Page></Pages>',
        )
        z.writestr(
            "visio/pages/_rels/pages.xml.rels",
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="x/page" Target="page1.xml"/></Relationships>',
        )
        z.writestr("visio/pages/page1.xml", page)
    md = vsdx_to_markdown(p)
    assert "## 図形（フローチャート）: 業務" in md
    assert 'n1["受付"]' in md and 'n2["審査"]' in md and "n1 --> n2" in md


def test_eml_headers_body_and_attachments(tmp_path):
    from email.message import EmailMessage

    m = EmailMessage()
    m["Subject"] = "見積の件"
    m["From"] = "a@example.com"
    m["To"] = "b@example.com"
    m.set_content("本文です。")
    m.add_attachment(b"abc", maintype="application", subtype="pdf", filename="見積.pdf")
    p = tmp_path / "a.eml"
    p.write_bytes(bytes(m))
    md = eml_to_markdown(p)
    assert "**件名**: 見積の件" in md and "本文です。" in md
    assert "## 添付ファイル" in md and "見積.pdf" in md and "3 bytes" in md
    assert "=?utf-8?" not in md


def test_notebook_keeps_text_outputs_and_drops_images(tmp_path):
    nb = {
        "cells": [
            {"cell_type": "markdown", "source": ["# 題\n"]},
            {
                "cell_type": "code",
                "source": ["print(1)"],
                "outputs": [
                    {"output_type": "stream", "name": "stdout", "text": ["1\n"]},
                    {"output_type": "display_data", "data": {"image/png": "A" * 3000, "text/plain": ["<Figure>"]}},
                ],
            },
        ],
        "metadata": {},
    }
    p = tmp_path / "a.ipynb"
    p.write_text(json.dumps(nb), encoding="utf-8")
    md = notebook_to_markdown(p)
    assert "# 題" in md and "```python\nprint(1)\n```" in md
    assert "出力:" in md and "\n1\n" in md
    assert "AAAA" not in md and "画像出力は省略" in md


def test_image_uses_gemini_and_marks_ai_mediated(tmp_path, monkeypatch):
    from convmd.core import gemini

    monkeypatch.setattr(gemini, "is_configured", lambda: True)
    monkeypatch.setattr(
        "convmd.core.ocr.transcribe_image_with_gemini",
        lambda path, prompt=None: "```mermaid\nflowchart TD\n  A-->B\n```",
    )
    img = tmp_path / "shot.png"
    img.write_bytes(b"\x89PNG")
    out = convert_local_file(img, tmp_path / "out", ocr=True, ocr_engine="gemini")
    text = out.read_text(encoding="utf-8")
    assert "evidence_type" in text and "ai_mediated" in text
    assert "要検証" in text and "flowchart TD" in text


def test_image_without_api_key_returns_none(tmp_path, monkeypatch):
    from convmd.core import gemini

    monkeypatch.setattr(gemini, "is_configured", lambda: False)
    img = tmp_path / "shot.png"
    img.write_bytes(b"\x89PNG")
    assert convert_local_file(img, tmp_path / "out", ocr=True, ocr_engine="gemini") is None


def test_unhandled_suffix_falls_through(tmp_path):
    f = tmp_path / "a.pdf"
    f.write_bytes(b"%PDF")
    assert convert_local_file(f, tmp_path / "out") is local_formats.NOT_HANDLED


def test_process_target_routes_local_formats(tmp_path):
    p = tmp_path / "n.ipynb"
    p.write_text(json.dumps({"cells": [{"cell_type": "markdown", "source": ["# 題"]}], "metadata": {}}), encoding="utf-8")
    out = process_target(str(p), p, tmp_path / "out")
    assert out is not None and "# 題" in out.read_text(encoding="utf-8")
