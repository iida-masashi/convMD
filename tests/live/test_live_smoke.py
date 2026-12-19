"""Live smoke tests: hit the real services. Excluded from the normal run.

Run with ``uv run pytest -m live`` (add ``-v -rs`` to see which ones were skipped).
Tests that need a key are skipped when it is not set, so this is safe to run anywhere.
The mocked unit tests cannot catch API-contract bugs (e.g. a response schema the Gemini
Developer API rejects, or a Firecrawl timeout unit), which is what these are for.

Assertions are deliberately loose (non-empty output, basic frontmatter, a stable keyword)
so that site wording changes do not break them.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

pytestmark = pytest.mark.live


def _has_env(*names: str) -> bool:
    return any(os.environ.get(n) for n in names)


def _frontmatter(path: Path) -> str:
    text = path.read_text(encoding="utf-8")
    assert text.startswith("---\n"), "missing frontmatter"
    return text


# ---------------------------------------------------------------- no key needed
def test_wikipedia_article(tmp_path: Path) -> None:
    from convmd.parsers.media.wikipedia import convert_wikipedia

    path = convert_wikipedia("https://ja.wikipedia.org/wiki/Markdown", tmp_path)
    assert path is not None
    text = _frontmatter(path)
    assert "source:" in text and "Markdown" in text and len(text) > 1000


def test_hackernews_item(tmp_path: Path) -> None:
    from convmd.parsers.sns.hackernews import convert_hackernews

    # Item 1 is the first Hacker News post ("Y Combinator"); it never changes.
    path = convert_hackernews("https://news.ycombinator.com/item?id=1", tmp_path)
    assert path is not None
    assert "Y Combinator" in _frontmatter(path)


def test_arxiv_paper(tmp_path: Path) -> None:
    from convmd.parsers.media.arxiv import convert_arxiv

    path = convert_arxiv("https://arxiv.org/abs/1706.03762", tmp_path)  # Attention Is All You Need
    assert path is not None
    assert "Attention" in _frontmatter(path)


# ---------------------------------------------------------------- key needed
@pytest.mark.skipif(not _has_env("GEMINI_API_KEY", "GOOGLE_API_KEY"), reason="no Gemini key")
def test_gemini_ai_extraction(tmp_path: Path) -> None:
    """Guards the response_schema contract (no additionalProperties) against the real API."""
    from convmd.core.llm_extractor import extract_with_llm

    html = (
        "<html><head><title>ConvMD smoke</title></head><body><nav>menu</nav>"
        "<article><h1>ConvMD smoke test</h1><p>This article is used to check that AI "
        "extraction works end to end against the live Gemini API.</p></article>"
        "<footer>footer</footer></body></html>"
    )
    path = extract_with_llm(html, tmp_path, url="https://example.invalid/smoke")
    assert path is not None
    text = _frontmatter(path)
    assert 'extraction: "ai"' in text and "live Gemini API" in text


@pytest.mark.skipif(not _has_env("FIRECRAWL_API_KEY"), reason="no Firecrawl key")
def test_firecrawl_scrape() -> None:
    """Guards the timeout unit (ms) and TLS trust store against the real API."""
    from convmd.core.firecrawl_fallback import get_html_with_firecrawl

    html = get_html_with_firecrawl("https://example.com", 60.0)
    assert html and "Example Domain" in html


@pytest.mark.skipif(not _has_env("EDINET_API_KEY"), reason="no EDINET key")
def test_edinet_latest_report(tmp_path: Path) -> None:
    from convmd.parsers.media.edinet import convert_edinet

    # Toyota (secCode 7203): files at least quarterly, so 150 days always has a report.
    path = convert_edinet("edinet:7203", tmp_path, edinet_days=150)
    assert path is not None
    text = _frontmatter(path)
    assert "トヨタ自動車" in text and 'extraction: "xbrl"' in text
