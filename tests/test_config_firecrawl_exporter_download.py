"""Gap-filling tests: config, firecrawl_fallback, json_exporter, download."""

import json
import sys
import types
from unittest.mock import MagicMock, patch

import pytest
import yaml

from convmd import config
from convmd.core import download, firecrawl_fallback
from convmd.core.frontmatter import parse_frontmatter
from convmd.exporters.json_exporter import JsonExporter

# --- config.get_output_dir ---


def test_get_output_dir_override_wins_over_env(tmp_path, monkeypatch):
    monkeypatch.setenv("CONVMD_OUTPUT_DIR", str(tmp_path / "env"))
    out = config.get_output_dir(tmp_path / "ovr")
    assert out == (tmp_path / "ovr").resolve()
    assert out.is_dir()


def test_get_output_dir_env_then_cwd_default(tmp_path, monkeypatch):
    monkeypatch.setenv("CONVMD_OUTPUT_DIR", str(tmp_path / "env"))
    assert config.get_output_dir() == (tmp_path / "env").resolve()
    monkeypatch.delenv("CONVMD_OUTPUT_DIR")
    monkeypatch.chdir(tmp_path)
    assert config.get_output_dir(create=False) == (tmp_path / "output").resolve()
    assert not (tmp_path / "output").exists()


# --- config.resolve_default_search_dir ---


def test_search_dir_override(tmp_path):
    target = tmp_path / "s"
    assert config.resolve_default_search_dir(str(target)) == target.resolve()
    assert not target.exists()
    assert config.resolve_default_search_dir(target, create=True).is_dir()


def _yaml(monkeypatch, data):
    monkeypatch.setattr("convmd.config_file.load_config", lambda *a, **k: data)


def test_search_dir_prefers_vault_over_output_dir(tmp_path, monkeypatch):
    _yaml(monkeypatch, {"obsidian_vault": str(tmp_path / "v"), "output_dir": str(tmp_path / "o")})
    assert config.resolve_default_search_dir(create=True) == (tmp_path / "v").resolve()
    assert (tmp_path / "v").is_dir()


def test_search_dir_uses_yaml_output_dir(tmp_path, monkeypatch):
    _yaml(monkeypatch, {"output_dir": str(tmp_path / "o")})
    assert config.resolve_default_search_dir() == (tmp_path / "o").resolve()
    assert not (tmp_path / "o").exists()
    assert config.resolve_default_search_dir(create=True).is_dir()


def test_search_dir_falls_back_to_env_default(tmp_path, monkeypatch):
    _yaml(monkeypatch, {})
    monkeypatch.setenv("CONVMD_OUTPUT_DIR", str(tmp_path / "env"))
    assert config.resolve_default_search_dir() == (tmp_path / "env").resolve()


# --- firecrawl_fallback ---


def test_firecrawl_is_available_reflects_env(monkeypatch):
    monkeypatch.delenv("FIRECRAWL_API_KEY", raising=False)
    assert firecrawl_fallback.is_available() is False
    monkeypatch.setenv("FIRECRAWL_API_KEY", "k")
    assert firecrawl_fallback.is_available() is True


def _fake_firecrawl(monkeypatch, client):
    mod = types.ModuleType("firecrawl")
    mod.Firecrawl = lambda: client  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "firecrawl", mod)


def test_firecrawl_returns_raw_html(monkeypatch):
    client = MagicMock()
    client.scrape.return_value = MagicMock(raw_html="<html>ok</html>")
    _fake_firecrawl(monkeypatch, client)
    assert firecrawl_fallback.get_html_with_firecrawl("https://e.com", 12.7) == "<html>ok</html>"
    # Firecrawl v2 takes the timeout in milliseconds (minimum 1000); convMD works in seconds.
    assert client.scrape.call_args.kwargs == {"formats": ["rawHtml"], "timeout": 12700}


def test_firecrawl_empty_html_returns_none(monkeypatch):
    client = MagicMock()
    client.scrape.return_value = MagicMock(raw_html="")
    _fake_firecrawl(monkeypatch, client)
    assert firecrawl_fallback.get_html_with_firecrawl("https://e.com", 5) is None


def test_firecrawl_exception_returns_none(monkeypatch):
    client = MagicMock()
    client.scrape.side_effect = RuntimeError("boom")
    _fake_firecrawl(monkeypatch, client)
    assert firecrawl_fallback.get_html_with_firecrawl("https://e.com", 5) is None


def test_firecrawl_not_installed_returns_none(monkeypatch):
    monkeypatch.setitem(sys.modules, "firecrawl", None)  # makes `import firecrawl` raise
    assert firecrawl_fallback.get_html_with_firecrawl("https://e.com", 5) is None


# --- json_exporter ---


def test_parse_frontmatter_without_block_returns_text_unchanged():
    assert parse_frontmatter("just body") == ({}, "just body")


def test_parse_frontmatter_falls_back_to_regex_on_invalid_yaml():
    text = '---\ntitle: "A: b"\nbad: [unclosed\nurl: x: y: {\ntags: [a, b]\nempty: []\n---\nbody'
    with patch("convmd.core.frontmatter.yaml.safe_load", side_effect=yaml.YAMLError):
        fm, body = parse_frontmatter(text)
    assert fm["title"] == "A: b"
    assert fm["bad"] == "[unclosed"
    assert fm["tags"] == ["a", "b"]
    assert fm["empty"] == []
    assert body == "body"


def test_parse_frontmatter_regex_fallback_bad_json_quote_and_non_dict_yaml():
    # A non-dict YAML document also routes to the regex fallback.
    fm, _ = parse_frontmatter('---\n- just\n- a list\n---\nb')
    assert fm == {}
    with patch("convmd.core.frontmatter.yaml.safe_load", side_effect=yaml.YAMLError):
        fm, _ = parse_frontmatter('---\ntitle: "bad \\q"\n---\nb')
    assert fm["title"] == "bad \\q"


def test_json_exporter_builds_records_and_skips_unreadable(tmp_path):
    a = tmp_path / "a.md"
    a.write_text(
        '---\ntitle: "T"\nsource: https://e.com\npublished_at: 2026-01-02\ntags: [x, y]\n---\nbody A',
        encoding="utf-8",
    )
    b = tmp_path / "b.md"
    b.write_text("no frontmatter", encoding="utf-8")
    missing = tmp_path / "missing.md"
    out = JsonExporter().export([a, b, missing], tmp_path)
    assert out == tmp_path / "export.json"
    recs = json.loads(out.read_text(encoding="utf-8"))
    assert [r["title"] for r in recs] == ["T", "b"]
    assert recs[0]["source"] == "https://e.com"
    assert recs[0]["date"] == "2026-01-02"
    assert recs[0]["tags"] == ["x", "y"]
    assert recs[1]["tags"] == [] and recs[1]["date"] is None and recs[1]["source"] is None


def test_json_exporter_non_list_tags_become_empty(tmp_path):
    a = tmp_path / "a.md"
    a.write_text("---\ntitle: T\ntags: solo\n---\nb", encoding="utf-8")
    out = JsonExporter().export([a], tmp_path)
    assert json.loads(out.read_text(encoding="utf-8"))[0]["tags"] == []


# --- download: charset detection ---


def test_is_valid_codec():
    assert download._is_valid_codec("utf-8")
    assert not download._is_valid_codec("unicode-bogus-xyz")


def test_detect_charset_prefers_meta_then_header_then_fallback():
    meta = b'<html><meta charset="shift_jis"></html>'
    assert download._detect_html_charset(meta, "utf-8") == "shift_jis"
    bogus = b'<meta charset="nonsense-codec">'
    assert download._detect_html_charset(bogus, "euc-jp") == "euc-jp"
    assert download._detect_html_charset(b"plain", "ISO-8859-1") == "utf-8"
    assert download._detect_html_charset(b"plain", None) == "utf-8"
    assert download._detect_html_charset("日本語".encode("cp932"), None) == "cp932"
    assert download._detect_html_charset(b"x", "no-such-codec") == "utf-8"


def test_fetch_html_delegates_to_get_html():
    with patch("convmd.core.http.get_html", return_value="<p/>") as m:
        assert download.fetch_html("https://e.com", render_js=True) == "<p/>"
    m.assert_called_once_with("https://e.com", render_js=True, accept_markdown=True)


# --- download: image target preparation ---


def test_prepare_image_target_skips_data_uri(tmp_path):
    assert download._prepare_image_target("data:image/png;base64,AA", "https://e.com", tmp_path) is None


def test_prepare_image_target_resolves_relative_and_hashes(tmp_path):
    url, name, local, safe = download._prepare_image_target(
        "/img/a b.png", "https://e.com/post/1", tmp_path
    )
    assert url == "https://e.com/img/a b.png"
    assert safe == "https://e.com/img/a%20b.png"
    assert name.startswith("a b_") and name.endswith(".png")
    assert local == tmp_path / name


def test_prepare_image_target_nameless_gets_jpg(tmp_path):
    _, name, _, _ = download._prepare_image_target("https://e.com/render?id=1", "", tmp_path)
    assert name.startswith("image_") and name.endswith(".jpg")


def test_prepare_image_target_hash_differs_per_url(tmp_path):
    n1 = download._prepare_image_target("https://a.com/x.png", "", tmp_path)[1]
    n2 = download._prepare_image_target("https://b.com/x.png", "", tmp_path)[1]
    assert n1 != n2


# --- download: single image + process_images ---


def _client(content=b"IMG", status_error=None):
    resp = MagicMock(content=content)
    resp.raise_for_status.side_effect = status_error
    client = MagicMock()
    client.get.return_value = resp
    cm = MagicMock()
    cm.__enter__.return_value = client
    return cm


def test_download_single_image_writes_file(tmp_path):
    dest = tmp_path / "i.png"
    with patch("convmd.core.http.httpx.Client", return_value=_client(b"BYTES")):
        assert download._download_single_image("https://e/i.png", "https://e/i.png", dest)
    assert dest.read_bytes() == b"BYTES"


def test_download_single_image_existing_file_short_circuits(tmp_path):
    dest = tmp_path / "i.png"
    dest.write_bytes(b"old")
    with patch("convmd.core.http.httpx.Client") as m:
        assert download._download_single_image("u", "u", dest)
    m.assert_not_called()


def test_download_single_image_failure_returns_false_and_redacts(tmp_path, caplog):
    dest = tmp_path / "i.png"
    with patch("convmd.core.download._request_with_retry", side_effect=RuntimeError("boom")):
        assert not download._download_single_image("https://e/i.png", "https://e/i.png", dest)
    assert not dest.exists()
    assert "Failed to download image" in caplog.text


@pytest.mark.parametrize("workers", [1, 4])
def test_process_images_rewrites_successes_and_keeps_failures(tmp_path, workers):
    md = (
        "![a](https://e.com/ok.png) ![dup](https://e.com/ok.png) "
        "![b](https://e.com/bad.png) ![d](data:image/png;base64,AA)"
    )

    def fake(img_url, safe_url, local):
        if "bad" in safe_url:
            return False
        local.write_bytes(b"x")
        return True

    with patch("convmd.core.download._download_single_image", side_effect=fake) as m:
        out = download.process_images(md, "https://e.com", tmp_path, max_workers=workers)
    assert m.call_count == 2  # ok.png deduplicated, data URI never fetched
    assert out.count("](images/ok_") == 2
    assert "![b](https://e.com/bad.png)" in out
    assert "![d](data:image/png;base64,AA)" in out
    assert (tmp_path / "images").is_dir()


def test_process_images_prepare_error_is_swallowed(tmp_path):
    with patch("convmd.core.download._prepare_image_target", side_effect=ValueError("x")):
        md = "![a](https://e.com/a.png)"
        assert download.process_images(md, "https://e.com", tmp_path) == md


def test_firecrawl_trusts_the_os_certificate_store_before_connecting(monkeypatch):
    """Firecrawl's SDK uses certifi only, which can lack the API host's issuer on
    some machines; the OS store (truststore) must be active before the client is built."""
    order: list[str] = []
    ts = types.ModuleType("truststore")
    ts.inject_into_ssl = lambda: order.append("inject")  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "truststore", ts)

    client = MagicMock()
    client.scrape.return_value = MagicMock(raw_html="<html/>")
    mod = types.ModuleType("firecrawl")
    mod.Firecrawl = lambda: (order.append("client"), client)[1]  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "firecrawl", mod)

    assert firecrawl_fallback.get_html_with_firecrawl("https://e.com", 5) == "<html/>"
    assert order == ["inject", "client"]


def test_firecrawl_still_works_when_truststore_is_missing(monkeypatch):
    monkeypatch.setitem(sys.modules, "truststore", None)  # makes `import truststore` raise
    client = MagicMock()
    client.scrape.return_value = MagicMock(raw_html="<html/>")
    _fake_firecrawl(monkeypatch, client)
    assert firecrawl_fallback.get_html_with_firecrawl("https://e.com", 5) == "<html/>"
