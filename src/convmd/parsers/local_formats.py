"""Local file formats that anydoc / MarkItDown do not handle well.

- ``.drawio`` / ``.vsdx``: diagrams -> Mermaid (``parsers.diagrams``)
- ``.eml``: headers, body, attachment list (MarkItDown would dump raw headers)
- ``.ipynb``: markdown + code cells *and text outputs* (MarkItDown drops outputs)
- images (``.png`` ``.jpg`` ...): Gemini transcription incl. tables and diagrams -> Mermaid

``convert_local_file`` returns ``NOT_HANDLED`` for any other suffix so the caller falls
through to the Office/PDF route.
"""

from __future__ import annotations

import email
import email.policy
import enum
import json
import logging
from pathlib import Path
from typing import Callable, Final

from convmd.core import ocr_engines
from convmd.core.ocr_compare import compare_engine, compare_report
from convmd.core.quality import assess_ocr
from convmd.core.utils import generate_frontmatter, sanitize_filename, unique_output_path

logger = logging.getLogger(__name__)

class _Sentinel(enum.Enum):
    NOT_HANDLED = enum.auto()


NOT_HANDLED: Final = _Sentinel.NOT_HANDLED

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tif", ".tiff"}
_MAX_OUTPUT_CHARS = 2000  # per notebook output; long dumps are truncated
_IMAGE_PROMPT = (
    "この画像の内容を Markdown に文字起こししてください。"
    "文字は見えるとおりに書き、読めない箇所は［判読不能］とします。推測で補いません。"
    "表は Markdown の表に、フローチャート・構成図・シーケンス図・ER図は Mermaid のコードブロックにします。"
    "写真やイラストなど文字以外の要素は 1 行で説明します。前置きや感想は書かないでください。"
)


# ---------------------------------------------------------------- eml
def _decode_part(part: email.message.MIMEPart) -> str:
    try:
        return str(part.get_content())
    except (LookupError, UnicodeDecodeError):
        payload = part.get_payload(decode=True)
        data = payload if isinstance(payload, bytes) else b""
        return data.decode("utf-8", errors="replace")


def eml_to_markdown(path: Path) -> str:
    msg = email.message_from_bytes(path.read_bytes(), policy=email.policy.default)
    head = []
    for label, key in (("件名", "Subject"), ("差出人", "From"), ("宛先", "To"), ("Cc", "Cc"), ("日時", "Date")):
        v = msg.get(key)
        if v:
            head.append(f"- **{label}**: {str(v).strip()}")
    body_part = msg.get_body(preferencelist=("plain", "html"))
    body = ""
    if body_part is not None:
        body = _decode_part(body_part)
        if body_part.get_content_type() == "text/html":
            from markdownify import markdownify

            body = markdownify(body)
    attachments = []
    for part in msg.iter_attachments():
        name = part.get_filename() or "(名前なし)"
        size = len(part.get_payload(decode=True) or b"")
        attachments.append(f"- {name}（{part.get_content_type()}, {size:,} bytes）")
    out = ["\n".join(head)] if head else []
    out.append(body.strip())
    if attachments:
        out.append("## 添付ファイル\n\n" + "\n".join(attachments))
    return "\n\n".join(s for s in out if s).strip() + "\n"


# ---------------------------------------------------------------- ipynb
def _join(src: object) -> str:
    return "".join(src) if isinstance(src, list) else str(src or "")


def _clip(text: str) -> str:
    if len(text) > _MAX_OUTPUT_CHARS:
        return text[:_MAX_OUTPUT_CHARS] + f"\n…（{len(text) - _MAX_OUTPUT_CHARS} 文字省略）"
    return text


def notebook_to_markdown(path: Path) -> str:
    nb = json.loads(path.read_text(encoding="utf-8"))
    lang = (nb.get("metadata", {}).get("language_info", {}) or {}).get("name") or "python"
    parts: list[str] = []
    for cell in nb.get("cells", []):
        src = _join(cell.get("source")).rstrip()
        kind = cell.get("cell_type")
        if kind == "markdown":
            if src:
                parts.append(src)
        elif kind == "code":
            if src:
                parts.append(f"```{lang}\n{src}\n```")
            for o in cell.get("outputs", []):
                typ = o.get("output_type")
                if typ == "stream":
                    text = _join(o.get("text"))
                elif typ == "error":
                    text = f"{o.get('ename', '')}: {o.get('evalue', '')}"
                else:
                    data = o.get("data", {})
                    text = _join(data.get("text/plain")) if "text/plain" in data else ""
                    if any(k.startswith("image/") for k in data):
                        text = (text + "\n" if text else "") + "［画像出力は省略］"
                if text.strip():
                    parts.append("出力:\n\n```text\n" + _clip(text.rstrip()) + "\n```")
        elif kind == "raw" and src:
            parts.append(src)
    return "\n\n".join(parts).strip() + "\n"


# ---------------------------------------------------------------- dispatcher
def _local_image_ocr(
    path: Path, ocr_engine: str, ocr_model: str | None
) -> tuple[str, list[str], dict | None]:
    """Local (no-API) OCR for one image; empty body when unconfigured/blank."""
    if ocr_engine == "ndlocr-lite":
        from convmd.core import ndlocr_lite

        if not ndlocr_lite.is_configured():
            logger.warning(ndlocr_lite.INSTALL_HINT)
            return "", [], None
        text = ndlocr_lite.transcribe_image_ndlocr(path)
        label = "NDLOCR-Lite（ローカル実行）"
    elif ocr_engine == "honkoku":
        from convmd.core import honkoku

        if not honkoku.is_configured():
            logger.warning(honkoku.INSTALL_HINT)
            return "", [], None
        text = honkoku.transcribe_image_honkoku(path)
        label = "honkoku-ocr（みんなで翻刻OCR、ローカル実行）"
    elif ocr_engine == "ndl-koten":
        from convmd.core import ndl_koten

        if not ndl_koten.is_configured():
            logger.warning(ndl_koten.INSTALL_HINT)
            return "", [], None
        text = ndl_koten.transcribe_image_ndl_koten(path)
        label = "NDL古典籍OCR-Lite（ローカル実行）"
    elif ocr_engine == "kraken":
        from convmd.core import kraken_ocr

        if not kraken_ocr.is_configured():
            logger.warning(kraken_ocr.INSTALL_HINT)
            return "", [], None
        text = kraken_ocr.transcribe_image_kraken(path, model=ocr_model)
        label = f"Kraken（ローカル実行、モデル: {ocr_model}）"
    else:
        logger.warning(
            f"--ocr-engine {ocr_engine} does not read single images; "
            "use ndlocr-lite, honkoku, ndl-koten or kraken for image files"
        )
        return "", [], None
    if not text.strip():
        return "", [], None
    notice = (
        "> [!warning] 要検証（OCR翻刻・未校閲）\n"
        f"> {label}により翻刻しています。誤読・読み順の崩れがあり得るため、"
        "数値・固有名詞は原画像と照合してください。\n\n"
    )
    extra: dict = {"evidence_type": "ai_mediated", "extraction": "ocr", "ocr_engine": ocr_engine}
    if ocr_model:
        extra["ocr_model"] = ocr_model
    return notice + text, ["image", "ocr", f"{ocr_engine.replace('-', '_')}_ocr"], extra


def _review_image_ocr(
    path: Path, body: str, extra: dict, second: str | None, ocr_model: str | None
) -> tuple[str, dict]:
    """Add the optional second-engine cross-check and a review score to an image's OCR."""
    text = body.split("\n\n", 1)[1]  # without the warning callout
    agreement = None
    if second:
        other = ocr_engines.second_reading(second, path, model=ocr_model)
        section, agreement = compare_report([(path.name, text, other)], extra["ocr_engine"], second)
        body = f"{body.rstrip()}\n\n{section}"
        extra = {**extra, "ocr_compare_engine": second}
        if agreement is not None:
            extra["ocr_agreement"] = round(agreement, 3)
        if second == "gemini":
            extra.update(external_service="gemini", paid_service_used=True)
    score, flags = assess_ocr([(path.name, text)], agreement)
    return body, {**extra, "quality_score": score, "quality_flags": flags}


def _convert_text(
    path: Path, *, ocr: bool = False, ocr_engine: str = "ndlocr-lite", ocr_model: str | None = None
) -> tuple[str, list[str], dict | None]:
    suffix = path.suffix.lower()
    if suffix == ".drawio":
        from convmd.parsers.diagrams import drawio_to_markdown

        return drawio_to_markdown(path), ["diagram", "drawio"], None
    if suffix == ".vsdx":
        from convmd.parsers.diagrams import vsdx_to_markdown

        return vsdx_to_markdown(path), ["diagram", "visio"], None
    if suffix == ".eml":
        return eml_to_markdown(path), ["email"], None
    if suffix == ".ipynb":
        return notebook_to_markdown(path), ["notebook"], None
    if suffix in IMAGE_SUFFIXES:
        if ocr and ocr_engine != "gemini":
            return _local_image_ocr(path, ocr_engine, ocr_model)
        if not (ocr and ocr_engine == "gemini"):
            logger.error(
                f"Image {path.name} requires explicit OCR: use --ocr "
                "(local NDLOCR-Lite by default) or --ocr --ocr-engine gemini"
            )
            return "", [], None
        from convmd.core import gemini
        from convmd.core.ocr import transcribe_image_with_gemini

        if not gemini.is_configured():
            logger.error(f"Gemini API key is not configured; cannot read image {path.name}")
            return "", [], None
        text = transcribe_image_with_gemini(path, prompt=_IMAGE_PROMPT)
        if text.strip():
            notice = (
                "> [!warning] 要検証（AI による画像の読み取り）\n"
                "> Gemini が画像から文字・表・図を起こしています。数値・固有名詞・矢印の向きは原画像と照合してください。\n\n"
            )
            return notice + text, ["image", "ocr"], {"evidence_type": "ai_mediated", "extraction": "ocr", "ocr_engine": "gemini", "external_service": "gemini", "paid_service_used": True}
        return "", [], None
    raise ValueError(suffix)


_HANDLED: dict[str, Callable] = {
    **dict.fromkeys((".drawio", ".vsdx", ".eml", ".ipynb", *IMAGE_SUFFIXES), _convert_text),
}


def handles(path: Path) -> bool:
    return path.suffix.lower() in _HANDLED


def convert_local_file(
    file_path: Path,
    output_dir: Path,
    *,
    source_url: str | None = None,
    ocr: bool = False,
    ocr_engine: str = "ndlocr-lite",
    ocr_model: str | None = None,
    ocr_compare: str | None = None,
) -> Path | None | _Sentinel:
    """Convert ``file_path`` and write the Markdown; ``NOT_HANDLED`` if the suffix is not ours."""
    if not handles(file_path):
        return NOT_HANDLED
    try:
        body, tags, extra = _convert_text(
            file_path, ocr=ocr, ocr_engine=ocr_engine, ocr_model=ocr_model
        )
        if not body.strip():
            logger.error(f"No content could be extracted from {file_path.name}")
            return None
        if extra and extra.get("extraction") == "ocr":
            body, extra = _review_image_ocr(
                file_path, body, extra, compare_engine(ocr, ocr_engine, ocr_compare), ocr_model
            )
        output_dir.mkdir(parents=True, exist_ok=True)
        effective_source = source_url or str(file_path.resolve())
        out_path = unique_output_path(output_dir, sanitize_filename(file_path.stem), effective_source)
        frontmatter = generate_frontmatter(
            title=file_path.name,
            url=effective_source,
            tags=["web_clip" if source_url else "local_file", *tags],
            extra=extra,
        )
        out_path.write_text(frontmatter + body, encoding="utf-8")
        logger.info(f"Successfully converted {file_path} to {out_path}")
        return out_path
    except Exception as e:
        logger.error(f"Failed to convert {file_path}: {e}")
        return None
