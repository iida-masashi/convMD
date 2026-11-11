"""Top-level CLI entry point.

The heavy lifting now lives in ``pipeline.run_pipeline`` and ``routing.dispatch_url``.
This module remains the public ``convmd`` entry point and re-exports a handful of
symbols (``process_target``, ``transform_markdown_with_gemini``, ``upload_to_notebooklm``)
that legacy tests patch.
"""

from __future__ import annotations

import argparse  # noqa: F401 — re-exported for tests that patch convmd.cli.argparse.ArgumentParser
import logging
import os
import sys
import time  # noqa: F401 — re-exported for tests that patch convmd.cli.time.time
from pathlib import Path

from convmd.cli_args import build_parser, to_run_config
from convmd.config import get_output_dir
from convmd.config_file import load_config
from convmd.core.transform import transform_markdown_with_gemini  # noqa: F401 — test patch surface
from convmd.integrations.notebooklm import upload_to_notebooklm  # noqa: F401 — test patch surface
from convmd.pipeline import process_target, run_pipeline  # noqa: F401 — test patch surface

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger(__name__)


def _resolve_output_dir(args: argparse.Namespace, yaml_defaults: dict[str, object]) -> Path:
    """Resolve the effective output directory.

    ``args.output_dir``/``args.obsidian_vault`` are ambiguous on their own: argparse's
    ``set_defaults(**yaml_defaults)`` makes them truthy whether the user actually typed
    the flag or it only came from config. So precedence is decided from
    ``(args, yaml_defaults)`` directly, which is immune to flag abbreviation (unlike
    sniffing ``sys.argv`` for exact ``--output-dir``/``--obsidian-vault`` tokens):
    an explicit CLI value differs from the raw YAML dict value, a config-only one matches it.
    """
    obsidian_vault = getattr(args, "obsidian_vault", None)
    output_dir = getattr(args, "output_dir", None)
    create_dir = not getattr(args, "dry_run", False)
    argv_tokens = sys.argv[1:]

    def _has_cli_flag(*flags: str) -> bool:
        for token in argv_tokens:
            if token in flags or any(token.startswith(f"{flag}=") for flag in flags):
                return True
        return False

    def _is_cli_explicit(name: str, value: object, *flags: str) -> bool:
        if value is None:
            return False
        if _has_cli_flag(*flags):
            return True
        yaml_value = yaml_defaults.get(name)
        return yaml_value is None or Path(str(value)) != Path(str(yaml_value))

    vault_explicit = _is_cli_explicit("obsidian_vault", obsidian_vault, "--obsidian-vault")
    output_dir_explicit = _is_cli_explicit("output_dir", output_dir, "--output-dir", "-o")

    # A YAML-configured obsidian_vault must not silently override an output_dir the
    # user explicitly typed on the command line (see docs: config precedence is
    # CLI > --config > ./.convmd.yaml > ~/.convmd.yaml). If the user typed
    # --obsidian-vault on the CLI too, it still wins (explicit beats explicit).
    if obsidian_vault and (vault_explicit or not output_dir_explicit):
        path = Path(obsidian_vault).resolve()
        if create_dir:
            path.mkdir(parents=True, exist_ok=True)
        return path
    if obsidian_vault and output_dir_explicit:
        logger.warning(
            "Both --output-dir (CLI) and obsidian_vault (config) are set; "
            f"using --output-dir={output_dir} because it was explicit on the command line."
        )
    return get_output_dir(Path(output_dir) if output_dir else None, create=create_dir)


def _sniff_config_flag(argv: list[str]) -> Path | None:
    """Pre-scan argv for ``--config <path>`` or ``--config=<path>`` without invoking argparse."""
    for i, token in enumerate(argv):
        if token == "--config" and i + 1 < len(argv):
            return Path(argv[i + 1])
        if token.startswith("--config="):
            return Path(token.split("=", 1)[1])
    return None


def _maybe_run_find_subcommand() -> bool:
    """If the user invoked ``convmd find <query>``, handle it and return True."""
    if len(sys.argv) > 1 and sys.argv[1] == "find":
        from convmd.cli_args import build_find_parser
        from convmd.commands.find_cmd import run_find

        find_parser = build_find_parser()
        find_args = find_parser.parse_args(sys.argv[2:])
        run_find(find_args)
        return True
    return False


def _maybe_run_doctor_subcommand() -> bool:
    """If the user invoked ``convmd doctor``, handle it and return True."""
    if len(sys.argv) > 1 and sys.argv[1] == "doctor":
        from convmd.cli_args import build_doctor_parser
        from convmd.commands.doctor_cmd import run_doctor

        doctor_parser = build_doctor_parser()
        doctor_args = doctor_parser.parse_args(sys.argv[2:])
        run_doctor(doctor_args)
        return True
    return False


def _maybe_run_mcp_subcommand() -> bool:
    """If the user invoked ``convmd mcp``, handle it and return True."""
    if len(sys.argv) > 1 and sys.argv[1] == "mcp":
        from convmd.cli_args import build_mcp_parser
        from convmd.commands.mcp_cmd import run_mcp

        mcp_parser = build_mcp_parser()
        mcp_args = mcp_parser.parse_args(sys.argv[2:])
        run_mcp(mcp_args)
        return True
    return False


def main() -> None:
    if _maybe_run_find_subcommand():
        return
    if _maybe_run_doctor_subcommand():
        return
    if _maybe_run_mcp_subcommand():
        return

    parser = build_parser()
    # Two-pass parse so YAML config can populate defaults before the real parse.
    # We sniff --config manually rather than calling parse_known_args(), because
    # the latter still validates the choice-typed flags (e.g. --format) and would
    # fail under tests that monkeypatch parse_args() but leave sys.argv alone.
    explicit_config = _sniff_config_flag(sys.argv[1:])
    yaml_defaults = load_config(explicit_config)
    if yaml_defaults:
        parser.set_defaults(**yaml_defaults)
    args = parser.parse_args()

    if not args.target and not args.input_file and not args.retry_failed:
        parser.error("one of target, --input-file, or --retry-failed is required")

    output_dir = _resolve_output_dir(args, yaml_defaults or {})
    logger.info(f"Output directory set to: {output_dir}")

    sec_ua = getattr(args, "sec_user_agent", None)
    if isinstance(sec_ua, str) and sec_ua:
        os.environ["CONVMD_SEC_USER_AGENT"] = sec_ua

    cfg = to_run_config(args, output_dir)
    # ``is False`` (not ``not ...``) so a patched run_pipeline returning a Mock is not a failure.
    if run_pipeline(cfg) is False:
        sys.exit(1)


if __name__ == "__main__":
    main()
