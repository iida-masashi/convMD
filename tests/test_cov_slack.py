"""Extra coverage for integrations/slack.py."""

import json
import logging

import httpx
import pytest

from convmd.integrations import slack


@pytest.fixture
def mock_http(monkeypatch):
    requests: list[httpx.Request] = []
    state = {"status": 200}

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if state.get("raise"):
            raise httpx.ConnectError("boom")
        return httpx.Response(state["status"], text="ok")

    real_client = httpx.Client

    def factory(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return real_client(*args, **kwargs)

    monkeypatch.setattr("convmd.core.http.httpx.Client", factory)
    return requests, state


def test_empty_webhook_makes_no_request(mock_http):
    requests, _ = mock_http
    slack.send_to_slack("", "hello")
    assert requests == []


def test_success_posts_json_text(mock_http, caplog):
    requests, _ = mock_http
    with caplog.at_level(logging.INFO, logger=slack.logger.name):
        slack.send_to_slack("https://hooks.slack.test/T/B/X", "こんにちは")
    assert len(requests) == 1
    req = requests[0]
    assert req.method == "POST"
    assert str(req.url) == "https://hooks.slack.test/T/B/X"
    assert json.loads(req.content) == {"text": "こんにちは"}
    assert "Successfully sent" in caplog.text


@pytest.mark.parametrize("status", [400, 404, 500])
def test_http_error_is_logged_not_raised(mock_http, caplog, status):
    _, state = mock_http
    state["status"] = status
    with caplog.at_level(logging.ERROR, logger=slack.logger.name):
        slack.send_to_slack("https://hooks.slack.test/x", "hi")
    assert "Failed to send message to Slack" in caplog.text
    assert "Successfully" not in caplog.text


def test_network_error_is_swallowed(mock_http, caplog):
    _, state = mock_http
    state["raise"] = True
    with caplog.at_level(logging.ERROR, logger=slack.logger.name):
        slack.send_to_slack("https://hooks.slack.test/x", "hi")
    assert "Failed to send message to Slack" in caplog.text
