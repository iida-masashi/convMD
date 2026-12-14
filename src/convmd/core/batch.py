"""Multi-target batch processing: --input-file target lists and --retry-failed tracking.

Failed targets are persisted as a plain newline-delimited text file in the output
directory (inspectable, no schema migration concerns), not the SQLite fetch cache in
core/cache.py -- that cache is about content diffing per-URL, not pass/fail tracking.

Each line is ``target<TAB>category<TAB>detail`` where category is the failure
classification from core/failures.py (http_403, http_404, timeout, mojibake,
...). Legacy bare-target lines still parse.
"""

from __future__ import annotations

import logging
from pathlib import Path

logger = logging.getLogger(__name__)

_FAILED_FILENAME = ".convmd_failed.txt"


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
    return targets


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
    from convmd.core import failures

    lines = []
    for target in targets:
        record = failures.get_failure(target)
        lines.append(record.to_line() if record else target)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
