"""Extra coverage for integrations/notion.py."""

import json

import httpx
import pytest

from convmd.integrations import notion

SCHEMA = {
    "properties": {
        "名前": {"type": "title"},
        "Source": {"type": "url"},
        "Tags": {"type": "multi_select"},
    }
}


@pytest.fixture
def mock_http(monkeypatch):
    calls: list[httpx.Request] = []
    state: dict = {
        "schema": SCHEMA,
        "schema_status": 200,
        "create_status": 200,
        "patch_status": 200,
    }

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if request.method == "GET":
            return httpx.Response(state["schema_status"], json=state["schema"])
        if request.method == "POST":
            return httpx.Response(state["create_status"], json={"id": "page-1"})
        return httpx.Response(state["patch_status"], json={})

    real_client = httpx.Client

    def factory(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return real_client(*args, **kwargs)

    monkeypatch.setattr("convmd.core.http.httpx.Client", factory)
    return calls, state


def _write(tmp_path, text, name="n.md"):
    p = tmp_path / name
    p.write_text(text, encoding="utf-8")
    return p


def test_paragraphs_to_blocks_skips_blank_chunks():
    blocks = notion._paragraphs_to_blocks("a\n\n\n\n  \n\nb\nc\n\n")
    texts = [b["paragraph"]["rich_text"][0]["text"]["content"] for b in blocks]
    assert texts == ["a", "b\nc"]
    assert notion._paragraphs_to_blocks("") == []


def test_find_title_property():
    assert notion._find_title_property(SCHEMA) == "名前"
    assert notion._find_title_property({"properties": {"a": {"type": "url"}}}) is None
    assert notion._find_title_property({}) is None


def test_missing_file_returns_false(tmp_path, mock_http):
    calls, _ = mock_http
    assert notion.export_to_notion(tmp_path / "x.md", "tok", "db") is False
    assert calls == []


def test_success_payload_shape_and_headers(tmp_path, mock_http):
    calls, _ = mock_http
    f = _write(
        tmp_path,
        '---\ntitle: "Hello"\nsource: "https://e.test/a"\ntags: [a, b]\n---\n\npara1\n\npara2\n',
    )
    assert notion.export_to_notion(f, "TOKEN", "db123") is True
    assert [c.method for c in calls] == ["GET", "POST"]
    assert str(calls[0].url) == f"{notion.NOTION_API_BASE}/databases/db123"
    assert calls[1].headers["Authorization"] == "Bearer TOKEN"
    assert calls[1].headers["Notion-Version"] == notion.NOTION_VERSION
    payload = json.loads(calls[1].content)
    assert payload["parent"] == {"database_id": "db123"}
    assert payload["properties"]["名前"] == {"title": [{"text": {"content": "Hello"}}]}
    assert payload["properties"]["Source"] == {"url": "https://e.test/a"}
    assert payload["properties"]["Tags"] == {"multi_select": [{"name": "a"}, {"name": "b"}]}
    assert len(payload["children"]) == 2


def test_title_falls_back_to_stem_and_unsupported_props_skipped(tmp_path, mock_http):
    calls, state = mock_http
    state["schema"] = {"properties": {"Title": {"type": "title"}, "Source": {"type": "rich_text"}}}
    f = _write(tmp_path, "---\nsource: https://e.test\ntags: [x]\n---\nbody\n", "my-stem.md")
    assert notion.export_to_notion(f, "t", "db") is True
    props = json.loads(calls[1].content)["properties"]
    assert props == {"Title": {"title": [{"text": {"content": "my-stem"}}]}}


def test_no_frontmatter_scalar_tags_ignored(tmp_path, mock_http):
    calls, _ = mock_http
    f = _write(tmp_path, "---\ntitle: T\ntags: single\n---\nbody\n")
    assert notion.export_to_notion(f, "t", "db") is True
    assert "Tags" not in json.loads(calls[1].content)["properties"]


def test_no_title_property_returns_false_before_create(tmp_path, mock_http):
    calls, state = mock_http
    state["schema"] = {"properties": {"Source": {"type": "url"}}}
    f = _write(tmp_path, "body")
    assert notion.export_to_notion(f, "t", "db") is False
    assert [c.method for c in calls] == ["GET"]


def test_schema_http_error_returns_false(tmp_path, mock_http):
    calls, state = mock_http
    state["schema_status"] = 404
    assert notion.export_to_notion(_write(tmp_path, "body"), "t", "db") is False
    assert [c.method for c in calls] == ["GET"]


def test_create_http_error_returns_false(tmp_path, mock_http):
    calls, state = mock_http
    state["create_status"] = 400
    assert notion.export_to_notion(_write(tmp_path, "body"), "t", "db") is False
    assert [c.method for c in calls] == ["GET", "POST"]


def test_long_body_batches_children_via_patch(tmp_path, mock_http):
    calls, _ = mock_http
    body = "\n\n".join(f"p{i}" for i in range(250))
    f = _write(tmp_path, body)
    assert notion.export_to_notion(f, "t", "db") is True
    assert [c.method for c in calls] == ["GET", "POST", "PATCH", "PATCH"]
    assert len(json.loads(calls[1].content)["children"]) == 100
    assert str(calls[2].url) == f"{notion.NOTION_API_BASE}/blocks/page-1/children"
    assert len(json.loads(calls[2].content)["children"]) == 100
    assert len(json.loads(calls[3].content)["children"]) == 50


def test_exactly_100_blocks_needs_no_patch(tmp_path, mock_http):
    calls, _ = mock_http
    f = _write(tmp_path, "\n\n".join(f"p{i}" for i in range(100)))
    assert notion.export_to_notion(f, "t", "db") is True
    assert [c.method for c in calls] == ["GET", "POST"]


def test_patch_http_error_returns_false(tmp_path, mock_http):
    _, state = mock_http
    state["patch_status"] = 500
    f = _write(tmp_path, "\n\n".join(f"p{i}" for i in range(101)))
    assert notion.export_to_notion(f, "t", "db") is False
