"""Retry of failed AI steps, HTTP revalidation, batch resume, crawl policy and lazy imports."""

import subprocess
import sys
import threading
from contextlib import contextmanager
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

import pytest

from convmd import pipeline, routing
from convmd.cli_args import RunConfig, build_parser, to_run_config
from convmd.core import batch, cache, failures, http
from convmd.core.crawler import CrawlPolicy, StartGate, crawl_urls
from convmd.core.utils import unique_output_path

TRANSFORM = "convmd.pipeline.transform_markdown_with_gemini"


@contextmanager
def _serve(respond):
    """Run a local server; ``respond(path, headers) -> (status, headers, body)``."""
    seen: list[tuple[str, int, tuple]] = []

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_GET(self):  # noqa: N802
            status, headers, body = respond(self.path, self.headers)
            seen.append((self.path, status, self.client_address))
            self.send_response(status)
            for k, v in headers.items():
                self.send_header(k, v)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", seen
    finally:
        server.shutdown()
        server.server_close()


@pytest.fixture(autouse=True)
def _direct_localhost(monkeypatch):
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    monkeypatch.setenv("CONVMD_NO_PARALLEL", "1")
    for key in ("GEMINI_API_KEY", "GOOGLE_API_KEY"):
        monkeypatch.delenv(key, raising=False)


# --- failed AI steps are retried ---


def _run_ai(cfg, source, results):
    """One run over ``source``; returns (files passed to dispatch, number of AI calls)."""
    with (
        patch("convmd.pipeline.extract_phase", return_value=[source]),
        patch(TRANSFORM, side_effect=results) as ai,
        patch("convmd.pipeline.dispatch_phase") as dispatch,
    ):
        pipeline.run_once(cfg)
    return dispatch.call_args.args[0], ai.call_count


def test_failed_transform_is_retried_until_it_succeeds(tmp_path):
    src = tmp_path / "a.md"
    src.write_text("body", encoding="utf-8")
    done = tmp_path / "a_transformed.md"
    cfg = RunConfig(target="x", output_dir=tmp_path, transform="要約")

    assert _run_ai(cfg, src, [None]) == ([src], 1)  # first failure passes the original on
    assert _run_ai(cfg, src, [None]) == ([], 1)  # retried, but not exported a second time
    assert _run_ai(cfg, src, [done]) == ([done], 1)
    assert _run_ai(cfg, src, [done]) == ([], 0)  # finished: nothing left to do


def test_changed_instruction_reprocesses_unchanged_file(tmp_path):
    src = tmp_path / "a.md"
    src.write_text("body", encoding="utf-8")
    done = tmp_path / "a_transformed.md"
    plain = RunConfig(target="x", output_dir=tmp_path)
    assert _run_ai(plain, src, [])[1] == 0
    for instruction in ("要約", "翻訳"):
        cfg = RunConfig(target="x", output_dir=tmp_path, transform=instruction)
        assert _run_ai(cfg, src, [done]) == ([done], 1)
    assert _run_ai(plain, src, []) == ([], 0)


def test_failed_link_after_transform_is_retried(tmp_path):
    src = tmp_path / "a.md"
    src.write_text("body", encoding="utf-8")
    mid = tmp_path / "a_transformed.md"
    cfg = RunConfig(target="x", output_dir=tmp_path, transform="要約", auto_link=True)
    with patch("convmd.core.transform.apply_obsidian_links", return_value=None):
        assert _run_ai(cfg, src, [mid]) == ([mid], 1)
    assert pipeline.diff_phase([src], cfg) == [src]


def test_database_from_older_version_is_upgraded(tmp_path):
    import sqlite3

    src = tmp_path / "a.md"
    src.write_text("body", encoding="utf-8")
    con = sqlite3.connect(tmp_path / ".convmd.db")
    con.execute(
        "CREATE TABLE fetches (url TEXT PRIMARY KEY, content_hash TEXT, etag TEXT, "
        "last_modified TEXT, fetched_at TEXT, output_path TEXT, body TEXT)"
    )
    con.execute(
        "INSERT INTO fetches (url, content_hash, body) VALUES (?, ?, ?)",
        (str(src), cache.hash_text("body"), "body"),
    )
    con.commit()
    con.close()
    cfg = RunConfig(target="x", output_dir=tmp_path, transform="要約")
    assert pipeline.diff_phase([src], cfg) == []  # assumed processed: no surprise AI cost


def test_transform_runs_in_parallel_and_keeps_order(tmp_path):
    files = [tmp_path / f"{i}.md" for i in range(3)]
    barrier = threading.Barrier(3, timeout=5)  # breaks unless all three run at once

    def fake(path, _instruction):
        barrier.wait()
        return path.with_name(f"{path.stem}_transformed.md")

    cfg = RunConfig(target="x", output_dir=tmp_path, transform="t", workers=3)
    with patch(TRANSFORM, side_effect=fake):
        out = pipeline.transform_phase(files, cfg)
    assert [p.name for p in out] == [f"{i}_transformed.md" for i in range(3)]


# --- stale failures ---


def test_dispatch_forgets_failure_of_an_earlier_attempt(tmp_path):
    url = "https://example.com/back-again"
    failures.record_failure(url, failures.HTTP_404, "404")
    recovered = tmp_path / "p.md"
    with (
        patch("convmd.parsers.general.convert_general_website", return_value=None),
        patch(
            "convmd.core.parallel_fallback.convert_via_parallel", return_value=recovered
        ) as parallel,
    ):
        cfg = RunConfig(target=url, output_dir=tmp_path, parallel_fallback=True)
        assert routing.dispatch_url(url, tmp_path, cfg) == recovered
    parallel.assert_called_once()


# --- prices ---


def test_flash_price_changes_on_new_year():
    model = "gemini-3.8-flash"
    assert pipeline._price_for(model, date(2026, 12, 31)) == (0.75, 3.75)
    assert pipeline._price_for(model, date(2027, 1, 1)) == (1.50, 7.50)
    assert pipeline._price_for("unknown", date(2027, 1, 1)) == (0.0, 0.0)


# --- startup ---


def test_cli_import_and_keyless_embed_load_no_heavy_modules(tmp_path):
    code = (
        "import sys, pathlib, convmd.cli\n"
        "from convmd import pipeline\n"
        "from convmd.cli_args import RunConfig\n"
        f"d = pathlib.Path({str(tmp_path)!r}); f = d / 'a.md'; f.write_text('x')\n"
        "pipeline.embed_phase([f], RunConfig(target='x', output_dir=d))\n"
        "assert not {'google.genai', 'chromadb'} & set(sys.modules)\n"
    )
    subprocess.run([sys.executable, "-c", code], check=True)
    assert not (tmp_path / ".chroma_db").exists()


# --- revalidation ---

PAGE = (
    "<html><head><title>News</title></head><body><article>"
    + "<p>これは十分な長さの本文です。変更がなければ再取得しません。</p>" * 40
    + "</article></body></html>"
).encode()


def _etag_site(state):
    def respond(_path, headers):
        if state["etag"] and headers.get("If-None-Match") == state["etag"]:
            return 304, {"ETag": state["etag"]}, b""
        sent = {"Content-Type": "text/html; charset=utf-8"}
        if state["etag"]:
            sent["ETag"] = state["etag"]
        return 200, sent, state["page"]

    return respond


def _convert(url, out, **options):
    cfg = RunConfig(target=url, output_dir=out, **options)
    files = pipeline.extract_phase(cfg, start_time=float("inf"))
    pipeline.diff_phase(files, cfg)
    return files


def test_unmodified_page_is_not_downloaded_again(tmp_path):
    state = {"etag": '"v1"', "page": PAGE}
    with _serve(_etag_site(state)) as (base, seen):
        first = _convert(f"{base}/news", tmp_path)
        assert _convert(f"{base}/news", tmp_path) == first
        assert [status for _, status, _ in seen] == [200, 304]

        seen.clear()  # other output options, or --no-cache: convert again
        _convert(f"{base}/news", tmp_path, origin_line=True)
        _convert(f"{base}/news", tmp_path, no_cache=True)
        assert 304 not in [status for _, status, _ in seen]

        state.update(etag='"v2"', page=PAGE.replace("本文".encode(), "新しい本文".encode()))
        changed = _convert(f"{base}/news", tmp_path)
        assert "新しい本文" in changed[0].read_text(encoding="utf-8")


def test_edited_or_deleted_output_is_fetched_again(tmp_path):
    with _serve(_etag_site({"etag": '"v1"', "page": PAGE})) as (base, seen):
        (path,) = _convert(f"{base}/news", tmp_path)
        path.write_text(path.read_text(encoding="utf-8") + "memo", encoding="utf-8")
        _convert(f"{base}/news", tmp_path)
        path.unlink()
        _convert(f"{base}/news", tmp_path)
        assert path.exists()
        assert [status for _, status, _ in seen] == [200, 200, 200]


def test_page_without_validators_is_always_fetched(tmp_path):
    with _serve(_etag_site({"etag": None, "page": PAGE})) as (base, seen):
        _convert(f"{base}/news", tmp_path)
        _convert(f"{base}/news", tmp_path)
        assert [status for _, status, _ in seen] == [200, 200]


# --- connection reuse ---


def test_images_of_one_page_share_a_connection(tmp_path):
    from convmd.core.download import process_images

    with _serve(lambda *_: (200, {"Content-Type": "image/png"}, b"img")) as (base, seen):
        md = "\n".join(f"![]({base}/{i}.png)" for i in range(5))
        out = process_images(md, base, tmp_path, max_workers=1)
    assert base not in out
    assert len(seen) == 5 and len({client for _, _, client in seen}) == 1


# --- charset ---


def test_undeclared_or_bogus_charset():
    text = "日本語のページです"
    assert http._resolve_charset("text/html", text.encode("cp932")) == "cp932"
    assert http._resolve_charset("text/html", "café élève".encode("latin-1")) == "utf-8"
    bogus = b'<meta charset="unicode">' + text.encode()
    assert http._resolve_charset("text/html", bogus) == "utf-8"
    assert http._resolve_charset("text/html; charset=nope", b"<meta charset=euc-jp>") == "euc-jp"


# --- batch ---


def _batch_cfg(tmp_path, targets, **options):
    listing = tmp_path / "urls.txt"
    listing.write_text("\n".join(targets), encoding="utf-8")
    out = tmp_path / "out"
    out.mkdir(exist_ok=True)
    return RunConfig(target="", output_dir=out, input_file=listing, **options)


def test_parallel_failure_is_not_hidden_by_another_targets_output(tmp_path):
    written = threading.Event()

    def fake(url, output_dir, _cfg):
        if "good" in url:
            unique_output_path(output_dir, "good", url).write_text("x", encoding="utf-8")
            written.set()
        else:
            assert written.wait(5)  # fails after the other worker wrote its file

    cfg = _batch_cfg(tmp_path, ["https://e.com/bad", "https://e.com/good"], workers=2)
    with patch("convmd.routing.dispatch_url", side_effect=fake):
        files = pipeline.extract_phase(cfg, 0)
    assert [f.name for f in files] == ["good.md"]
    assert batch.read_failed_targets(cfg.output_dir) == ["https://e.com/bad"]


def test_interrupted_batch_resumes_with_the_remaining_targets(tmp_path):
    urls = [f"https://e.com/{i}" for i in range(3)]
    fetched: list[str] = []

    def fake(url, output_dir, _cfg):
        if url == urls[1] and url not in fetched:
            fetched.append(url)
            raise KeyboardInterrupt
        fetched.append(url)
        path = unique_output_path(output_dir, url[-1], url)
        path.write_text("x", encoding="utf-8")
        return path

    cfg = _batch_cfg(tmp_path, urls, workers=1)
    with patch("convmd.routing.dispatch_url", side_effect=fake):
        with pytest.raises(KeyboardInterrupt):
            pipeline.extract_phase(cfg, 0)
        assert batch.read_failed_targets(cfg.output_dir) == urls
        fetched[:] = [urls[1]]

        retry = RunConfig(target="", output_dir=cfg.output_dir, retry_failed=True, workers=1)
        files = pipeline.extract_phase(retry, 0)
    assert fetched == [urls[1], urls[1], urls[2]]  # the finished one is not fetched again
    assert [f.name for f in files] == ["0.md", "1.md", "2.md"]  # ... but still processed
    assert not batch.failed_list_path(cfg.output_dir).exists()


# --- crawler ---


def _site(robots="", links="/a /b /private/x /a#top /logout"):
    body = "".join(f'<a href="{link}">x</a>' for link in links.split()).encode()

    def respond(path, _headers):
        if path == "/robots.txt":
            return (200 if robots else 404), {"Content-Type": "text/plain"}, robots.encode()
        return 200, {"Content-Type": "text/html"}, body

    return respond


def _paths(urls, base):
    return [u.removeprefix(base) for u in urls]


def test_crawl_filters_and_robots():
    with _serve(_site("User-agent: *\nDisallow: /private\nCrawl-delay: 0.0\n")) as (base, _):
        policy = CrawlPolicy(exclude="logout", respect_robots=True)
        assert _paths(crawl_urls(f"{base}/", 1, policy), base) == ["/", "/a", "/b"]
        policy = CrawlPolicy(include="/private/")
        assert _paths(crawl_urls(f"{base}/", 1, policy), base) == ["/", "/private/x"]


def test_crawl_limit_warns(caplog):
    with _serve(_site()) as (base, _):
        assert _paths(crawl_urls(f"{base}/", 1, CrawlPolicy(limit=2)), base) == ["/", "/a"]
    assert "crawl limit of 2" in caplog.text


def test_robots_crawl_delay_is_adopted_and_capped():
    for asked, used in (("2", 2.0), ("86400", 30.0)):
        with _serve(_site(f"User-agent: *\nCrawl-delay: {asked}\n", links="")) as (base, _):
            policy = CrawlPolicy(respect_robots=True)
            crawl_urls(f"{base}/", 1, policy)
        assert policy.delay == used


def test_start_gate_spaces_out_starts():
    with (
        patch("convmd.core.crawler.time.monotonic", return_value=100.0),
        patch("convmd.core.crawler.time.sleep") as sleep,
    ):
        gate = StartGate(2.0)
        for _ in range(3):
            gate.wait()
        StartGate(0).wait()
    assert [c.args[0] for c in sleep.call_args_list] == [2.0, 4.0]


def test_crawl_options_reach_run_config(tmp_path):
    args = build_parser().parse_args(
        ["https://e.com", "--crawl-limit", "5", "--crawl-delay", "1.5"]
        + ["--crawl-include", "/docs/", "--ignore-robots"]
    )
    cfg = to_run_config(args, tmp_path)
    assert (cfg.crawl_limit, cfg.crawl_delay, cfg.crawl_include) == (5, 1.5, "/docs/")
    assert cfg.crawl_exclude is None and cfg.respect_robots is False
    with pytest.raises(SystemExit):
        build_parser().parse_args(["https://e.com", "--crawl-exclude", "("])
