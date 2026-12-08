"""国会会議録検索システム (``kokkai.ndl.go.jp/txt/<issueID>``) via the 国会会議録検索システム検索用 API.

The API returns every speech of a meeting under ``meetingRecord[0].speechRecord``
(confirmed against the live API). The viewer pages are JavaScript apps, so the
text is always taken from the API, never from the page.
"""

from __future__ import annotations

import logging
import re
import urllib.parse
from pathlib import Path

from convmd.core.http import get_json
from convmd.parsers.common import save_markdown

logger = logging.getLogger(__name__)

_API = "https://kokkai.ndl.go.jp/api/meeting?issueID={}&recordPacking=json"
_ISSUE_RE = re.compile(r"[0-9]{3}[0-9A-Z]{8,}[0-9]{8}")  # e.g. 121305254X00720240220


def extract_issue_id(url: str) -> str | None:
    p = urllib.parse.urlparse(url)
    for source in (p.path, p.fragment):
        m = _ISSUE_RE.search(source)
        if m:
            return m.group(0)
    return None


def _speech_text(s: str) -> str:
    return re.sub(r"\n{3,}", "\n\n", (s or "").replace("\r\n", "\n").replace("　", " ")).strip()


def convert_kokkai(url: str, output_dir: Path) -> Path | None:
    issue_id = extract_issue_id(url)
    if not issue_id:
        logger.warning(f"Could not find a 会議録ID (issueID) in {url}")
        return None
    data = get_json(_API.format(issue_id))
    records = (data or {}).get("meetingRecord") or []
    if not records:
        logger.error(f"No 会議録 found for {issue_id}")
        return None
    mt = records[0]
    house, name, issue = mt.get("nameOfHouse", ""), mt.get("nameOfMeeting", ""), mt.get("issue", "")
    title = f"{house} {name} {issue}（{mt.get('date', '')}）".strip()
    head = [
        f"- 会議録ID: {issue_id}",
        f"- 国会回次: 第{mt.get('session', '')}回国会",
        f"- 院・会議名: {house} {name} {issue}",
        f"- 開催日: {mt.get('date', '')}",
    ]
    if mt.get("pdfURL"):
        head.append(f"- PDF: {mt['pdfURL']}")
    parts = ["\n".join(head)]
    for sp in sorted(mt.get("speechRecord", []), key=lambda s: s.get("speechOrder", 0)):
        who = sp.get("speaker") or "（不明）"
        extra = " / ".join(x for x in (sp.get("speakerGroup"), sp.get("speakerPosition"), sp.get("speakerRole")) if x)
        heading = f"### {who}" + (f"（{extra}）" if extra else "")
        parts.append(f"{heading}\n\n{_speech_text(sp.get('speech', ''))}")
    return save_markdown(
        title, mt.get("meetingURL") or url, ["kokkai", "diet-record"], "\n\n".join(parts), output_dir,
        published_at=mt.get("date"), extra={"evidence_type": "primary_source"},
    )
