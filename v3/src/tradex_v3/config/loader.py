"""Config loader (F22, D-25): JSON config files -> AppConfig with strict validation."""

from __future__ import annotations

import json
from pathlib import Path

from tradex_v3.config.schema import AppConfig


def load_config(path: str | Path) -> AppConfig:
    config_path = Path(path)
    if not config_path.exists():
        raise FileNotFoundError(f"config file not found: {config_path}")
    try:
        raw = json.loads(config_path.read_text())
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid JSON in {config_path}: {exc}") from exc
    if not isinstance(raw, dict):
        raise ValueError(f"config root must be an object: {config_path}")
    return AppConfig.from_dict(raw)


__all__ = ["load_config"]
