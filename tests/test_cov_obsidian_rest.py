"""Extra coverage for integrations/obsidian_rest.py."""

import httpx
import pytest

from convmd.integrations.obsidian_rest import export_to_obsidian_api


@pytest.fixture
def mock_http(monkeypatch):
    requests: list[httpx.Request] = []
    state: dict = {"status": 204, "client_kwargs": None}

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if state.get("raise"):
            raise httpx.ConnectError("refused")
        return httpx.Response(state["status"])

    real_client = httpx.Client

    def factory(*args, **kwargs):
        state["client_kwargs"] = dict(kwargs)
        kwargs["transport"] = httpx.MockTransport(handler)
        return real_client(*args, **kwargs)

    monkeypatch.setattr("convmd.integrations.obsidian_rest.httpx.Client", factory)
    return requests, state


def test_missing_file_returns_false_without_request(tmp_path, mock_http):
    requests, _ = mock_http
    assert export_to_obsidian_api(tmp_path / "nope.md", "https://x", "t") is False
    assert requests == []


def test_success_puts_encoded_url_headers_and_body(tmp_path, mock_http):
    requests, state = mock_http
    f = tmp_path / "日本語 note.md"
    f.write_text("# 見出し\n本文", encoding="utf-8")
    ok = export_to_obsidian_api(f, "https://127.0.0.1:27124/", "SECRET", "/Inbox/Sub/")
    assert ok is True
    req = requests[0]
    assert req.method == "PUT"
    assert req.url.raw_path.decode() == ("/vault/Inbox/Sub/%E6%97%A5%E6%9C%AC%E8%AA%9E%20note.md")
    assert req.headers["Authorization"] == "Bearer SECRET"
    assert req.headers["Content-Type"] == "text/markdown"
    assert req.content == f.read_bytes()
    assert state["client_kwargs"] == {"verify": False}


def test_default_folder_is_inbox(tmp_path, mock_http):
    requests, _ = mock_http
    f = tmp_path / "a.md"
    f.write_text("x", encoding="utf-8")
    assert export_to_obsidian_api(f, "https://h", "t") is True
    assert requests[0].url.raw_path.decode() == "/vault/Inbox/a.md"


@pytest.mark.parametrize("status", [401, 404, 500])
def test_http_error_returns_false(tmp_path, mock_http, status):
    _, state = mock_http
    state["status"] = status
    f = tmp_path / "a.md"
    f.write_text("x", encoding="utf-8")
    assert export_to_obsidian_api(f, "https://h", "t") is False


def test_network_error_returns_false(tmp_path, mock_http):
    _, state = mock_http
    state["raise"] = True
    f = tmp_path / "a.md"
    f.write_text("x", encoding="utf-8")
    assert export_to_obsidian_api(f, "https://h", "t") is False
