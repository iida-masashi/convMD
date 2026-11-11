"""Output directory configuration. Lazily evaluated to avoid import-time side effects."""

from __future__ import annotations

import os
from pathlib import Path


def get_output_dir(override: Path | None = None, *, create: bool = True) -> Path:
    """Return the configured output directory, creating it if necessary.

    Resolution order: explicit ``override`` arg > ``CONVMD_OUTPUT_DIR`` env > ``./output``.
    """
    if override is not None:
        out = override.resolve()
    else:
        env_value = os.environ.get("CONVMD_OUTPUT_DIR")
        if env_value:
            out = Path(env_value).resolve()
        else:
            out = (Path.cwd() / "output").resolve()
    if create:
        out.mkdir(parents=True, exist_ok=True)
    return out


def resolve_default_search_dir(
    override: Path | str | None = None,
    *,
    create: bool = False,
) -> Path:
    """Resolve the default directory for search/MCP commands, honoring .convmd.yaml."""
    if override is not None:
        out = Path(override).resolve()
        if create:
            out.mkdir(parents=True, exist_ok=True)
        return out

    from convmd.config_file import load_config

    yaml_cfg = load_config()
    vault = yaml_cfg.get("obsidian_vault")
    if vault:
        out = Path(vault).resolve()
        if create:
            out.mkdir(parents=True, exist_ok=True)
        return out
    yaml_out = yaml_cfg.get("output_dir")
    if yaml_out:
        out = Path(yaml_out).resolve()
        if create:
            out.mkdir(parents=True, exist_ok=True)
        return out
    return get_output_dir(create=create)
