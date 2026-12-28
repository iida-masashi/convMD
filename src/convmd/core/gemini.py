"""Centralized Gemini API helper.

Wraps API-key resolution, client construction, code-fence stripping, and usage tracking
so callers (transform.py, ocr.py, kokusho bilingual, future RAG) just supply a prompt.
"""

from __future__ import annotations

import io
import logging
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from convmd.constants import Models

if TYPE_CHECKING:
    from google.genai import types

logger = logging.getLogger(__name__)

# Total attempts per request (429/5xx/timeouts back off exponentially). The SDK does not
# retry unless told to, and the pipeline sends requests from several threads.
_RETRY_ATTEMPTS = 5


def __getattr__(name: str) -> Any:
    """Load google-genai (~0.5s to import) only when something first needs it.

    ``genai``, ``NO_AFC`` and ``LOW_THINKING`` stay available as module attributes.
    """
    if name == "genai":
        from google import genai

        return genai
    if name == "NO_AFC":
        from google.genai import types

        # convMD passes no tools, so AFC is unused; disabling it also silences google-genai's
        # per-call "Direct use of automatic function calling" warning (>=2.28).
        return types.AutomaticFunctionCallingConfig(disable=True)
    if name == "LOW_THINKING":
        from google.genai import types

        return types.ThinkingConfig(thinking_level=types.ThinkingLevel.LOW)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def _generate_config(thinking: types.ThinkingConfig | None) -> types.GenerateContentConfig:
    from google.genai import types

    return types.GenerateContentConfig(
        automatic_function_calling=__getattr__("NO_AFC"),
        thinking_config=thinking,
    )


def get_api_key() -> str | None:
    return os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")


def is_configured() -> bool:
    return get_api_key() is not None


def get_client() -> Any | None:
    """Return a genai.Client or None if API key not configured."""
    api_key = get_api_key()
    if not api_key:
        logger.error(
            "API key not found. Please set GEMINI_API_KEY or GOOGLE_API_KEY environment variables."
        )
        return None
    from google import genai
    from google.genai import types

    return genai.Client(
        api_key=api_key,
        vertexai=False,
        http_options=types.HttpOptions(
            retry_options=types.HttpRetryOptions(attempts=_RETRY_ATTEMPTS)
        ),
    )


def strip_code_fence(text: str) -> str:
    """Remove a leading ```markdown / ``` fence and a trailing ``` fence, if present."""
    out = text.strip()
    if out.startswith("```markdown"):
        out = out[len("```markdown") :]
    elif out.startswith("```"):
        out = out[3:]
    if out.endswith("```"):
        out = out[:-3]
    return out.strip()


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    calls: int = 0


@dataclass
class UsageTracker:
    """Process-wide token usage accumulator. One entry per model."""

    by_model: dict[str, Usage] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False, compare=False)

    def record(self, model: str, response: Any) -> None:
        meta = getattr(response, "usage_metadata", None)
        prompt = 0
        out = 0
        thoughts = 0
        if meta is not None:
            prompt = int(
                getattr(meta, "prompt_token_count", None) or getattr(meta, "input_tokens", 0) or 0
            )
            out = int(
                getattr(meta, "candidates_token_count", None)
                or getattr(meta, "output_tokens", 0)
                or 0
            )
            thoughts = int(getattr(meta, "thoughts_token_count", None) or 0)
        with self._lock:
            usage = self.by_model.setdefault(model, Usage())
            usage.calls += 1
            if meta is not None:
                usage.input_tokens += prompt
                usage.output_tokens += out + thoughts

    def is_empty(self) -> bool:
        with self._lock:
            return not self.by_model


_tracker = UsageTracker()


def usage_tracker() -> UsageTracker:
    return _tracker


def reset_usage() -> None:
    with _tracker._lock:
        _tracker.by_model.clear()


def generate_text(
    prompt: str,
    *,
    model: str = Models.GEMINI_PRO,
    thinking_level: types.ThinkingLevel | None = None,
) -> str | None:
    """Send a prompt to Gemini and return the cleaned text, or None on failure."""
    client = get_client()
    if client is None:
        return None
    try:
        from google.genai import types

        thinking_cfg = (
            types.ThinkingConfig(thinking_level=thinking_level)
            if thinking_level is not None
            else (__getattr__("LOW_THINKING") if model == Models.GEMINI_FLASH else None)
        )
        response = client.models.generate_content(
            model=model,
            contents=prompt,
            config=_generate_config(thinking_cfg),
        )
        _tracker.record(model, response)
        raw = response.text if response.text else ""
        return strip_code_fence(raw)
    except Exception as e:
        logger.error(f"Gemini text generation failed (model={model}): {e}")
        return None


def transcribe_image(
    image_path: Path,
    prompt: str | None = None,
    *,
    model: str = Models.GEMINI_FLASH,
) -> str:
    """Run OCR on an image via Gemini. Returns empty string on failure (matches legacy behavior)."""
    client = get_client()
    if client is None:
        return ""
    try:
        from PIL import Image

        default_prompt = (
            "この画像のテキストを正確に文字起こしして。会話文や注記は不要。本文のみ。"
        )
        with Image.open(image_path) as img:
            response = client.models.generate_content(
                model=model,
                contents=[prompt or default_prompt, img],
                config=_generate_config(__getattr__("LOW_THINKING")),
            )
        _tracker.record(model, response)
        return response.text.strip() if response.text else ""
    except Exception as e:
        logger.error(f"Gemini image transcription failed for {image_path.name}: {e}")
        return ""


def split_pdf_pages(pdf_bytes: bytes) -> list[bytes]:
    """Return one single-page PDF (as bytes) per page of the source."""
    from pypdf import PdfReader, PdfWriter

    pages: list[bytes] = []
    for page in PdfReader(io.BytesIO(pdf_bytes)).pages:
        writer = PdfWriter()
        writer.add_page(page)
        buf = io.BytesIO()
        writer.write(buf)
        pages.append(buf.getvalue())
    return pages


@dataclass
class PageResult:
    """Transcription of one PDF page. ``error`` is set when the request itself failed."""

    text: str = ""
    finish_reason: str | None = None
    error: Exception | None = None

    @property
    def problem(self) -> str | None:
        """Why the text cannot be trusted as the whole page, or None."""
        if self.error is not None:
            return f"request failed: {type(self.error).__name__}"
        if not self.text:
            return "empty result"
        if self.finish_reason is not None and "STOP" not in self.finish_reason.upper():
            return f"finish_reason={self.finish_reason}"
        return None


def _finish_reason(response: Any) -> str | None:
    try:
        reason = response.candidates[0].finish_reason
    except Exception:
        return None
    name = getattr(reason, "name", reason)
    return name if isinstance(name, str) else None


def _transcribe_pdf_bytes(
    client: Any,
    pdf_bytes: bytes,
    prompt: str,
    model: str,
    *,
    config: types.GenerateContentConfig | None = None,
    attempts: int = 1,
) -> PageResult:
    from google.genai import types

    pdf_part = types.Part.from_bytes(data=pdf_bytes, mime_type="application/pdf")
    error: Exception | None = None
    for _ in range(max(1, attempts)):
        try:
            response = client.models.generate_content(
                model=model,
                contents=[pdf_part, prompt],
                config=config or _generate_config(__getattr__("LOW_THINKING")),
            )
        except Exception as e:
            error = e
            continue
        _tracker.record(model, response)
        text = strip_code_fence(response.text or "").strip()
        return PageResult(text, _finish_reason(response))
    return PageResult(error=error)


def transcribe_pdf_pages(
    client: Any,
    pages: list[bytes],
    prompt: str,
    model: str,
    *,
    config: types.GenerateContentConfig | None = None,
    attempts: int = 1,
    max_workers: int = 4,
) -> list[PageResult]:
    """Transcribe single-page PDFs in parallel; results keep the page order."""

    def one(blob: bytes) -> PageResult:
        return _transcribe_pdf_bytes(
            client, blob, prompt, model, config=config, attempts=attempts
        )

    if max_workers <= 1:
        return [one(blob) for blob in pages]
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        return list(executor.map(one, pages))


def _incomplete_note(label: str, problem: str) -> str:
    return f"> [!warning] {label}の文字起こしは不完全です（{problem}）。原典と照合してください。"


def transcribe_pdf(
    pdf_path: Path,
    prompt: str | None = None,
    *,
    model: str = Models.GEMINI_FLASH,
    max_workers: int = 4,
) -> str:
    """Run multimodal PDF transcription via Gemini native PDF input.

    Multi-page PDFs are split page-by-page via ``pypdf`` and transcribed in
    parallel with ``<!-- p.N -->`` markers so large filings (>20MB) and long
    reports do not hit payload or output-token limits.
    """
    client = get_client()
    if client is None:
        return ""
    try:
        default_prompt = (
            "このPDFドキュメントの内容を正確にMarkdown形式で文字起こししてください。"
            "見出し、段落、表（Markdownテーブル）、箇条書きの構造を再現し、"
            "余計な挨拶や解説文は一切出力せず、本文のみを出力してください。"
        )
        effective_prompt = prompt or default_prompt
        try:
            pages = split_pdf_pages(pdf_path.read_bytes())
        except Exception:
            pages = []  # not splittable: send the file as is

        if len(pages) <= 1:
            result = _transcribe_pdf_bytes(client, pdf_path.read_bytes(), effective_prompt, model)
            if result.error is not None:
                raise result.error
            if result.text and result.problem:
                logger.warning(f"{pdf_path.name}: transcription incomplete: {result.problem}")
                return f"{_incomplete_note('この文書', result.problem)}\n\n{result.text}"
            return result.text

        results = transcribe_pdf_pages(
            client, pages, effective_prompt, model, max_workers=max_workers
        )
        if not any(r.text for r in results):
            logger.error(f"Gemini PDF transcription returned no text for {pdf_path.name}")
            return ""
        parts = []
        for number, r in enumerate(results, start=1):
            block = [f"<!-- p.{number} -->"]
            if r.problem:
                logger.warning(f"{pdf_path.name} p.{number}: transcription incomplete: {r.problem}")
                block.append(_incomplete_note(f"p.{number}", r.problem))
            if r.text:
                block.append(r.text)
            parts.append("\n\n".join(block))
        return "\n\n".join(parts)
    except Exception as e:
        logger.error(f"Gemini PDF transcription failed for {pdf_path.name}: {e}")
        return ""
