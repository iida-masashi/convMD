"""Extra coverage for the GitHub parser (README / issue / PR / discussion / routing)."""

import base64
from contextlib import contextmanager
from unittest.mock import MagicMock, patch

import pytest

from convmd.parsers.sns import github as gh

_API = "convmd.parsers.sns.github._api"


def _fake_api(routes):
    def api(endpoint):
        path = endpoint.split("?", 1)[0]
        return routes.get(path)

    return api


def test_auth_headers(monkeypatch):
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    assert "Authorization" not in gh._auth_headers()
    monkeypatch.setenv("GITHUB_TOKEN", "tok")
    h = gh._auth_headers()
    assert h["Authorization"] == "Bearer tok"
    assert h["Accept"] == "application/vnd.github+json"


def test_api_calls_get_json_with_headers(monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "tok")
    with patch("convmd.parsers.sns.github.get_json", return_value={"a": 1}) as g:
        assert gh._api("/repos/o/r") == {"a": 1}
    assert g.call_args.args[0] == "https://api.github.com/repos/o/r"
    assert g.call_args.kwargs["headers"]["Authorization"] == "Bearer tok"


def test_readme_missing(tmp_path):
    with patch(_API, return_value=None):
        assert gh.convert_github_readme("o", "r", tmp_path) is None


def test_readme_decode_failure(tmp_path):
    with patch(_API, return_value={"content": 12345}):
        assert gh.convert_github_readme("o", "r", tmp_path) is None


def test_readme_ok(tmp_path):
    content = base64.b64encode("# Hello\n日本語".encode()).decode()
    with patch(_API, return_value={"content": content}):
        out = gh.convert_github_readme("o", "r", tmp_path)
    assert out is not None
    text = out.read_text(encoding="utf-8")
    assert "# Hello" in text and "日本語" in text
    assert "https://github.com/o/r" in text and "readme" in text


def test_comment_block_and_meta_defaults():
    assert gh._comment_block({"created_at": "T"}).startswith("**@?** (T):")
    assert gh._comment_block({"user": None, "body": None, "created_at": "T"}, " X").startswith(
        "**@?** (T) X:\n\n\n\n"
    )
    meta = gh._issue_meta(
        {
            "state": "closed",
            "state_reason": "completed",
            "user": {"login": "u"},
            "created_at": "c",
            "closed_at": "x",
            "labels": [{"name": "bug"}, "str-ignored", {"name": "p1"}],
        }
    )
    assert "- 状態: closed（completed）" in meta
    assert "- クローズ: x" in meta
    assert "- ラベル: bug, p1" in meta
    bare = gh._issue_meta({})
    assert "- 状態: ?" in bare and "@?" in bare
    assert "クローズ" not in bare and "ラベル" not in bare


def test_issue_not_found(tmp_path):
    with patch(_API, return_value=None):
        assert gh.convert_github_issue("o", "r", "1", tmp_path) is None


def test_issue_minimal_defaults_and_comment_cap(tmp_path):
    comments = [{"user": {"login": f"u{i}"}, "body": "b", "created_at": "t"} for i in range(100)]
    routes = {"/repos/o/r/issues/1/comments": comments, "/repos/o/r/issues/1": {"body": None}}
    with patch(_API, side_effect=_fake_api(routes)):
        out = gh.convert_github_issue("o", "r", "1", tmp_path)
    text = out.read_text(encoding="utf-8")
    assert "https://github.com/o/r/issues/1" in text
    assert "## Comments" in text and "**@u99**" in text
    assert "（コメントは先頭 100 件のみ）" in text


def test_issue_no_comments_no_cap(tmp_path):
    routes = {"/repos/o/r/issues/2": {"title": "T", "html_url": "https://x/y", "body": "hi"}}
    with patch(_API, side_effect=_fake_api(routes)):
        out = gh.convert_github_issue("o", "r", "2", tmp_path)
    text = out.read_text(encoding="utf-8")
    assert "## Comments" not in text and "hi" in text and "https://x/y" in text


def test_pull_full(tmp_path):
    base = "/repos/o/r/pulls/5"
    routes = {
        base + "/files": [
            {"filename": "a.py", "status": "modified", "additions": 3, "deletions": 1}
        ],
        base + "/reviews": [
            {"user": {"login": "rv"}, "body": "LGTM", "submitted_at": "S", "state": "APPROVED"},
            {"user": {"login": "x"}, "body": "", "submitted_at": "S2", "state": "COMMENTED"},
        ],
        base + "/comments": [
            {"user": {"login": "ic"}, "body": "nit", "created_at": "C", "path": "a.py"}
        ],
        base: {
            "merged": True,
            "head": {"ref": "feat"},
            "base": {"ref": "main"},
            "additions": 3,
            "deletions": 1,
            "changed_files": 1,
        },
        "/repos/o/r/issues/5/comments": [],
        "/repos/o/r/issues/5": {"title": "PR", "state": "closed"},
    }
    with patch(_API, side_effect=_fake_api(routes)):
        out = gh.convert_github_issue("o", "r", "5", tmp_path, pull=True)
    text = out.read_text(encoding="utf-8")
    assert "/pull/5" in text and "pull-request" in text
    assert "- PR: `feat` → `main`（マージ済み）／ +3 −1／1 ファイル" in text
    assert "## 変更ファイル" in text and "- `a.py` (modified, +3 −1)" in text
    assert "## レビュー" in text and "**@rv** (S) [APPROVED]:" in text
    assert "**@x**" not in text
    assert "## コードへのコメント" in text and "**@ic** (C) `a.py`:" in text


def test_pull_sections_empty_and_open():
    with patch(_API, return_value=None):
        assert gh._pull_sections("o", "r", "1") == ("", "")
    with patch(_API, side_effect=_fake_api({"/repos/o/r/pulls/1": {"state": "open"}})):
        header, rest = gh._pull_sections("o", "r", "1")
    assert "`?` → `?`（open）" in header and "+0 −0／0 ファイル" in header
    assert rest == ""


def test_discussion_requires_token(tmp_path, monkeypatch):
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    with patch("convmd.core.http.get_client") as gc:
        assert gh.convert_github_discussion("o", "r", "1", tmp_path) is None
    gc.assert_not_called()


def _client(resp=None, exc=None):
    client = MagicMock()
    if exc:
        client.post.side_effect = exc
    else:
        client.post.return_value = resp

    @contextmanager
    def cm(*a, **k):
        yield client

    return cm, client


def _resp(payload):
    r = MagicMock()
    r.json.return_value = payload
    return r


def test_discussion_request_error(tmp_path, monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "t")
    cm, _ = _client(exc=RuntimeError("net"))
    with patch("convmd.core.http.get_client", cm):
        assert gh.convert_github_discussion("o", "r", "1", tmp_path) is None


def test_discussion_http_status_error(tmp_path, monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "t")
    r = _resp({})
    r.raise_for_status.side_effect = RuntimeError("401")
    cm, _ = _client(r)
    with patch("convmd.core.http.get_client", cm):
        assert gh.convert_github_discussion("o", "r", "1", tmp_path) is None


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"data": None},
        {"data": {"repository": None}},
        {"data": {"repository": {"discussion": None}}},
    ],
)
def test_discussion_not_found(payload, tmp_path, monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "t")
    cm, _ = _client(_resp(payload))
    with patch("convmd.core.http.get_client", cm):
        assert gh.convert_github_discussion("o", "r", "1", tmp_path) is None


def test_discussion_full(tmp_path, monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "t")
    d = {
        "title": "Q?",
        "body": "body",
        "url": "https://github.com/o/r/discussions/9",
        "createdAt": "CA",
        "author": None,
        "category": {"name": "Q&A"},
        "answer": {"id": "c2"},
        "comments": {
            "nodes": [
                {
                    "id": "c1",
                    "body": "first",
                    "createdAt": "t1",
                    "author": {"login": "a"},
                    "replies": None,
                },
                {
                    "id": "c2",
                    "body": "ans",
                    "createdAt": "t2",
                    "author": {"login": "b"},
                    "replies": {
                        "nodes": [{"body": "l1\nl2", "createdAt": "t3", "author": {"login": "c"}}]
                    },
                },
            ]
        },
    }
    cm, client = _client(_resp({"data": {"repository": {"discussion": d}}}))
    with patch("convmd.core.http.get_client", cm):
        out = gh.convert_github_discussion("o", "r", "9", tmp_path)
    sent = client.post.call_args
    assert sent.kwargs["json"]["variables"] == {"owner": "o", "repo": "r", "num": 9}
    assert sent.kwargs["headers"]["Authorization"] == "Bearer t"
    text = out.read_text(encoding="utf-8")
    assert "- カテゴリ: Q&A" in text and "- 作成者: @?" in text
    assert (
        "**@b** (t2) ✅回答:" in text
        and "**@a** (t1):" in text
        and "✅回答" not in text.split("**@b**")[0]
    )
    assert "> **@c** (t3): l1\n> l2" in text
    assert "discussion" in text


def test_discussion_no_comments_default_url(tmp_path, monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "t")
    d = {"title": "T", "body": None}
    cm, _ = _client(_resp({"data": {"repository": {"discussion": d}}}))
    with patch("convmd.core.http.get_client", cm):
        out = gh.convert_github_discussion("o", "r", "3", tmp_path)
    text = out.read_text(encoding="utf-8")
    assert "## Comments" not in text
    assert "https://github.com/o/r/discussions/3" in text


@pytest.mark.parametrize(
    "url, target, args, kwargs",
    [
        ("https://github.com/o/r/issues/12?x=1#c", "convert_github_issue", ("o", "r", "12"), {}),
        (
            "https://github.com/o/r/pull/7/files",
            "convert_github_issue",
            ("o", "r", "7"),
            {"pull": True},
        ),
        ("https://github.com/o/r/discussions/4", "convert_github_discussion", ("o", "r", "4"), {}),
        ("https://github.com/o/r/", "convert_github_readme", ("o", "r"), {}),
        ("http://github.com/o/r", "convert_github_readme", ("o", "r"), {}),
    ],
)
def test_convert_github_routing(url, target, args, kwargs, tmp_path):
    with patch.object(gh, target, return_value="RES") as m:
        assert gh.convert_github(url, tmp_path) == "RES"
    m.assert_called_once_with(*args, tmp_path, **kwargs)


def test_convert_github_unrecognized(tmp_path):
    assert gh.convert_github("https://github.com/o/r/actions", tmp_path) is None
    assert gh.convert_github("https://github.com/o", tmp_path) is None
