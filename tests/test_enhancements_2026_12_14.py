"""Tests for the 2026-12-14 enhancements:

1. Parallel web_fetch fallback
2. note.com single-article fetch
3. Failure classification recording
4. Evidence theme-folder routing
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest

import convmd.routing as routing
from convmd.cli_args import RunConfig, build_parser, to_run_config
from convmd.core import failures
from convmd.core.batch import read_failed_records, read_failed_targets, write_failed_targets
from convmd.core.evidence import infer_theme, route_output_to_evidence, sanitize_theme
from convmd.core.parallel_fallback import (
    ParallelRateLimited,
    _parse_web_fetch_result,
    convert_via_parallel,
    fetch_via_parallel,
    reset_disabled,
)
from convmd.parsers.sns import note


@pytest.fixture(autouse=True)
def _clean_state():
    failures.clear_failures()
    reset_disabled()
    routing._routes_cache = None
    yield
    failures.clear_failures()
    reset_disabled()
    routing._routes_cache = None


# --- 3. failure classification ---


def test_classify_status():
    assert failures.classify_status(403) == failures.HTTP_403
    assert failures.classify_status(404) == failures.HTTP_404
    assert failures.classify_status(429) == failures.HTTP_429
    assert failures.classify_status(503) == failures.HTTP_5XX
    assert failures.classify_status(418) == failures.HTTP_4XX


def test_classify_exception():
    assert failures.classify_exception(httpx.ConnectTimeout("t")) == failures.TIMEOUT
    assert failures.classify_exception(Exception("getaddrinfo failed")) == failures.DNS_ERROR
    assert failures.classify_exception(Exception("certificate verify failed")) == failures.TLS_ERROR


def test_failure_registry_and_line_roundtrip(tmp_path):
    failures.record_failure("https://example.com/a", failures.HTTP_403, "HTTP 403", 403)
    write_failed_targets(tmp_path, ["https://example.com/a", "https://example.com/b"])
    assert read_failed_targets(tmp_path) == [
        "https://example.com/a",
        "https://example.com/b",
    ]
    records = read_failed_records(tmp_path)
    assert records[0] == ("https://example.com/a", "http_403", "HTTP 403")
    assert records[1][1] == ""  # no record -> bare target, legacy-compatible


def test_http_records_failure_category():
    from convmd.core.http import get_html

    request = httpx.Request("GET", "https://example.com/blocked")
    response = httpx.Response(403, request=request)

    class FakeClient:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def get(self, url, headers=None):
            raise httpx.HTTPStatusError("403", request=request, response=response)

    with patch("convmd.core.http.get_client", return_value=FakeClient()):
        assert get_html("https://example.com/blocked") is None
    record = failures.get_failure("https://example.com/blocked")
    assert record is not None
    assert record.category == failures.HTTP_403
    assert record.parallel_retryable


def test_is_mojibake():
    assert failures.is_mojibake("�" * 50 + "abc")
    assert not failures.is_mojibake("正常な日本語のテキストです。" * 20)


# --- 1. Parallel fallback ---


def _web_fetch_payload(full_content="# Title\n\nBody text here."):
    return {
        "content": [
            {
                "type": "text",
                "text": json.dumps(
                    {
                        "results": [
                            {
                                "url": "https://example.com/a",
                                "title": "Example Title",
                                "publish_date": "2026-01-01",
                                "excerpts": ["excerpt"],
                                "full_content": full_content,
                            }
                        ],
                        "errors": [],
                    }
                ),
            }
        ]
    }


def test_parse_web_fetch_result_full_content():
    result = _parse_web_fetch_result("https://example.com/a", _web_fetch_payload())
    assert result is not None
    assert result.title == "Example Title"
    assert "Body text" in result.markdown


def test_parse_web_fetch_result_errors_recorded():
    payload = {
        "content": [
            {"type": "text", "text": json.dumps({"results": [], "errors": ["boom"]})}
        ]
    }
    assert _parse_web_fetch_result("https://example.com/x", payload) is None
    assert failures.get_failure("https://example.com/x") is not None


def test_convert_via_parallel_writes_provenance(tmp_path):
    with patch(
        "convmd.core.parallel_fallback._McpClient.call_tool",
        return_value=_web_fetch_payload(),
    ):
        out = convert_via_parallel("https://example.com/a", tmp_path)
    assert out is not None and out.exists()
    text = out.read_text(encoding="utf-8")
    assert 'extraction: "parallel_web_fetch"' in text
    assert "Parallel web_fetch経由（原典ではない）" in text
    assert "原典URL: https://example.com/a" in text
    assert 'source: "https://example.com/a"' in text


def test_parallel_429_disables_fallback():
    with patch(
        "convmd.core.parallel_fallback._McpClient.call_tool",
        side_effect=ParallelRateLimited("429"),
    ):
        assert fetch_via_parallel("https://example.com/a") is None
    # Latched off: second call must not touch the network again.
    with patch("convmd.core.parallel_fallback._McpClient.call_tool") as mock_call:
        assert fetch_via_parallel("https://example.com/b") is None
        mock_call.assert_not_called()


def test_routing_parallel_fallback_on_empty(tmp_path):
    cfg = RunConfig(target="x", output_dir=tmp_path, parallel_fallback=True)
    parallel_out = tmp_path / "parallel.md"
    parallel_out.write_text("x" * 200, encoding="utf-8")
    with (
        patch("convmd.parsers.general.convert_general_website", return_value=None),
        patch(
            "convmd.core.parallel_fallback.convert_via_parallel",
            return_value=parallel_out,
        ) as mock_parallel,
    ):
        out = routing.dispatch_url("https://example.com/blocked", tmp_path, cfg)
    assert out == parallel_out
    mock_parallel.assert_called_once()


def test_routing_parallel_skipped_for_404(tmp_path):
    cfg = RunConfig(target="x", output_dir=tmp_path)

    def not_found(url, *_a, **_k):
        failures.record_failure(url, failures.HTTP_404, "HTTP 404", 404)

    with (
        patch("convmd.parsers.general.convert_general_website", side_effect=not_found),
        patch("convmd.core.parallel_fallback.convert_via_parallel") as mock_parallel,
        patch("convmd.core.http.get_html", return_value=None),
    ):
        out = routing.dispatch_url("https://example.com/gone", tmp_path, cfg)
    assert out is None
    mock_parallel.assert_not_called()


def test_routing_parallel_disabled_by_flag(tmp_path):
    cfg = RunConfig(target="x", output_dir=tmp_path, parallel_fallback=False)
    with (
        patch("convmd.parsers.general.convert_general_website", return_value=None),
        patch("convmd.core.parallel_fallback.convert_via_parallel") as mock_parallel,
        patch("convmd.core.http.get_html", return_value=None),
    ):
        routing.dispatch_url("https://example.com/blocked", tmp_path, cfg)
    mock_parallel.assert_not_called()


# --- 2. note single article ---

_NOTE_PAYLOAD = {
    "data": {
        "key": "n1234567890ab",
        "name": "テスト記事",
        "body": (
            "<p>本文です。</p>"
            '<figure data-src="https://note.com/other/n/n9999999999zz"></figure>'
            "<table-of-contents></table-of-contents><h2>見出し</h2><p>続き。</p>"
        ),
        "user": {"urlname": "someuser", "nickname": "著者名"},
        "publish_at": "2026-12-01T10:00:00.000+09:00",
        "hashtag_notes": [{"hashtag": {"name": "#歴史"}}],
        "eyecatch": "https://assets.st-note.com/img/x.png",
        "price": 0,
        "is_limited": False,
        "note_url": "https://note.com/someuser/n/n1234567890ab",
    }
}


def test_extract_note_key():
    assert note.extract_note_key("https://note.com/someuser/n/n1234567890ab") == "n1234567890ab"
    assert note.extract_note_key("https://note.com/someuser") is None


def test_convert_note_article(tmp_path):
    with patch("convmd.parsers.sns.note.get_json", return_value=_NOTE_PAYLOAD):
        out = note.convert_note_article(
            "https://note.com/someuser/n/n1234567890ab", tmp_path
        )
    assert out is not None and out.exists()
    text = out.read_text(encoding="utf-8")
    assert "本文です" in text
    assert "https://note.com/other/n/n9999999999zz" in text  # embed kept as link
    assert "table-of-contents" not in text
    assert 'author: "著者名"' in text
    assert '- "歴史"' in text
    assert out.name.startswith("2026-12-01-")


def test_convert_note_article_paid_banner(tmp_path):
    payload = json.loads(json.dumps(_NOTE_PAYLOAD))
    payload["data"]["price"] = 500
    payload["data"]["is_limited"] = True
    with patch("convmd.parsers.sns.note.get_json", return_value=payload):
        out = note.convert_note_article(
            "https://note.com/someuser/n/n1234567890ab", tmp_path
        )
    assert out is not None
    text = out.read_text(encoding="utf-8")
    assert "無料公開部分のみ" in text
    assert "note_price: 500" in text


def test_routing_note_article_vs_creator(tmp_path):
    cfg = RunConfig(target="x", output_dir=tmp_path)
    with (
        patch("convmd.parsers.sns.note.convert_note_article", return_value=tmp_path / "a.md") as m_article,
        patch("convmd.parsers.sns.note.convert_note_com", return_value=tmp_path) as m_creator,
    ):
        routing.dispatch_url("https://note.com/someuser/n/n1234567890ab", tmp_path, cfg)
        routing.dispatch_url("https://note.com/someuser", tmp_path, cfg)
    m_article.assert_called_once()
    m_creator.assert_called_once()


# --- 4. evidence routing ---


def test_sanitize_theme():
    assert sanitize_theme("sources/it/ai_governance") == Path("sources/it/ai_governance")
    assert sanitize_theme("../escape") is None
    assert sanitize_theme("/absolute/path") is None
    assert sanitize_theme("") is None


def test_infer_theme_keywords():
    assert infer_theme("https://example.com/sap-ibp") == Path("sources/sap")
    assert infer_theme("https://example.com/x", "AI CoEの構築") == Path(
        "sources/it/ai_governance"
    )
    assert infer_theme("https://arxiv.org/abs/1234.5678") == Path("sources/academic")
    assert infer_theme("https://example.com/unknown") == Path("sources/misc")


def test_infer_theme_user_rules(tmp_path):
    (tmp_path / ".convmd-evidence.yaml").write_text(
        "阿波説: sources/awa/theory\n", encoding="utf-8"
    )
    assert infer_theme(
        "https://note.com/x/n/n1", "阿波説の証拠", output_dir=tmp_path
    ) == Path("sources/awa/theory")


def test_route_output_to_evidence_explicit(tmp_path):
    produced = tmp_path / "記事.md"
    produced.write_text('---\ntitle: "記事"\n---\n\n本文', encoding="utf-8")
    out = route_output_to_evidence(
        produced, tmp_path, "https://example.com/a", theme="sources/it/ai_governance"
    )
    assert out == tmp_path / "sources/it/ai_governance/記事.md"
    assert out.exists() and not produced.exists()


def test_route_output_to_evidence_collision(tmp_path):
    dest_dir = tmp_path / "sources/misc"
    dest_dir.mkdir(parents=True)
    (dest_dir / "記事.md").write_text("old", encoding="utf-8")
    produced = tmp_path / "記事.md"
    produced.write_text("new", encoding="utf-8")
    out = route_output_to_evidence(
        produced, tmp_path, "https://example.com/a", auto=True
    )
    assert out.name == "記事_2.md"
    assert (dest_dir / "記事.md").read_text(encoding="utf-8") == "old"


def test_route_output_noop_when_off(tmp_path):
    produced = tmp_path / "記事.md"
    produced.write_text("x", encoding="utf-8")
    assert route_output_to_evidence(produced, tmp_path, "https://example.com/a") == produced


# --- CLI wiring ---


def test_cli_flags(tmp_path):
    parser = build_parser()
    args = parser.parse_args(
        [
            "https://example.com/a",
            "--no-parallel-fallback",
            "--evidence-theme",
            "sources/edi",
        ]
    )
    cfg = to_run_config(args, tmp_path)
    assert cfg.parallel_fallback is False
    assert cfg.evidence_theme == "sources/edi"
    args = parser.parse_args(["https://example.com/a", "--evidence-auto"])
    cfg = to_run_config(args, tmp_path)
    assert cfg.parallel_fallback is False  # opt-in only
    assert cfg.evidence_auto is True
