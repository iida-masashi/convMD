"""Reproduction tests for the NotebookLM upload: it must use notebooklm-py's real API.

The old code imported ``notebooklm_py`` (no such module) and called a sync
``client.upload_file`` (no such method), so ``--notebooklm`` could never work even with
the package installed. These tests pin the real shape: module ``notebooklm``, async
``NotebookLMClient.from_storage()`` context manager, awaited ``client.sources.add_file``.
"""

import inspect
import sys
import types
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from convmd.integrations import notebooklm as nb


def _fake_notebooklm(add_file: AsyncMock) -> types.ModuleType:
    """A stand-in module shaped like the real ``notebooklm`` package."""
    client = MagicMock()
    client.sources.add_file = add_file

    ctx = MagicMock()
    ctx.__aenter__ = AsyncMock(return_value=client)
    ctx.__aexit__ = AsyncMock(return_value=False)

    mod = types.ModuleType("notebooklm")
    mod.NotebookLMClient = MagicMock()  # type: ignore[attr-defined]
    mod.NotebookLMClient.from_storage = MagicMock(return_value=ctx)  # type: ignore[attr-defined]
    return mod


def test_upload_uses_real_module_name_and_async_sources_api(tmp_path, monkeypatch, caplog):
    caplog.set_level("INFO")
    add_file = AsyncMock(return_value=MagicMock(id="src-123"))
    mod = _fake_notebooklm(add_file)
    monkeypatch.setitem(sys.modules, "notebooklm", mod)
    monkeypatch.setitem(sys.modules, "notebooklm_py", None)  # must not be needed
    f = tmp_path / "a.md"
    f.write_text("# hi", encoding="utf-8")

    nb.upload_to_notebooklm("nb-1", f)

    add_file.assert_awaited_once()
    args, kwargs = add_file.call_args
    assert args[0] == "nb-1"
    assert Path(args[1]) == f
    assert "not installed" not in caplog.text
    assert "Failed" not in caplog.text
    assert "src-123" in caplog.text


def test_upload_logs_failure_without_raising(tmp_path, monkeypatch, caplog):
    add_file = AsyncMock(side_effect=RuntimeError("auth failed"))
    monkeypatch.setitem(sys.modules, "notebooklm", _fake_notebooklm(add_file))
    f = tmp_path / "a.md"
    f.write_text("x", encoding="utf-8")

    nb.upload_to_notebooklm("nb-1", f)  # must not raise

    assert "Failed to upload to NotebookLM: auth failed" in caplog.text


def test_upload_reports_missing_package(tmp_path, monkeypatch, caplog):
    monkeypatch.setitem(sys.modules, "notebooklm", None)
    nb.upload_to_notebooklm("nb-1", tmp_path / "a.md")
    assert "not installed" in caplog.text


def test_matches_installed_notebooklm_py_signatures():
    """Contract check against the real package (offline): the calls we make must exist."""
    real = pytest.importorskip("notebooklm")
    assert hasattr(real.NotebookLMClient, "from_storage")
    assert hasattr(real.NotebookLMClient, "__aenter__")
    from notebooklm._sources import SourcesAPI

    assert inspect.iscoroutinefunction(SourcesAPI.add_file)
    params = list(inspect.signature(SourcesAPI.add_file).parameters)
    assert params[1:3] == ["notebook_id", "file_path"]
