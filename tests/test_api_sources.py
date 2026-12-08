from urllib.parse import urlparse

from convmd.parsers.media import arxiv, egov, kokkai
from convmd.parsers.sns import bluesky, github, mastodon
from convmd import routing


def _read(p):
    return p.read_text(encoding="utf-8")


def _body(p):
    """Text after the frontmatter (the title also repeats the post text)."""
    return _read(p).split("---\n", 2)[2]


# ------------------------------------------------------------------ Bluesky
def _bsky_post(handle, text, rkey="a"):
    return {
        "author": {"handle": handle, "displayName": handle.upper()},
        "record": {"text": text, "createdAt": "2026-12-01T00:00:00Z"},
        "likeCount": 2,
        "repostCount": 1,
        "replyCount": 1,
        "embed": {"$type": "app.bsky.embed.images#view", "images": [{"alt": "図"}]},
    }


def test_bluesky_thread_with_parent_and_nested_replies(tmp_path, monkeypatch):
    def fake(url, **_):
        if "resolveHandle" in url:
            return {"did": "did:plc:abc"}
        assert "getPostThread" in url and "at%3A%2F%2Fdid%3Aplc%3Aabc%2Fapp.bsky.feed.post%2F3kxyz" in url
        return {
            "thread": {
                "post": _bsky_post("alice.test", "本文"),
                "parent": {"post": _bsky_post("bob.test", "親投稿")},
                "replies": [
                    {"post": _bsky_post("carol.test", "返信1"), "replies": [{"post": _bsky_post("dan.test", "返信1-1")}]},
                    {"$type": "blocked"},
                ],
            }
        }

    monkeypatch.setattr(bluesky, "get_json", fake)
    out = bluesky.convert_bluesky("https://bsky.app/profile/alice.test/post/3kxyz", tmp_path)
    md = _body(out)
    assert "## 返信先" in md and "親投稿" in md
    assert "## 投稿" in md and "本文" in md and "（画像: 図）" in md
    assert "返信1" in md and "  " in md.split("返信1-1")[0].splitlines()[-1] + "  "
    assert md.index("親投稿") < md.index("本文") < md.index("返信1")


def test_bluesky_unresolvable_handle_returns_none(tmp_path, monkeypatch):
    monkeypatch.setattr(bluesky, "get_json", lambda *_a, **_k: None)
    assert bluesky.convert_bluesky("https://bsky.app/profile/x.test/post/abc", tmp_path) is None
    assert bluesky.convert_bluesky("https://bsky.app/profile/x.test", tmp_path) is None


# ------------------------------------------------------------------ Mastodon
def _toot(i, text, reply_to=None):
    return {
        "id": i, "content": f"<p>{text}</p>", "created_at": "2026-12-01T00:00:00Z",
        "account": {"acct": "u@example.social", "display_name": "U"}, "in_reply_to_id": reply_to,
        "url": f"https://example.social/@u/{i}", "media_attachments": [],
    }


def test_mastodon_thread(tmp_path, monkeypatch):
    def fake(url, **_):
        if url.endswith("/context"):
            return {"ancestors": [_toot("100000", "親")], "descendants": [_toot("100002", "子", "100001"), _toot("100003", "孫", "100002")]}
        return _toot("100001", "本題")

    monkeypatch.setattr(mastodon, "get_json", fake)
    out = mastodon.convert_mastodon("https://example.social/@u/100001", tmp_path)
    md = _body(out)
    assert md.index("親") < md.index("本題") < md.index("子") < md.index("孫")
    assert "## 返信先" in md and "## 返信" in md


def test_mastodon_url_detection():
    assert mastodon.is_mastodon_status_url(urlparse("https://mstdn.jp/@user/112233445566778899"))
    assert mastodon.is_mastodon_status_url(urlparse("https://x.example/users/u/statuses/123456"))
    assert not mastodon.is_mastodon_status_url(urlparse("https://medium.com/@user/some-article-abc123"))
    assert not mastodon.is_mastodon_status_url(urlparse("https://example.com/@user"))


# ------------------------------------------------------------------ e-Gov
def _n(tag, *children, **attr):
    return {"tag": tag, "attr": attr, "children": list(children)}


def test_egov_law_tree_to_markdown():
    law = _n(
        "Law",
        _n("LawNum", "昭和二十二年法律第四十九号"),
        _n(
            "LawBody",
            _n("LawTitle", "労働基準法"),
            _n(
                "MainProvision",
                _n(
                    "Chapter", _n("ChapterTitle", "第一章　総則"),
                    _n(
                        "Article", _n("ArticleCaption", "（労働条件の原則）"), _n("ArticleTitle", "第一条"),
                        _n("Paragraph", _n("ParagraphNum", ""), _n("ParagraphSentence", _n("Sentence", "労働条件は、労働者が人たるに値する生活を営むための必要を充たすべきものでなければならない。"))),
                    ),
                    _n(
                        "Article", _n("ArticleTitle", "第二条"),
                        _n("Paragraph", _n("ParagraphNum", "２"), _n("ParagraphSentence", _n("Sentence", "本文")),
                           _n("Item", _n("ItemTitle", "一"), _n("ItemSentence", _n("Sentence", "号の文")))),
                    ),
                ),
            ),
            _n("SupplProvision", _n("SupplProvisionLabel", "附　則"), _n("Article", _n("ArticleTitle", "第一条"), _n("Paragraph", _n("ParagraphNum", ""), _n("ParagraphSentence", _n("Sentence", "施行期日"))))),
        ),
    )
    md = egov.law_tree_to_markdown(law)
    assert md.startswith("昭和二十二年法律第四十九号")
    assert "## 第一章　総則" in md
    assert "#### 第一条　（労働条件の原則）" in md
    assert "２ 本文" in md and "- 一 号の文" in md
    assert "## 附　則" in md and "施行期日" in md


def test_egov_convert_uses_json_tree(tmp_path, monkeypatch):
    tree = _n("Law", _n("LawNum", "令和一年法律第一号"), _n("LawBody", _n("MainProvision", _n("Article", _n("ArticleTitle", "第一条"), _n("Paragraph", _n("ParagraphNum", ""), _n("ParagraphSentence", _n("Sentence", "条文")))))))
    data = {
        "law_info": {"law_id": "999AC0000000001", "law_num": "令和一年法律第一号", "promulgation_date": "2019-05-01"},
        "revision_info": {"law_title": "テスト法", "amendment_enforcement_date": "2026-01-01"},
        "law_full_text": tree,
    }
    seen = {}
    monkeypatch.setattr(egov, "get_json", lambda url, **_: seen.setdefault("url", url) and data)
    out = egov.convert_egov("https://laws.e-gov.go.jp/law/999AC0000000001/20260101", tmp_path)
    assert "response_format=json" in seen["url"] and "999AC0000000001" in seen["url"]
    md = _read(out)
    assert "法令番号: 令和一年法律第一号" in md and "条文" in md and "primary_source" in md


# ------------------------------------------------------------------ Kokkai
def test_kokkai_issue_id_and_conversion(tmp_path, monkeypatch):
    assert kokkai.extract_issue_id("https://kokkai.ndl.go.jp/txt/121305254X00720240220") == "121305254X00720240220"
    assert kokkai.extract_issue_id("https://kokkai.ndl.go.jp/#/detail?minId=121305254X00720240220&spkNum=3") == "121305254X00720240220"
    assert kokkai.extract_issue_id("https://kokkai.ndl.go.jp/") is None
    data = {
        "meetingRecord": [{
            "issueID": "121305254X00720240220", "session": 213, "nameOfHouse": "衆議院", "nameOfMeeting": "本会議",
            "issue": "第7号", "date": "2024-02-20", "meetingURL": "https://kokkai.ndl.go.jp/txt/121305254X00720240220",
            "pdfURL": "https://kokkai.ndl.go.jp/img/121305254X00720240220",
            "speechRecord": [
                {"speechOrder": 1, "speaker": "甲野太郎", "speakerGroup": "自民党", "speakerPosition": "議員", "speech": "○甲野\r\n発言です。"},
                {"speechOrder": 0, "speaker": "会議録情報", "speech": "令和六年二月二十日"},
            ],
        }]
    }
    monkeypatch.setattr(kokkai, "get_json", lambda *_a, **_k: data)
    md = _read(kokkai.convert_kokkai("https://kokkai.ndl.go.jp/txt/121305254X00720240220", tmp_path))
    assert "衆議院 本会議 第7号" in md and "第213回国会" in md
    assert md.index("会議録情報") < md.index("甲野太郎")  # ordered by speechOrder
    assert "### 甲野太郎（自民党 / 議員）" in md and "\r" not in md.split("---", 2)[-1]


# ------------------------------------------------------------------ arXiv
def test_arxiv_reference_split_and_captions():
    body = "\n".join(["# Title", *["text"] * 30, "Figure 1: The Transformer model architecture overview.", *["more"] * 30, "## References", "[1] A. B. 2020.", "[2] C. D. 2021."])
    main, refs = arxiv.split_references(body)
    assert refs.startswith("[1] A. B.") and "References" not in main
    assert arxiv.collect_captions(main) == ["Figure 1: The Transformer model architecture overview."]
    # a heading near the top (table of contents) is not a reference list
    toc = "\n".join(["References", *["x"] * 50])
    assert arxiv.split_references(toc) == (toc, "")


def test_arxiv_convert_assembles_sections(tmp_path, monkeypatch):
    atom = (
        '<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>Attention\n Is All</title><summary> 要旨 </summary>'
        "<published>2017-06-12T00:00:00Z</published><author><name>A. Vaswani</name></author>"
        '<category term="cs.CL"/></entry></feed>'
    )
    monkeypatch.setattr(arxiv, "get_html", lambda *_a, **_k: atom)
    monkeypatch.setattr(arxiv, "download_binary", lambda url, dest, **_: dest.write_bytes(b"%PDF") or True)
    text = "\n".join(["# Attention", *["l"] * 20, "Table 1: Maximum path lengths per layer type.", *["l"] * 20, "References", "[1] ref"])
    monkeypatch.setattr(arxiv, "_convert_to_markdown_text", lambda p: text)
    out = arxiv.convert_arxiv("https://arxiv.org/pdf/1706.03762v7", tmp_path)
    md = _read(out)
    assert "Attention Is All" in md and "著者: A. Vaswani" in md and "分類: cs.CL" in md
    assert "## Abstract" in md and "## 図表キャプション" in md and "## 参考文献" in md
    assert "https://arxiv.org/abs/1706.03762v7" in md


# ------------------------------------------------------------------ GitHub
def test_github_pull_request_includes_reviews_and_files(tmp_path, monkeypatch):
    def fake(endpoint):
        if endpoint.endswith("/issues/5"):
            return {"title": "T", "state": "closed", "user": {"login": "a"}, "created_at": "d", "labels": [{"name": "bug"}], "body": "説明", "html_url": "https://github.com/o/r/pull/5"}
        if endpoint.endswith("/pulls/5"):
            return {"head": {"ref": "feat"}, "base": {"ref": "main"}, "merged": True, "additions": 3, "deletions": 1, "changed_files": 1}
        if "/pulls/5/files" in endpoint:
            return [{"filename": "a.py", "status": "modified", "additions": 3, "deletions": 1}]
        if "/pulls/5/reviews" in endpoint:
            return [{"user": {"login": "r"}, "body": "LGTM", "state": "APPROVED", "submitted_at": "d2"}, {"user": {"login": "x"}, "body": "", "state": "COMMENTED"}]
        if "/pulls/5/comments" in endpoint:
            return [{"user": {"login": "r"}, "body": "ここ", "path": "a.py", "created_at": "d3"}]
        if endpoint.endswith(("/issues/5/comments?per_page=100",)):
            return [{"user": {"login": "c"}, "body": "コメント", "created_at": "d4"}]
        return None

    monkeypatch.setattr(github, "_api", fake)
    md = _read(github.convert_github("https://github.com/o/r/pull/5", tmp_path))
    assert "`feat` → `main`（マージ済み）" in md and "ラベル: bug" in md
    assert "## 変更ファイル" in md and "`a.py`" in md
    assert "[APPROVED]" in md and "LGTM" in md and "COMMENTED" not in md
    assert "## コードへのコメント" in md and "コメント" in md


def test_github_discussion_requires_token(tmp_path, monkeypatch):
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    assert github.convert_github("https://github.com/o/r/discussions/3", tmp_path) is None


# ------------------------------------------------------------------ routing
def test_routes_pick_new_parsers(monkeypatch):
    def chosen(url):
        p = urlparse(url)
        for pred, handler in routing._routes():
            if pred(p):
                return handler
        return None

    calls = []
    monkeypatch.setattr(routing, "_dynamic_call", lambda module, func, *a, **k: calls.append((module, func)))
    cfg = type("C", (), {})()
    for url, expected in [
        ("https://bsky.app/profile/a.test/post/abc", "convert_bluesky"),
        ("https://arxiv.org/abs/1706.03762", "convert_arxiv"),
        ("https://laws.e-gov.go.jp/law/322AC0000000049", "convert_egov"),
        ("https://kokkai.ndl.go.jp/txt/121305254X00720240220", "convert_kokkai"),
        ("https://mstdn.jp/@user/112233445566778899", "convert_mastodon"),
        ("https://github.com/o/r/discussions/1", "convert_github"),
    ]:
        calls.clear()
        h = chosen(url)
        assert h is not None
        h(url, urlparse(url), None, cfg)
        assert calls and calls[-1][1] == expected, (url, calls)
