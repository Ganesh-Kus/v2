"""Config from environment (F22, D-25): explicit allowlist, fail-closed shape."""

from __future__ import annotations

import os
from decimal import Decimal

from tradex_v3.config.schema import (
    AppConfig,
    BrokerConfig,
    LoggingConfig,
    ObservabilityConfig,
    PersistenceConfig,
    RiskConfig,
)

_ALLOWLIST = {
    "ENVIRONMENT": "environment",
    "LIVE_ENABLED": "live_enabled",
    "LIVE_ORDERS_ENABLED": "live_orders_enabled",
    "BROKER_NAME": "broker_name",
    "BROKER_ENVIRONMENT": "broker_environment",
    "RISK_KILL_SWITCH_DEFAULT": "risk_kill_switch_default",
    "RISK_MAX_ORDER_NOTIONAL": "risk_max_order_notional",
    "LOGGING_LEVEL": "logging_level",
    "OBSERVABILITY_ENABLED": "observability_enabled",
    "PERSISTENCE_PATH": "persistence_path",
}


def _parse_bool(value: str) -> bool:
    return value.strip().lower() in {"1", "true", "yes", "on"}


def from_env(prefix: str = "TRADEX_") -> AppConfig:
    """Read allowlisted ``<prefix><KEY>`` variables; unknown keys are ignored."""
    values: dict[str, str] = {}
    for key, _field in _ALLOWLIST.items():
        value = os.environ.get(f"{prefix}{key}")
        if value is not None:
            values[_field] = value
    return AppConfig(
        environment=values.get("environment", "PAPER"),
        live_enabled=_parse_bool(values["live_enabled"]) if "live_enabled" in values else False,
        live_orders_enabled=(
            _parse_bool(values["live_orders_enabled"]) if "live_orders_enabled" in values else False
        ),
        broker=BrokerConfig(
            name=values.get("broker_name", "paper"),
            environment=values.get("broker_environment", "PAPER"),
        ),
        risk=RiskConfig(
            kill_switch_default=(
                _parse_bool(values["risk_kill_switch_default"])
                if "risk_kill_switch_default" in values
                else False
            ),
            max_order_notional=(
                Decimal(values["risk_max_order_notional"])
                if "risk_max_order_notional" in values
                else None
            ),
        ),
        logging=LoggingConfig(level=values.get("logging_level", "INFO")),
        observability=ObservabilityConfig(
            enabled=(
                _parse_bool(values["observability_enabled"])
                if "observability_enabled" in values
                else True
            )
        ),
        persistence=PersistenceConfig(path=values.get("persistence_path")),
    )


__all__ = ["from_env"]
