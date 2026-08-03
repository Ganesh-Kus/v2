"""Shared durable runtime state paths (G4).

The v3 tree keeps broker runtime state (durable tokens, TOTP cooldown) under
``v3/runtime/`` so probe-before-mint reuses a valid token across restarts and a
cooldown survives process restarts. Environment overrides (``DHAN_TOKEN_PATH``
etc.) take precedence in ``runtime/live.py``; these helpers provide the defaults.
"""

from __future__ import annotations

from pathlib import Path

# ``src/tradex_v3/infra/paths.py`` -> parents[3] is the v3 project root.
_V3_ROOT = Path(__file__).resolve().parents[3]


def default_runtime_dir() -> Path:
    """The v3 runtime state directory (``v3/runtime``)."""
    return _V3_ROOT / "runtime"


def default_token_state_path(broker: str) -> Path:
    """Default durable token state file for a broker (``dhan-token-state.json``)."""
    return default_runtime_dir() / f"{broker.lower()}-token-state.json"


def default_totp_cooldown_path(broker: str) -> Path:
    """Default durable TOTP cooldown state file for a broker."""
    return default_runtime_dir() / f"{broker.lower()}-totp-cooldown.json"


__all__ = ["default_runtime_dir", "default_token_state_path", "default_totp_cooldown_path"]
