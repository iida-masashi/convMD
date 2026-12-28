"""Characterization tests pinning the exact file written by ``_write_note``."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from convmd.parsers.sns.note import _write_note


def _data(**kw: Any) -> dict[str, Any]:
    d: dict[str, Any] = {
        "key": "nabc",
        "name": "Title/A",
        "body": "<p>Hello</p><table-of-contents></table-of-contents>",
        "user": {"urlname": "u1", "nickname": "Nick"},
        "publish_at": "2024-05-06T10:00:00+09:00",
        "hashtag_notes": [{"hashtag": {"name": "#AI"}}, {"hashtag": {"name": ""}}, "bad"],
        "price": 300,
        "is_limited": True,
        "eyecatch": "http://img/x.png",
        "note_url": "https://note.com/u1/n/nabc",
    }
    d.update(kw)
    return d


def _read(path: Path) -> str:
    return re.sub(r'created_at: "[^"]*"', 'created_at: "T"', path.read_text(encoding="utf-8"))


def test_paid_limited_full(tmp_path: Path) -> None:
    p = _write_note(_data(), tmp_path)
    assert p is not None and p.name == "2024-05-06-TitleA.md"
    assert _read(p) == (
        '---\ntitle: "Title/A"\nsource: "https://note.com/u1/n/nabc"\ncreated_at: "T"\n'
        'tags:\n  - "sns"\n  - "note"\n  - "AI"\nauthor: "Nick"\n'
        'published_at: "2024-05-06T10:00:00+09:00"\ncover: "http://img/x.png"\n'
        'schema_version: 1\nconvmd_version: "0.1.0"\nextraction: "direct"\n''evidence_type: "unspecified"\nquality_score: null\nquality_flags: []\n''ocr_engine: null\nexternal_service: null\npaid_service_used: false\n'
        'note_key: "nabc"\nnote_urlname: "u1"\nnote_price: 300\nnote_limited: true\n---\n\n'
        "> 有料・限定公開記事のため、取得できたのは無料公開部分のみの可能性があります。\n\nHello"
    )


def test_minimal_no_author_no_date(tmp_path: Path) -> None:
    d = _data(price=0, is_limited=False, note_url="", publish_at="", user={}, hashtag_notes=None, eyecatch=None)
    p = _write_note(d, tmp_path)
    assert p is not None and p.name == "TitleA.md"
    assert _read(p) == (
        '---\ntitle: "Title/A"\nsource: "https://note.com/n/nabc"\ncreated_at: "T"\n'
        'tags:\n  - "sns"\n  - "note"\n'
        'schema_version: 1\nconvmd_version: "0.1.0"\nextraction: "direct"\n''evidence_type: "unspecified"\nquality_score: null\nquality_flags: []\n''ocr_engine: null\nexternal_service: null\npaid_service_used: false\n'
        'note_key: "nabc"\n---\n\nHello'
    )


def test_urlname_argument_builds_url_and_author(tmp_path: Path) -> None:
    p = _write_note(_data(price=0, is_limited=False, note_url="", user={}), tmp_path, "zz")
    assert p is not None
    assert _read(p) == (
        '---\ntitle: "Title/A"\nsource: "https://note.com/zz/n/nabc"\ncreated_at: "T"\n'
        'tags:\n  - "sns"\n  - "note"\n  - "AI"\nauthor: "zz"\n'
        'published_at: "2024-05-06T10:00:00+09:00"\ncover: "http://img/x.png"\n'
        'schema_version: 1\nconvmd_version: "0.1.0"\nextraction: "direct"\n''evidence_type: "unspecified"\nquality_score: null\nquality_flags: []\n''ocr_engine: null\nexternal_service: null\npaid_service_used: false\n'
        'note_key: "nabc"\nnote_urlname: "zz"\n---\n\nHello'
    )


def test_no_urlname_anywhere_keeps_author_absent(tmp_path: Path) -> None:
    p = _write_note(_data(price=0, is_limited=False, note_url="", user={}), tmp_path)
    assert p is not None
    assert "author:" not in _read(p)
    assert 'source: "https://note.com/n/nabc"' in _read(p)


def test_missing_key_or_body_returns_none(tmp_path: Path) -> None:
    assert _write_note(_data(key=""), tmp_path) is None
    assert _write_note(_data(body=""), tmp_path) is None
