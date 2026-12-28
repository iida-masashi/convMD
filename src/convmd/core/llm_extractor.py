"""LLM-based autonomous content extraction using Gemini 3."""

from __future__ import annotations

import json
import logging
import re
import unicodedata
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict

from convmd.constants import Models
from convmd.core import gemini
from convmd.core.utils import generate_frontmatter, sanitize_filename, unique_output_path

logger = logging.getLogger(__name__)

_SYSTEM_PROMPT = (
    "あなたはプロのWebコンテンツ抽出エージェントです。与えられたHTMLソース（またはテキスト）から、"
    "ナビゲーション、広告、フッターなどのノイズを完全に除去し、本質的なコンテンツのみを抽出してください。"
    "本文中の表やソースコード、数式などは正確にMarkdown記法で再現してください。"
)

# Used only when a caller passes a custom ``schema`` string: response_schema (below) constrains
# the model to exactly _ExtractedContent's fields, so a custom schema's extra fields must instead
# be requested via prompt and recovered by _parse_fallback's permissive JSON parsing.
_CUSTOM_SCHEMA_JSON_PROMPT = (
    "\n\n結果は以下のJSONフォーマットで出力してください：\n"
    "{\n"
    '  "title": "記事のタイトル",\n'
    '  "author": "著者名（不明な場合はnull）",\n'
    '  "date": "公開日（不明な場合はnull）",\n'
    '  "content_markdown": "抽出された本文（GitHub Flavored Markdown形式）",\n'
    '  "tags": ["関連タグのリスト"]\n'
    "}\n"
    "【カスタムスキーマ】\n以下の形式に従って追加情報を抽出してください：\n"
)


# Numbers with at least this many digits are checked against the source; shorter ones
# (list ordinals, small counts) match almost any page by accident and add only noise.
_MIN_VERIFY_DIGITS = 3
_MAX_LISTED_UNVERIFIED = 20
_NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")


def _normalize_digits(text: str) -> str:
    """NFKC-normalize (full-width digits/commas) and drop thousands separators."""
    return unicodedata.normalize("NFKC", text).replace(",", "")


def find_unverified_numbers(markdown: str, source: str) -> list[str]:
    """Return numbers in ``markdown`` that do not appear verbatim in ``source``.

    The LLM may compute, convert units, or hallucinate figures; anything not found
    in the source text is surfaced so a human can check it before relying on it.
    Matching is substring-based after removing thousands separators, so it is
    lenient (a short number can match inside a longer one) but never flags a
    figure that is actually present.
    """
    haystack = _normalize_digits(source)
    unverified: list[str] = []
    for m in _NUMBER.finditer(_normalize_digits(markdown)):
        token = m.group(0)
        if sum(c.isdigit() for c in token) < _MIN_VERIFY_DIGITS:
            continue
        if token not in haystack and token not in unverified:
            unverified.append(token)
    return unverified


class _ResponseSchema(BaseModel):
    """Schema sent to Gemini. Must not allow extras: ``additionalProperties`` is rejected by the
    Gemini Developer API (only Vertex accepts it)."""

    title: str | None = None
    author: str | None = None
    date: str | None = None
    content_markdown: str = ""
    tags: list[str] = []


class _ExtractedContent(_ResponseSchema):
    model_config = ConfigDict(extra="allow")


def _parse_fallback(raw_text: str | None) -> _ExtractedContent | None:
    """Recover a result when ``response.parsed`` is unset (e.g. the model didn't honor the schema).

    Sometimes the LLM adds preamble/postamble even in JSON mode, so trim to the first/last brace.
    """
    if not raw_text:
        logger.error("LLM returned an empty response.")
        return None

    text = raw_text.strip()
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        start = text.find("{")
        end = text.rfind("}")
        if start == -1 or end == -1:
            logger.error("No JSON block found in response.")
            return None
        try:
            data = json.loads(text[start : end + 1])
        except json.JSONDecodeError as e:
            logger.error(f"Failed to parse JSON even after trimming: {e}")
            return None

    try:
        return _ExtractedContent.model_validate(data)
    except Exception as e:
        logger.error(f"Fallback JSON did not match expected schema: {e}")
        return None


_RESERVED_EXTRA_KEYS = frozenset(
    {"title", "source", "created_at", "tags", "author", "date", "content_markdown"}
)


def _build_generate_config(model: str, schema: str | None) -> Any:
    """Build the GenerateContentConfig; a custom ``schema`` skips response_schema."""
    from google.genai import types

    # A custom schema asks the model for fields _ExtractedContent doesn't declare, so
    # response_schema (which strictly constrains output) must be skipped in that case.
    prompt = _SYSTEM_PROMPT
    if schema:
        prompt += _CUSTOM_SCHEMA_JSON_PROMPT + schema

    return types.GenerateContentConfig(
        system_instruction=prompt,
        response_mime_type="application/json",
        response_schema=None if schema else _ResponseSchema,
        temperature=1.0,
        automatic_function_calling=gemini.NO_AFC,
        thinking_config=gemini.LOW_THINKING if model == Models.GEMINI_FLASH else None,
    )


def _resolve_parsed(response: Any) -> _ExtractedContent | None:
    """Take ``response.parsed`` when usable, else recover from ``response.text``."""
    parsed: _ExtractedContent | None = None
    if isinstance(response.parsed, _ExtractedContent):
        parsed = response.parsed
    elif isinstance(response.parsed, _ResponseSchema):
        parsed = _ExtractedContent.model_validate(response.parsed.model_dump())
    if parsed is None:
        parsed = _parse_fallback(response.text)
    return parsed


def _build_extra_frontmatter(parsed: _ExtractedContent, unverified: list[str]) -> dict[str, object]:
    """Assemble the frontmatter ``extra`` mapping (warns about unverified numbers)."""
    extra: dict[str, object] = {"extraction": "ai", "evidence_type": "ai_mediated", "external_service": "gemini", "paid_service_used": True}
    if unverified:
        logger.warning(
            f"{len(unverified)} number(s) in the AI extract were not found in the source: "
            f"{', '.join(unverified[:_MAX_LISTED_UNVERIFIED])}"
        )
        extra["unverified_numbers"] = unverified[:_MAX_LISTED_UNVERIFIED]
    if parsed.author:
        extra["author"] = parsed.author
    if parsed.date:
        extra["date"] = parsed.date
    if parsed.model_extra:
        for key, value in parsed.model_extra.items():
            if value is not None and key not in extra and key not in _RESERVED_EXTRA_KEYS:
                extra[key] = value
    return extra


def _caution_callout(unverified: list[str]) -> str:
    if not unverified:
        return ""
    return (
        "> [!CAUTION] AI抽出\n"
        f"> 本文中の数値{len(unverified)}件が元ページに見つかりませんでした"
        "（frontmatter の unverified_numbers 参照）。利用前に原文で確認してください。\n\n"
    )


def _render_markdown(
    parsed: _ExtractedContent, title: str, url: str | None, html_or_text: str
) -> str | None:
    """Render the full document, or None when the extract has no body."""
    content_markdown = parsed.content_markdown
    if not content_markdown:
        logger.warning("LLM extraction returned empty content_markdown.")
        return None

    # Clean up tags
    tags = [str(t) for t in parsed.tags if t]
    if "ai_extract" not in tags:
        tags.append("ai_extract")

    unverified = find_unverified_numbers(content_markdown, html_or_text)
    extra = _build_extra_frontmatter(parsed, unverified)
    frontmatter = generate_frontmatter(title=title, url=url or "", tags=tags, extra=extra)
    caution = _caution_callout(unverified)
    return f"{frontmatter}\n\n# {title}\n\n{caution}{content_markdown}"


def extract_with_llm(
    html_or_text: str,
    output_dir: Path,
    *,
    url: str | None = None,
    model: str = Models.GEMINI_FLASH,
    schema: str | None = None,
) -> Path | None:
    """Extract content using Gemini AI and save as a Markdown file."""
    logger.info(f"Starting LLM-based autonomous extraction (model={model})...")

    client = gemini.get_client()
    if not client:
        return None

    try:
        config = _build_generate_config(model, schema)
        response = client.models.generate_content(model=model, contents=html_or_text, config=config)
        gemini.usage_tracker().record(model, response)

        parsed = _resolve_parsed(response)
        if parsed is None:
            return None

        title = parsed.title or "Untitled AI Extract"
        full_markdown = _render_markdown(parsed, title, url, html_or_text)
        if full_markdown is None:
            return None

        safe_title = sanitize_filename(title)
        output_path = unique_output_path(output_dir, safe_title, url or "")

        # Ensure directory exists
        output_dir.mkdir(parents=True, exist_ok=True)
        output_path.write_text(full_markdown, encoding="utf-8")

        logger.info(f"Successfully extracted content via LLM: {output_path.name}")
        return output_path

    except Exception as e:
        logger.error(f"LLM autonomous extraction failed: {e}")
        return None
