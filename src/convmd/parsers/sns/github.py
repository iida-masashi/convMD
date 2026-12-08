"""GitHub repository / issue / pull request / discussion fetcher via the REST and GraphQL APIs."""

from __future__ import annotations

import base64
import logging
import os
import re
from pathlib import Path
from typing import Any

from convmd.core.http import get_json
from convmd.core.utils import generate_frontmatter, sanitize_filename, unique_output_path

logger = logging.getLogger(__name__)

_MAX_PAGE = 100


def _auth_headers() -> dict[str, str]:
    token = os.environ.get("GITHUB_TOKEN")
    headers = {"Accept": "application/vnd.github+json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _api(endpoint: str) -> Any | None:
    return get_json(f"https://api.github.com{endpoint}", headers=_auth_headers())


def _save_md(title: str, url: str, tags: list[str], body: str, output_dir: Path) -> Path:
    fm = generate_frontmatter(title, url, tags=tags)
    safe = sanitize_filename(title)
    path = unique_output_path(output_dir, safe, url)
    path.write_text(fm + body, encoding="utf-8")
    logger.info(f"Saved GitHub content to {path}")
    return path


def convert_github_readme(owner: str, repo: str, output_dir: Path) -> Path | None:
    data = _api(f"/repos/{owner}/{repo}/readme")
    if not data:
        return None
    try:
        content = base64.b64decode(data.get("content", "")).decode("utf-8", errors="replace")
    except Exception as e:
        logger.error(f"Failed to decode README for {owner}/{repo}: {e}")
        return None
    title = f"{owner}/{repo} README"
    url = f"https://github.com/{owner}/{repo}"
    return _save_md(title, url, ["github", "readme"], content, output_dir)


def _comment_block(c: dict, extra: str = "") -> str:
    author = (c.get("user") or {}).get("login", "?")
    body = c.get("body", "") or ""
    return f"**@{author}** ({c.get('created_at')}){extra}:\n\n{body}\n\n---\n\n"


def _issue_meta(issue: dict) -> str:
    labels = ", ".join(lb.get("name", "") for lb in issue.get("labels", []) if isinstance(lb, dict))
    state = f"- 状態: {issue.get('state', '?')}"
    if issue.get("state_reason"):
        state += f"（{issue['state_reason']}）"
    rows = [
        state,
        f"- 作成者: @{(issue.get('user') or {}).get('login', '?')}",
        f"- 作成: {issue.get('created_at', '')}",
    ]
    if issue.get("closed_at"):
        rows.append(f"- クローズ: {issue['closed_at']}")
    if labels:
        rows.append(f"- ラベル: {labels}")
    return "\n".join(rows) + "\n"


def _pull_sections(owner: str, repo: str, num: str) -> tuple[str, str]:
    """PR-only parts: (header bullet, sections) — merge state, changed files, reviews, inline comments."""
    base_path = f"/repos/{owner}/{repo}/pulls/{num}"
    pr = _api(base_path) or {}
    header = ""
    if pr:
        head = (pr.get("head") or {}).get("ref", "?")
        base = (pr.get("base") or {}).get("ref", "?")
        state = "マージ済み" if pr.get("merged") else pr.get("state", "?")
        header = (
            f"- PR: `{head}` → `{base}`（{state}）／ +{pr.get('additions', 0)} −{pr.get('deletions', 0)}"
            f"／{pr.get('changed_files', 0)} ファイル\n"
        )
    out: list[str] = []
    files = _api(f"{base_path}/files?per_page={_MAX_PAGE}") or []
    if files:
        out.append("## 変更ファイル\n\n")
        out += [
            f"- `{f.get('filename')}` ({f.get('status')}, +{f.get('additions', 0)} −{f.get('deletions', 0)})\n"
            for f in files
        ]
        out.append("\n")
    reviews = [r for r in (_api(f"{base_path}/reviews?per_page={_MAX_PAGE}") or []) if r.get("body")]
    if reviews:
        out.append("## レビュー\n\n")
        out += [_comment_block({**r, "created_at": r.get("submitted_at")}, f" [{r.get('state')}]") for r in reviews]
    inline = _api(f"{base_path}/comments?per_page={_MAX_PAGE}") or []
    if inline:
        out.append("## コードへのコメント\n\n")
        out += [_comment_block(c, f" `{c.get('path')}`") for c in inline]
    return header, "".join(out)


def convert_github_issue(
    owner: str, repo: str, num: str, output_dir: Path, *, pull: bool = False
) -> Path | None:
    issue = _api(f"/repos/{owner}/{repo}/issues/{num}")
    if not issue:
        return None
    title = f"{owner}/{repo}#{num}: {issue.get('title', '')}"
    kind = "pull" if pull else "issues"
    url = issue.get("html_url", f"https://github.com/{owner}/{repo}/{kind}/{num}")
    meta = _issue_meta(issue)
    pr_rest = ""
    if pull:
        pr_header, pr_rest = _pull_sections(owner, repo, num)
        meta += pr_header
    body_parts = [f"# {issue.get('title', '')}\n\n", meta, "\n", issue.get("body", "") or "", "\n\n", pr_rest]

    comments = _api(f"/repos/{owner}/{repo}/issues/{num}/comments?per_page={_MAX_PAGE}") or []
    if comments:
        body_parts.append("## Comments\n\n")
        body_parts += [_comment_block(c) for c in comments]
        if len(comments) >= _MAX_PAGE:
            body_parts.append(f"（コメントは先頭 {_MAX_PAGE} 件のみ）\n")

    return _save_md(title, url, ["github", "pull-request" if pull else "issue"], "".join(body_parts), output_dir)


_DISCUSSION_QUERY = """
query($owner:String!, $repo:String!, $num:Int!) {
  repository(owner:$owner, name:$repo) {
    discussion(number:$num) {
      title body url createdAt author { login } category { name } answer { id }
      comments(first:50) { nodes { id body createdAt author { login }
        replies(first:20) { nodes { body createdAt author { login } } } } }
    }
  }
}"""


def convert_github_discussion(owner: str, repo: str, num: str, output_dir: Path) -> Path | None:
    """Discussions exist only in the GraphQL API, which requires a token (``GITHUB_TOKEN``)."""
    token = os.environ.get("GITHUB_TOKEN")
    if not token:
        logger.error("GitHub Discussions need GITHUB_TOKEN (the GraphQL API rejects anonymous requests)")
        return None
    from convmd.core.http import get_client

    try:
        with get_client(timeout=30.0) as client:
            r = client.post(
                "https://api.github.com/graphql",
                json={"query": _DISCUSSION_QUERY, "variables": {"owner": owner, "repo": repo, "num": int(num)}},
                headers={"Authorization": f"Bearer {token}"},
            )
            r.raise_for_status()
            d = ((r.json().get("data") or {}).get("repository") or {}).get("discussion")
    except Exception as e:
        logger.error(f"Failed to fetch discussion {owner}/{repo}#{num}: {e}")
        return None
    if not d:
        logger.error(f"Discussion not found (or no access): {owner}/{repo}#{num}")
        return None

    def login(x: dict) -> str:
        return (x.get("author") or {}).get("login", "?")

    answer_id = (d.get("answer") or {}).get("id")
    parts = [
        f"# {d['title']}\n\n",
        f"- カテゴリ: {(d.get('category') or {}).get('name', '')}\n"
        f"- 作成者: @{login(d)}\n- 作成: {d.get('createdAt')}\n\n",
        (d.get("body") or "") + "\n\n",
    ]
    nodes = (d.get("comments") or {}).get("nodes", [])
    if nodes:
        parts.append("## Comments\n\n")
    for c in nodes:
        mark = " ✅回答" if c.get("id") == answer_id else ""
        parts.append(f"**@{login(c)}** ({c.get('createdAt')}){mark}:\n\n{c.get('body', '')}\n\n")
        for rep in (c.get("replies") or {}).get("nodes", []):
            body = (rep.get("body") or "").replace("\n", "\n> ")
            parts.append(f"> **@{login(rep)}** ({rep.get('createdAt')}): {body}\n\n")
        parts.append("---\n\n")
    url = d.get("url") or f"https://github.com/{owner}/{repo}/discussions/{num}"
    return _save_md(
        f"{owner}/{repo} Discussion #{num}: {d['title']}", url, ["github", "discussion"], "".join(parts), output_dir
    )


def convert_github(url: str, output_dir: Path) -> Path | None:
    """Route github.com URLs to README / issue / pull request / discussion handlers."""
    clean_url = url.split("?", 1)[0].split("#", 1)[0]
    issue_m = re.match(r"https?://github\.com/([^/]+)/([^/]+)/issues/(\d+)", clean_url)
    if issue_m:
        return convert_github_issue(issue_m.group(1), issue_m.group(2), issue_m.group(3), output_dir)

    pr_m = re.match(r"https?://github\.com/([^/]+)/([^/]+)/pull/(\d+)", clean_url)
    if pr_m:
        return convert_github_issue(pr_m.group(1), pr_m.group(2), pr_m.group(3), output_dir, pull=True)

    disc_m = re.match(r"https?://github\.com/([^/]+)/([^/]+)/discussions/(\d+)", clean_url)
    if disc_m:
        return convert_github_discussion(disc_m.group(1), disc_m.group(2), disc_m.group(3), output_dir)

    repo_m = re.match(r"https?://github\.com/([^/]+)/([^/]+)/?$", clean_url)
    if repo_m:
        return convert_github_readme(repo_m.group(1), repo_m.group(2), output_dir)

    logger.warning(f"Unrecognized GitHub URL shape: {url}")
    return None
