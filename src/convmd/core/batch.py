"""Multi-target batch processing: --input-file target lists and --retry-failed tracking.

Failed targets are persisted as a plain newline-delimited text file in the output
directory (inspectable, no schema migration concerns), not the SQLite fetch cache in
core/cache.py -- that cache is about content diffing per-URL, not pass/fail tracking.

Each line is ``target<TAB>category<TAB>detail`` where category is the failure
classification from core/failures.py (http_403, http_404, timeout, mojibake,
...). Legacy bare-target lines still parse.

While a batch runs, the file also lists what an interruption would leave behind:
``pending`` targets, and ``converted`` ones with the path of their Markdown (one line per
file), so --retry-failed can resume without fetching those again.
"""

from __future__ import annotations

import logging
import os
import threading
from pathlib import Path

logger = logging.getLogger(__name__)

_FAILED_FILENAME = ".convmd_failed.txt"
_PENDING = "pending"
_CONVERTED = "converted"


def failed_list_path(output_dir: Path) -> Path:
    return output_dir / _FAILED_FILENAME


def read_targets_file(path: Path) -> list[str]:
    """Read one target (URL or file path) per line, ignoring blank lines and '#' comments."""
    if not path.is_file():
        logger.error(f"--input-file not found: {path}")
        return []
    targets: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith("#"):
            targets.append(stripped)
    return targets


def read_failed_targets(output_dir: Path) -> list[str]:
    """Return targets recorded as failed by a previous --input-file/--retry-failed run."""
    from convmd.core.failures import parse_failure_line

    path = failed_list_path(output_dir)
    if not path.is_file():
        return []
    targets: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith("#"):
            targets.append(parse_failure_line(stripped)[0])
    return list(dict.fromkeys(targets))  # a converted target has one line per file


def read_converted(output_dir: Path) -> dict[str, list[Path]]:
    """Return ``{target: files}`` an interrupted run had finished, if the files still exist."""
    converted: dict[str, list[Path]] = {}
    for target, category, detail in read_failed_records(output_dir):
        if category == _CONVERTED:
            converted.setdefault(target, []).append(Path(detail))
    return {t: files for t, files in converted.items() if all(f.is_file() for f in files)}


def read_failed_records(output_dir: Path) -> list[tuple[str, str, str]]:
    """Return (target, category, detail) for each recorded failure."""
    from convmd.core.failures import parse_failure_line

    path = failed_list_path(output_dir)
    if not path.is_file():
        return []
    return [
        parse_failure_line(line.strip())
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]


def _failure_line(target: str) -> str:
    from convmd.core import failures

    record = failures.get_failure(target)
    return record.to_line() if record else target


def _write_lines(output_dir: Path, lines: list[str]) -> None:
    """Replace the list atomically, so a crash never leaves it truncated."""
    path = failed_list_path(output_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.replace(tmp, path)


class BatchProgress:
    """Keeps the on-disk list in step with a running batch (safe to call from workers)."""

    def __init__(
        self, output_dir: Path, targets: list[str], converted: dict[str, list[Path]]
    ) -> None:
        self._output_dir = output_dir
        self._lock = threading.Lock()
        self._lines = {t: [f"{t}\t{_PENDING}"] for t in targets}
        for target, files in converted.items():
            self._lines[target] = self._converted_lines(target, files)
        self._save()

    @staticmethod
    def _converted_lines(target: str, files: list[Path]) -> list[str]:
        return [f"{target}\t{_CONVERTED}\t{f.resolve()}" for f in files]

    def _save(self) -> None:
        if self._lines:
            _write_lines(self._output_dir, [ln for lines in self._lines.values() for ln in lines])

    def finished(self, target: str, files: list[Path]) -> None:
        """Record one target's result; no files means it failed."""
        lines = self._converted_lines(target, files) if files else [_failure_line(target)]
        with self._lock:
            self._lines[target] = lines
            self._save()


def write_failed_targets(output_dir: Path, targets: list[str]) -> None:
    """Persist the current failure set, replacing any previous file.

    Called after every --input-file/--retry-failed run so the file always reflects
    only targets that failed on the most recent attempt (successes are dropped).
    """
    path = failed_list_path(output_dir)
    if not targets:
        if path.exists():
            path.unlink()
        return
    _write_lines(output_dir, [_failure_line(target) for target in targets])
