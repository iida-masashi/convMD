"""Characterization tests pinning observable behaviour of pipeline helpers before refactoring."""

import threading
from pathlib import Path
from unittest.mock import patch

from convmd import pipeline
from convmd.cli_args import RunConfig


def _cfg(output_dir: Path, **overrides) -> RunConfig:
    cfg = RunConfig(target="x", output_dir=output_dir)
    for k, v in overrides.items():
        setattr(cfg, k, v)
    return cfg


# --- process_target: evidence routing / non-Path results ---


def test_process_target_url_evidence_routing_called(tmp_path):
    produced = tmp_path / "a.md"
    produced.write_text("x", encoding="utf-8")
    moved = tmp_path / "sources" / "t" / "a.md"
    cfg = _cfg(tmp_path, evidence_theme="t", evidence_auto=True)
    with (
        patch("convmd.routing.dispatch_url", return_value=produced),
        patch("convmd.core.evidence.route_output_to_evidence", return_value=moved) as m_ev,
    ):
        res = pipeline.process_target("https://e.com/a", Path("https://e.com/a"), tmp_path, cfg)
    assert res == moved
    m_ev.assert_called_once_with(
        produced, tmp_path, "https://e.com/a", theme="t", auto=True
    )


def test_process_target_url_no_evidence_without_flags(tmp_path):
    produced = tmp_path / "a.md"
    cfg = _cfg(tmp_path)
    with (
        patch("convmd.routing.dispatch_url", return_value=produced),
        patch("convmd.core.evidence.route_output_to_evidence") as m_ev,
    ):
        res = pipeline.process_target("https://e.com/a", Path("https://e.com/a"), tmp_path, cfg)
    assert res == produced
    m_ev.assert_not_called()


def test_process_target_url_evidence_skipped_for_non_path(tmp_path):
    cfg = _cfg(tmp_path, evidence_auto=True)
    with (
        patch("convmd.routing.dispatch_url", return_value="not-a-path"),
        patch("convmd.core.evidence.route_output_to_evidence") as m_ev,
    ):
        res = pipeline.process_target("https://e.com/a", Path("https://e.com/a"), tmp_path, cfg)
    assert res is None
    m_ev.assert_not_called()


def test_process_target_local_other_format_handled(tmp_path):
    src = tmp_path / "d.xyz"
    src.write_bytes(b"1")
    out = tmp_path / "o.md"
    with patch("convmd.parsers.local_formats.convert_local_file", return_value=out) as m:
        assert pipeline.process_target(str(src), src, tmp_path / "out") == out
    assert m.call_args.kwargs["source_url"] is None


# --- _process_single_batch_target ---


def _noop_dispatch(*_a, **_k):  # plain function: no _mock_name attribute
    return None


def test_batch_target_mock_mode_returns_file_and_snapshot_diff(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    ret = out / "ret.md"
    extra = out / "extra.md"

    def fake(*_a, **_k):
        ret.write_text("r", encoding="utf-8")
        extra.write_text("e", encoding="utf-8")
        (out / "x_transformed.md").write_text("t", encoding="utf-8")
        return ret

    with patch("convmd.pipeline.process_target", side_effect=fake):
        target, produced, ok = pipeline._process_single_batch_target(
            "u", _cfg(out), threading.Lock()
        )
    assert (target, ok) == ("u", True)
    assert produced == [ret, extra]


def test_batch_target_mock_mode_directory_result(tmp_path):
    out = tmp_path / "out"
    sub = out / "sub"
    sub.mkdir(parents=True)
    (sub / "a.md").write_text("a", encoding="utf-8")
    (sub / "a_linked.md").write_text("l", encoding="utf-8")
    with patch("convmd.pipeline.process_target", return_value=sub):
        _, produced, ok = pipeline._process_single_batch_target("u", _cfg(out), threading.Lock())
    assert ok and produced == [sub / "a.md"]


def test_batch_target_mock_mode_none_and_nothing_written_fails(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    with patch("convmd.pipeline.process_target", return_value=None):
        res = pipeline._process_single_batch_target("u", _cfg(out), threading.Lock())
    assert res == ("u", [], False)


def test_batch_target_real_mode_path_result_skips_rescan(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    ret = out / "ret.md"
    ret.write_text("r", encoding="utf-8")
    with (
        patch("convmd.routing.dispatch_url", new=_noop_dispatch),
        patch("convmd.pipeline.process_target", new=lambda *a, **k: ret),
    ):
        res = pipeline._process_single_batch_target("u", _cfg(out), threading.Lock())
    assert res == ("u", [ret], True)


def test_batch_target_real_mode_none_result_uses_snapshot_diff(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    old = out / "old.md"
    old.write_text("o", encoding="utf-8")
    new = out / "new.md"

    def fake(*_a, **_k):
        new.write_text("n", encoding="utf-8")
        return None

    with (
        patch("convmd.routing.dispatch_url", new=_noop_dispatch),
        patch("convmd.pipeline.process_target", new=fake),
    ):
        res = pipeline._process_single_batch_target("u", _cfg(out), threading.Lock())
    assert res == ("u", [new], True)


def test_batch_target_real_mode_dir_result_adds_snapshot_changes(tmp_path):
    out = tmp_path / "out"
    sub = out / "sub"
    sub.mkdir(parents=True)
    a = sub / "a.md"
    a.write_text("a", encoding="utf-8")
    other = out / "other.md"

    def fake(*_a, **_k):
        other.write_text("o", encoding="utf-8")
        return sub

    with (
        patch("convmd.routing.dispatch_url", new=_noop_dispatch),
        patch("convmd.pipeline.process_target", new=fake),
    ):
        _, produced, ok = pipeline._process_single_batch_target("u", _cfg(out), threading.Lock())
    assert ok
    assert produced[0] == a
    assert sorted(produced) == sorted([a, other])


def test_batch_target_real_mode_nothing_produced_fails(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    with (
        patch("convmd.routing.dispatch_url", new=_noop_dispatch),
        patch("convmd.pipeline.process_target", new=lambda *a, **k: None),
    ):
        res = pipeline._process_single_batch_target("u", _cfg(out), threading.Lock())
    assert res == ("u", [], False)
