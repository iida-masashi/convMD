"""Characterization tests pinning the exact Mermaid output of drawingml.render."""

from __future__ import annotations

import pytest

from convmd.parsers.drawingml import Conn, Drawing, Shape, render


def _s(sid, text, prst="rect", x=0, y=0, cx=1000, cy=1000, tb=False):
    return Shape(sid, text, prst, x, y, cx, cy, is_textbox=tb)


def _c(st, end, p1, p2, head=False, tail=True, label=""):
    return Conn(st, end, p1, p2, head, tail, label)


def _case_shapes_and_arrows():
    d = Drawing()
    d.shapes = [
        _s("1", 'A "q"\nline2', "flowChartDecision", 0, 0),
        _s("2", "B", "roundRect", 5000, 0),
        _s("3", "C", "ellipse", 10000, 0),
        _s("4", "D", "can", 15000, 0),
        _s("5", "E", "rect", 20000, 0),
        _s("6", ""),
    ]
    d.conns = [
        _c("1", "2", (0, 0), (1, 1)),
        _c("2", "3", (0, 0), (1, 1), head=True, tail=False),
        _c("3", "4", (0, 0), (1, 1), head=True, tail=True),
        _c("4", "5", (0, 0), (1, 1), head=False, tail=False),
        _c("5", "6", (0, 0), (1, 1)),
    ]
    return d


def _case_vertical_labels():
    d = Drawing()
    d.shapes = [
        _s("a", "Top", y=0),
        _s("b", "Bottom", y=10_000_000),
        _s("t1", "Yes", "rect", tb=True, x=0, y=4_900_000, cx=100, cy=100),
        _s("t2", "Far", "rect", tb=True, x=90_000_000, y=0, cx=100, cy=100),
        _s("t3", "this label is too long", "rect", tb=True, x=0, y=5_000_000, cx=100, cy=100),
        _s("t4", "Second", "rect", tb=True, x=0, y=5_000_000, cx=100, cy=100),
        _s("g", "Glued", "rect", tb=True, x=0, y=5_000_000, cx=100, cy=100),
    ]
    d.conns = [_c("a", "b", (500, 1000), (500, 10_000_000)), _c("g", "a", (0, 0), (0, 0))]
    return d


def _case_snap_unresolved():
    d = Drawing()
    d.shapes = [_s("a", "A", x=0, y=0), _s("b", "B", x=5000, y=0)]
    d.conns = [
        _c(None, None, (500, 500), (5500, 500)),
        _c(None, "b", (90_000_000, 0), (0, 0)),
        _c("a", "a", (0, 0), (0, 0)),
    ]
    return d


def _case_marks():
    d = Drawing()
    d.shapes = [
        _s("a", "A", x=0, y=0),
        _s("b", "B", x=5000, y=0),
        _s("m1", "", "noSmoking", 0, 0, 1000, 1000),
        _s("m2", "", "mathMultiply", 90000, 90000, 100, 100),
    ]
    d.conns = [_c("a", "b", (0, 0), (1, 1))]
    return d


def _case_no_edges():
    d = Drawing()
    d.shapes = [_s("a", "A"), _s("b", "")]
    d.conns = [_c(None, None, (9e9, 9e9), (9e9, 9e9))]
    return d


EXPECTED = {
    "case_marks": (
        'flowchart LR\n    n1["A<br/>【×印あり】"]\n    n2["B"]\n    n1 --> n2',
        [],
        0,
        1,
    ),
    "case_no_edges": (None, ["A"], 1, 0),
    "case_shapes_and_arrows": (
        'flowchart LR\n    n1{"A #quot;q#quot;<br/>line2"}\n    n6["&nbsp;"]\n    n2(["B"])\n    n3(("C"))\n    n4[("D")]\n    n5["E"]\n    n1 --> n2\n    n3 --> n2\n    n3 <--> n4\n    n4 --- n5\n    n5 --> n6',
        [],
        0,
        0,
    ),
    "case_snap_unresolved": ('flowchart LR\n    n1["A"]\n    n2["B"]\n    n1 --> n2', [], 2, 0),
    "case_vertical_labels": (
        'flowchart TD\n    n1["Top"]\n    n3["Glued"]\n    n2["Bottom"]\n    n1 -->|"Yes"| n2\n    n3 --> n1',
        ["Far", "this label is too long", "Second"],
        0,
        0,
    ),
}


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_render_characterization(name: str) -> None:
    d = globals()["_" + name]()
    assert render(d) == EXPECTED[name]
