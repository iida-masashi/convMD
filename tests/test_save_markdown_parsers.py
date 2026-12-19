"""Parsers migrated to ``parsers.common.save_markdown`` keep the output contract:
frontmatter with source/tags, body kept, trailing newline, same source overwrites,
different source with the same title gets a ``_2`` suffix."""

from unittest.mock import patch

import pytest

from convmd.core.frontmatter import parse_frontmatter

BODY = "本文です。" * 40


def _article(title: str) -> str:
    return f"<html><head><title>{title}</title></head><body><article><p>{BODY}</p></article></body></html>"


@pytest.mark.parametrize(
    ("module", "func", "tag"),
    [
        ("convmd.parsers.media.medium", "convert_medium", "medium"),
        ("convmd.parsers.media.substack", "convert_substack", "substack"),
    ],
)
def test_generic_article_parsers_write_standard_output(tmp_path, module, func, tag):
    import importlib

    mod = importlib.import_module(module)
    convert = getattr(mod, func)
    with (
        patch(f"{module}.get_html", return_value=_article("Same Title")),
        patch(f"{module}.process_images", side_effect=lambda body, *_a, **_k: body),
    ):
        first = convert("https://a.example/post", tmp_path)
        again = convert("https://a.example/post", tmp_path)
        other = convert("https://b.example/post", tmp_path)
    assert first is not None and again == first
    assert other is not None and other != first and other.stem.endswith("_2")
    fm, body = parse_frontmatter(first.read_text(encoding="utf-8"))
    assert fm["title"] == "Same Title"
    assert fm["source"] == "https://a.example/post"
    assert tag in fm["tags"]
    assert "本文です。" in body
    assert first.read_text(encoding="utf-8").endswith("\n")


def test_hatena_parser_writes_standard_output(tmp_path):
    html = f'<html><head><title>Hatena T</title></head><body><div class="entry-content"><p>{BODY}</p></div></body></html>'
    with (
        patch("convmd.parsers.media.hatena.get_html", return_value=html),
        patch("convmd.parsers.media.hatena.process_images", side_effect=lambda b, *_a, **_k: b),
    ):
        from convmd.parsers.media.hatena import convert_hatena

        out = convert_hatena("https://example.hatenablog.com/entry/1", tmp_path)
    assert out is not None
    fm, body = parse_frontmatter(out.read_text(encoding="utf-8"))
    assert fm["source"] == "https://example.hatenablog.com/entry/1"
    assert fm["tags"] == ["hatena", "blog"]
    assert "本文です。" in body
