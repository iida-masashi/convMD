"""Same-domain BFS crawler used by --depth option."""

from __future__ import annotations

import logging
import re
import threading
import time
from collections import deque
from dataclasses import dataclass
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

import httpx
from bs4 import BeautifulSoup

from convmd.constants import CRAWL_TIMEOUT, USER_AGENT
from convmd.core.http import get_client

logger = logging.getLogger(__name__)

_ROBOTS_AGENT = "convmd"  # the name matched against robots.txt "User-agent:" lines
_MAX_ROBOTS_DELAY = 30.0  # an absurd Crawl-delay must not stall the run


@dataclass
class CrawlPolicy:
    """Limits for one crawl. The start URL is always kept; the filters apply to links."""

    limit: int = 0  # maximum number of pages, 0 = unlimited
    delay: float = 0.0  # seconds between requests; raised to robots.txt's Crawl-delay
    include: str | None = None  # regex a link must match (searched in the full URL)
    exclude: str | None = None  # regex a link must not match
    respect_robots: bool = False

    def matches(self, url: str) -> bool:
        if self.include and not re.search(self.include, url):
            return False
        return not (self.exclude and re.search(self.exclude, url))


class StartGate:
    """Space out the start of work items that run on several threads."""

    def __init__(self, delay: float) -> None:
        self._delay = delay
        self._lock = threading.Lock()
        self._next = 0.0

    def wait(self) -> None:
        if self._delay <= 0:
            return
        with self._lock:
            now = time.monotonic()
            if self._next > now:
                time.sleep(self._next - now)
            self._next = max(now, self._next) + self._delay


def _load_robots(client: httpx.Client, start_url: str) -> RobotFileParser | None:
    """Fetch robots.txt; None (= no restrictions) when it is missing or unreachable."""
    robots_url = urljoin(start_url, "/robots.txt")
    try:
        response = client.get(robots_url, headers={"User-Agent": USER_AGENT})
    except Exception as e:
        logger.warning(f"Could not read {robots_url}: {e}")
        return None
    if response.status_code != 200:
        return None
    robots = RobotFileParser(robots_url)
    robots.parse(response.text.splitlines())
    return robots


def crawl_urls(start_url: str, max_depth: int, policy: CrawlPolicy | None = None) -> list[str]:
    """BFS crawl restricted to the same domain. Depth 0 returns ``[start_url]`` only.

    ``policy.delay`` is updated in place when robots.txt asks for a longer delay, so the
    caller can pace its own requests the same way.
    """
    if max_depth <= 0:
        return [start_url]
    policy = policy or CrawlPolicy()

    start = urlparse(start_url)._replace(fragment="").geturl()
    base_domain = urlparse(start).netloc
    seen: set[str] = {start}
    queue: deque[tuple[str, int]] = deque([(start, 0)])
    results: list[str] = []
    blocked = 0

    with get_client(timeout=CRAWL_TIMEOUT) as client:
        robots = _load_robots(client, start) if policy.respect_robots else None
        if robots is not None:
            robots_delay = float(robots.crawl_delay(_ROBOTS_AGENT) or 0)
            policy.delay = max(policy.delay, min(robots_delay, _MAX_ROBOTS_DELAY))
        gate = StartGate(policy.delay)

        while queue:
            if policy.limit and len(results) >= policy.limit:
                logger.warning(
                    f"Stopped at the crawl limit of {policy.limit} pages; at least "
                    f"{len(queue)} more were found (raise --crawl-limit, 0 = unlimited)."
                )
                break
            current_url, current_depth = queue.popleft()
            results.append(current_url)

            if current_depth >= max_depth:
                continue

            logger.info(f"Crawling (Depth {current_depth}/{max_depth}): {current_url}")
            gate.wait()
            try:
                response = client.get(current_url, headers={"User-Agent": USER_AGENT})
                if response.status_code != 200 or "text/html" not in response.headers.get(
                    "Content-Type", ""
                ):
                    continue

                soup = BeautifulSoup(response.content, "html.parser")
                for a_tag in soup.find_all("a", href=True):
                    href = a_tag["href"]
                    if isinstance(href, list):
                        href = href[0]
                    parsed = urlparse(urljoin(current_url, str(href)))
                    link = parsed._replace(fragment="").geturl()
                    if (
                        parsed.scheme not in ("http", "https")
                        or parsed.netloc != base_domain
                        or link in seen
                    ):
                        continue
                    seen.add(link)
                    if not policy.matches(link):
                        continue
                    if robots is not None and not robots.can_fetch(_ROBOTS_AGENT, link):
                        blocked += 1
                        continue
                    queue.append((link, current_depth + 1))

            except Exception as e:
                logger.warning(f"Failed to crawl {current_url}: {e}")

    if blocked:
        logger.info(f"Skipped {blocked} link(s) disallowed by robots.txt (see --ignore-robots).")
    logger.info(f"Crawling complete. Found {len(results)} URLs within depth {max_depth}.")
    return results
