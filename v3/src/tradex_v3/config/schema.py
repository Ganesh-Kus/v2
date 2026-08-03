"""Config schema (F22, D-25): frozen dataclass tree with strict shape validation."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any


@dataclass(frozen=True, slots=True)
class BrokerConfig:
    name: str = "paper"
    environment: str = "PAPER"


@dataclass(frozen=True, slots=True)
class RiskConfig:
    kill_switch_default: bool = False
    max_order_notional: Decimal | float | None = None

    def __post_init__(self) -> None:
        if self.max_order_notional is not None:
            object.__setattr__(
                self,
                "max_order_notional",
                Decimal(str(self.max_order_notional)),
            )


@dataclass(frozen=True, slots=True)
class LoggingConfig:
    level: str = "INFO"


@dataclass(frozen=True, slots=True)
class ObservabilityConfig:
    enabled: bool = True


@dataclass(frozen=True, slots=True)
class PersistenceConfig:
    """Optional local SQLite durability for orders and idempotency results.

    ``path`` is deliberately opt-in: the default runtime remains in-memory and
    creates no files. When set, both stores share this SQLite database.
    """

    path: str | None = None


@dataclass(frozen=True, slots=True)
class AppConfig:
    environment: str = "PAPER"
    live_enabled: bool = False
    live_orders_enabled: bool = False
    broker: BrokerConfig = field(default_factory=BrokerConfig)
    risk: RiskConfig = field(default_factory=RiskConfig)
    logging: LoggingConfig = field(default_factory=LoggingConfig)
    observability: ObservabilityConfig = field(default_factory=ObservabilityConfig)
    persistence: PersistenceConfig = field(default_factory=PersistenceConfig)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AppConfig:
        allowed = {
            "environment",
            "live_enabled",
            "live_orders_enabled",
            "broker",
            "risk",
            "logging",
            "observability",
            "persistence",
        }
        unknown = set(data) - allowed
        if unknown:
            raise ValueError(f"unknown config sections: {sorted(unknown)}")
        broker = _build(BrokerConfig, data.get("broker"))
        risk = _build(RiskConfig, data.get("risk"))
        logging_cfg = _build(LoggingConfig, data.get("logging"))
        obs = _build(ObservabilityConfig, data.get("observability"))
        persistence = _build(PersistenceConfig, data.get("persistence"))
        return cls(
            environment=str(data.get("environment", "PAPER")),
            live_enabled=bool(data.get("live_enabled", False)),
            live_orders_enabled=bool(data.get("live_orders_enabled", False)),
            broker=broker,
            risk=risk,
            logging=logging_cfg,
            observability=obs,
            persistence=persistence,
        )


def _build(cls: type, data: object) -> Any:
    if data is None:
        return cls()
    if not isinstance(data, dict):
        raise ValueError(f"{cls.__name__} config must be an object")
    allowed = set(cls.__dataclass_fields__)  # type: ignore[attr-defined]
    unknown = set(data) - allowed
    if unknown:
        raise ValueError(f"unknown {cls.__name__} keys: {sorted(unknown)}")
    return cls(**data)


__all__ = [
    "AppConfig",
    "BrokerConfig",
    "LoggingConfig",
    "ObservabilityConfig",
    "PersistenceConfig",
    "RiskConfig",
]
