"""Gap-filling tests for commands/mcp_cmd.py (search branches, convert edge cases)."""

import argparse
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from convmd.commands.mcp_cmd import convert_target_tool, run_mcp, search_markdown_tool

CHROMA = "convmd.core.vector_db.ChromaManager"


def test_semantic_no_results(tmp_path):
    mgr = MagicMock()
    mgr.search.return_value = []
    with patch(CHROMA, return_value=mgr):
        res = search_markdown_tool("q", search_dir=str(tmp_path), semantic=True)
    assert res == f"No semantic matches found for 'q' in {tmp_path.resolve()}"


def test_semantic_truncates_snippet_and_defaults_metadata(tmp_path):
    mgr = MagicMock()
    mgr.search.return_value = [{"document": "a\n" * 150, "metadata": {}, "distance": 0.5}]
    with patch(CHROMA, return_value=mgr):
        res = search_markdown_tool("q", search_dir=str(tmp_path), semantic=True)
    assert "File: Unknown" in res
    assert "[Unknown]" in res  # title falls back to Path("Unknown").name
    assert "Snippet: " in res and res.endswith("...")
    assert "\n  Snippet: a a" in res  # newlines in the document are flattened


def test_semantic_respects_limit(tmp_path):
    mgr = MagicMock()
    mgr.search.return_value = [
        {"document": f"d{i}", "metadata": {"source": f"{i}.md", "title": f"T{i}"}, "distance": 0.1}
        for i in range(5)
    ]
    with patch(CHROMA, return_value=mgr):
        res = search_markdown_tool("q", search_dir=str(tmp_path), semantic=True, limit=2)
    assert "T0" in res and "T1" in res and "T2" not in res


def test_semantic_error_is_reported_not_raised(tmp_path):
    with patch(CHROMA, side_effect=RuntimeError("chroma down")):
        res = search_markdown_tool("q", search_dir=str(tmp_path), semantic=True)
    assert res == "Error running semantic search: chroma down"


def test_keyword_search_python_fallback_formats_relative_path(tmp_path):
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "n.md").write_text("alpha\nNeedle here\n", encoding="utf-8")
    with patch("convmd.commands.mcp_cmd.shutil.which", return_value=None):
        res = search_markdown_tool("needle", search_dir=str(tmp_path))
    assert res.splitlines()[0].startswith(str(Path("sub") / "n.md") + ":2:")
    assert "Needle here" in res


def test_keyword_search_no_hits(tmp_path):
    (tmp_path / "n.md").write_text("nothing", encoding="utf-8")
    with patch("convmd.commands.mcp_cmd.shutil.which", return_value=None):
        res = search_markdown_tool("zzz", search_dir=str(tmp_path))
    assert res == f"No matches for 'zzz' in {tmp_path.resolve()}"


def test_keyword_search_uses_rg_when_available_and_keeps_outside_paths(tmp_path):
    inside = SimpleNamespace(path=tmp_path.resolve() / "a.md", line_no=3, snippet="hit")
    outside = SimpleNamespace(path=Path("Z:/elsewhere/b.md"), line_no=1, snippet="far")
    with (
        patch("convmd.commands.mcp_cmd.shutil.which", return_value="rg"),
        patch("convmd.commands.mcp_cmd._rg_search", return_value=[inside, outside]) as m_rg,
        patch("convmd.commands.mcp_cmd._python_search") as m_py,
    ):
        res = search_markdown_tool("q", search_dir=str(tmp_path), ignore_case=False, limit=7)
    m_py.assert_not_called()
    assert m_rg.call_args.kwargs == {"ignore_case": False, "limit": 7}
    lines = res.splitlines()
    assert lines[0] == "a.md:3: hit"
    assert lines[1] == f"{Path('Z:/elsewhere/b.md')}:1: far"


# --- convert_target_tool ---


def test_convert_target_tool_runs_diff_phase_unless_no_cache(tmp_path):
    md = tmp_path / "c.md"
    md.write_text("x", encoding="utf-8")
    with (
        patch("convmd.commands.mcp_cmd.extract_phase", return_value=[md]),
        patch("convmd.commands.mcp_cmd.diff_phase") as m_diff,
        patch("convmd.commands.mcp_cmd.transform_phase", side_effect=lambda f, c: f),
        patch("convmd.commands.mcp_cmd.embed_phase") as m_embed,
    ):
        convert_target_tool("https://e.com", output_dir=str(tmp_path))
    m_diff.assert_called_once()
    m_embed.assert_called_once()


def test_convert_target_tool_reports_unreadable_file(tmp_path):
    ghost = tmp_path / "ghost.md"  # never created -> read_text raises OSError
    with (
        patch("convmd.commands.mcp_cmd.extract_phase", return_value=[ghost]),
        patch("convmd.commands.mcp_cmd.diff_phase"),
        patch("convmd.commands.mcp_cmd.transform_phase", side_effect=lambda f, c: f),
        patch("convmd.commands.mcp_cmd.embed_phase"),
    ):
        res = convert_target_tool("https://e.com", output_dir=str(tmp_path))
    assert f"<!-- file: {ghost} (read error:" in res


def test_convert_target_tool_joins_multiple_files(tmp_path):
    a, b = tmp_path / "a.md", tmp_path / "b.md"
    a.write_text("AAA", encoding="utf-8")
    b.write_text("BBB", encoding="utf-8")
    with (
        patch("convmd.commands.mcp_cmd.extract_phase", return_value=[a, b]),
        patch("convmd.commands.mcp_cmd.diff_phase"),
        patch("convmd.commands.mcp_cmd.transform_phase", side_effect=lambda f, c: f),
        patch("convmd.commands.mcp_cmd.embed_phase"),
    ):
        res = convert_target_tool("https://e.com", output_dir=str(tmp_path))
    assert res == f"<!-- file: {a} -->\nAAA\n\n<!-- file: {b} -->\nBBB"


# --- run_mcp ---


def test_run_mcp_without_mcp_installed_logs_and_returns(caplog):
    with patch("convmd.commands.mcp_cmd.create_mcp_server", side_effect=ImportError):
        run_mcp(argparse.Namespace(transport="stdio"))
    assert "mcp is not installed" in caplog.text


def test_run_mcp_defaults_to_stdio_when_transport_missing_or_empty():
    for ns in (argparse.Namespace(), argparse.Namespace(transport=None)):
        server = MagicMock()
        with patch("convmd.commands.mcp_cmd.create_mcp_server", return_value=server):
            run_mcp(ns)
        server.run.assert_called_once_with(transport="stdio")
