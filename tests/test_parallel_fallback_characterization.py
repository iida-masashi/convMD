"""Characterization tests pinning _parse_web_fetch_result behaviour before refactoring."""

import json
import logging

import pytest

from convmd.core import failures, parallel_fallback
from convmd.core.parallel_fallback import ParallelResult, _parse_web_fetch_result

U = "http://x.test/a"


def _res(payload: object) -> dict:
    return {"content": [{"type": "text", "text": json.dumps(payload)}]}


@pytest.mark.parametrize(
    "result",
    [{}, {"content": []}, {"content": "str"}, {"content": [{"type": "image"}]},
     {"content": [{"type": "text", "text": ""}]}, _res([1, 2])],
)
def test_returns_none(result):
    assert _parse_web_fetch_result(U, result) is None


def test_plain_text_payload():
    r = {"content": [{"type": "text", "text": "hello page"}]}
    assert _parse_web_fetch_result(U, r) == ParallelResult(url=U, title="", markdown="hello page")


def test_first_text_item_only():
    r = {"content": ["junk", {"type": "text", "text": "A"}, {"type": "text", "text": "B"}]}
    assert _parse_web_fetch_result(U, r) == ParallelResult(url=U, title="", markdown="A")


def test_errors_without_results_records_failure(caplog):
    errs = ["e1" * 150, "e2", "e3", "e4"]
    seen = []
    orig = failures.record_failure
    failures.record_failure = lambda *a, **k: seen.append(a)  # type: ignore[assignment]
    try:
        with caplog.at_level(logging.WARNING):
            assert _parse_web_fetch_result(U, _res({"errors": errs, "results": []})) is None
    finally:
        failures.record_failure = orig  # type: ignore[assignment]
    detail = "; ".join(str(e)[:200] for e in errs[:3])
    assert seen == [(U, failures.UNKNOWN, f"Parallel web_fetch error: {detail}")]
    assert f"Parallel web_fetch failed for {U}: {detail}" in caplog.text
    assert "e4" not in caplog.text


def test_no_results_no_errors():
    assert _parse_web_fetch_result(U, _res({"results": []})) is None
    assert _parse_web_fetch_result(U, _res({})) is None


def test_full_content_result():
    p = {"results": [{"url": "http://r", "title": "T", "full_content": "body", "publish_date": "d"}]}
    assert _parse_web_fetch_result(U, _res(p)) == ParallelResult("http://r", "T", "body", "d")


def test_excerpts_fallback_and_blank():
    p = {"results": [{"excerpts": ["a", "", None, "b"]}]}
    assert _parse_web_fetch_result(U, _res(p)) == ParallelResult(U, "", "a\n\nb")
    assert _parse_web_fetch_result(U, _res({"results": [{"full_content": "  "}]})) is None
    assert _parse_web_fetch_result(U, _res({"results": [{"excerpts": []}]})) is None


def test_non_dict_first_result():
    assert _parse_web_fetch_result(U, _res({"results": ["str"]})) is None


def test_module_has_helper_state():
    assert parallel_fallback.ENDPOINT
