"""Characterization tests pinning smartart_markdown / _add_shape output before refactoring."""

from __future__ import annotations

from convmd.parsers import drawingml as dml

_NS = (
    'xmlns:dgm="http://schemas.openxmlformats.org/drawingml/2006/diagram" '
    'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
)


def _model(doc: str, nodes: dict[str, str], cxns: list[tuple[str, str, int, str]]) -> object:
    pts = [doc]
    for i, t in nodes.items():
        pts.append(
            f'<dgm:pt modelId="{i}"><dgm:t><a:p><a:r><a:t>{t}</a:t></a:r></a:p></dgm:t></dgm:pt>'
        )
    cx = "".join(
        f'<dgm:cxn modelId="c{k}" type="{ty}" srcId="{s}" destId="{d}" srcOrd="{o}"/>'
        for k, (s, d, o, ty) in enumerate(cxns)
    )
    return dml.fromstring(
        f"<dgm:dataModel {_NS}><dgm:ptLst>{''.join(pts)}</dgm:ptLst>"
        f"<dgm:cxnLst>{cx}</dgm:cxnLst></dgm:dataModel>"
    )


def _doc(layout: str) -> str:
    return f'<dgm:pt modelId="D" type="doc"><dgm:prSet loTypeId="{layout}"/></dgm:pt>'


def test_cycle_closes_loop() -> None:
    m = _model(
        _doc("urn:x/layout/Cycle1"),
        {"1": "A", "2": "B", "3": "C"},
        [("D", "1", 0, "parOf"), ("D", "2", 1, "parOf"), ("D", "3", 2, "parOf")],
    )
    assert dml.smartart_markdown(m) == (  # type: ignore[arg-type]
        '```mermaid\nflowchart LR\n    s1["A"]\n    s2["B"]\n    s3["C"]\n'
        "    s1 --> s2\n    s2 --> s3\n    s3 --> s1\n```"
    )


def test_cycle_of_two_does_not_close() -> None:
    m = _model(
        _doc("cycle"), {"1": "A", "2": "B"}, [("D", "1", 0, "parOf"), ("D", "2", 1, "parOf")]
    )
    assert dml.smartart_markdown(m) == (  # type: ignore[arg-type]
        '```mermaid\nflowchart LR\n    s1["A"]\n    s2["B"]\n    s1 --> s2\n```'
    )


def test_no_doc_or_no_nodes_or_no_tops_is_empty() -> None:
    no_doc = _model('<dgm:pt modelId="D" type="pres"/>', {"1": "A"}, [("D", "1", 0, "parOf")])
    assert dml.smartart_markdown(no_doc) == ""  # type: ignore[arg-type]
    no_nodes = _model(_doc("x"), {}, [])
    assert dml.smartart_markdown(no_nodes) == ""  # type: ignore[arg-type]
    no_tops = _model(_doc("x"), {"1": "A"}, [("D", "1", 0, "presOf")])
    assert dml.smartart_markdown(no_tops) == ""  # type: ignore[arg-type]
    dangling = _model(_doc("x"), {"1": "A"}, [("D", "9", 0, "parOf"), ("Z", "1", 0, "parOf")])
    assert dml.smartart_markdown(dangling) == ""  # type: ignore[arg-type]


def test_shared_child_is_emitted_once_and_order_sorted() -> None:
    m = _model(
        _doc("hierarchy"),
        {"1": "R1", "2": 'R"2', "3": "Leaf", "4": ""},
        [
            ("D", "2", 1, "parOf"),
            ("D", "1", 0, "parOf"),
            ("1", "3", 0, "parOf"),
            ("2", "3", 0, "parOf"),
            ("2", "4", 1, "parOf"),
        ],
    )
    assert dml.smartart_markdown(m) == (  # type: ignore[arg-type]
        '```mermaid\nflowchart TD\n    s1["R1"]\n    s3["Leaf"]\n    s1 --> s3\n'
        '    s2["R#quot;2"]\n    s2 --> s3\n    s4["&nbsp;"]\n    s2 --> s4\n```'
    )


def test_plain_list_skips_empty_and_doc_without_prset() -> None:
    m = _model(
        '<dgm:pt modelId="D" type="doc"/>',
        {"1": "A", "2": "", "3": "C"},
        [("D", "1", 0, "parOf"), ("D", "2", 1, "parOf"), ("D", "3", 2, "parOf")],
    )
    assert dml.smartart_markdown(m) == "- A\n- C"  # type: ignore[arg-type]


# ------------------------------------------------------------------ _add_shape
_P = (
    'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
    'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
    'xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape"'
)


def _walk(body: str) -> dml.Drawing:
    d = dml.Drawing()
    dml.walk(dml.fromstring(f"<p:spTree {_P}>{body}</p:spTree>"), dml.Xform(), d)
    return d


def test_add_shape_auto_id_textbox_and_prst() -> None:
    d = _walk(
        '<p:sp><p:nvSpPr><p:cNvPr name="n"/><p:cNvSpPr txBox="1"/></p:nvSpPr>'
        '<p:spPr><a:xfrm><a:off x="10" y="20"/><a:ext cx="30" cy="40"/></a:xfrm>'
        '<a:prstGeom prst="diamond"/></p:spPr>'
        "<p:txBody><a:p><a:r><a:t>hi</a:t></a:r></a:p></p:txBody></p:sp>"
    )
    assert d.conns == []
    assert [(s.sid, s.text, s.prst, s.x, s.y, s.cx, s.cy, s.is_textbox) for s in d.shapes] == [
        ("_auto0", "hi", "diamond", 10, 20, 30, 40, True)
    ]


def test_add_shape_without_xfrm_or_ext_is_skipped() -> None:
    d = _walk(
        '<p:sp><p:nvSpPr><p:cNvPr id="1"/></p:nvSpPr><p:spPr/></p:sp>'
        '<p:sp><p:nvSpPr><p:cNvPr id="2"/></p:nvSpPr><p:spPr><a:xfrm><a:off x="1" y="1"/>'
        "</a:xfrm></p:spPr></p:sp>"
    )
    assert d.shapes == [] and d.conns == []


def test_add_shape_connector_glued_flipped_with_arrows() -> None:
    d = _walk(
        '<p:cxnSp><p:nvCxnSpPr><p:cNvPr id="5"/><p:cNvCxnSpPr><a:stCxn id="1"/><a:endCxn id="2"/>'
        '</p:cNvCxnSpPr></p:nvCxnSpPr><p:spPr><a:xfrm flipH="1" flipV="true"><a:off x="10" y="20"/>'
        '<a:ext cx="100" cy="200"/></a:xfrm><a:ln><a:headEnd type="triangle"/>'
        '<a:tailEnd type="none"/></a:ln></p:spPr></p:cxnSp>'
    )
    assert d.shapes == []
    (c,) = d.conns
    assert (c.st, c.end, c.p1, c.p2, c.head, c.tail) == ("1", "2", (110, 220), (10, 20), True, False)


def test_add_shape_line_prst_and_word_connector_detected() -> None:
    d = _walk(
        '<p:sp><p:nvSpPr><p:cNvPr id="7"/><p:cNvSpPr/></p:nvSpPr><p:spPr>'
        '<a:xfrm><a:off x="0" y="0"/><a:ext cx="5" cy="6"/></a:xfrm>'
        '<a:prstGeom prst="straightConnector1"/><a:ln><a:tailEnd type="arrow"/></a:ln></p:spPr></p:sp>'
        '<wps:wsp><wps:cNvCnPr><a:stCxn id="3"/></wps:cNvCnPr><wps:spPr>'
        '<a:xfrm><a:off x="1" y="2"/><a:ext cx="3" cy="4"/></a:xfrm></wps:spPr></wps:wsp>'
    )
    assert d.shapes == []
    assert [(c.st, c.end, c.p1, c.p2, c.head, c.tail) for c in d.conns] == [
        (None, None, (0, 0), (5, 6), False, True),
        ("3", None, (1, 2), (4, 6), False, False),
    ]
