"""structlog setup for TradeX V2.

Correlation-id propagation rides on structlog's own contextvars support
(``structlog.contextvars``, itself a thin wrapper over ``contextvars.ContextVar``)
rather than a bespoke context object — it's already wired into the processor
chain below via ``merge_contextvars``. See ``set_correlation_id``,
``get_correlation_id`` and ``correlation_context`` for the scoped API.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import structlog

_CORRELATION_ID_KEY = "correlation_id"


class _NamedPrintLogger(structlog.PrintLogger):
    """PrintLogger that remembers the name it was created with.

    structlog's stock ``PrintLoggerFactory`` silently discards the logger
    name (see its docstring: "Positional arguments are silently ignored"),
    so ``structlog.stdlib.add_logger_name`` has nothing to read. This subclass
    stashes it as ``.name`` so that processor works unmodified.
    """

    def __init__(self, name: str = "", file: Any | None = None) -> None:
        super().__init__(file)
        self.name = name


class _NamedPrintLoggerFactory:
    def __init__(self, file: Any | None = None) -> None:
        self._file = file

    def __call__(self, *args: Any) -> _NamedPrintLogger:
        name = args[0] if args else ""
        return _NamedPrintLogger(name, self._file)


def _ensure_correlation_id(logger: Any, method_name: str, event_dict: dict[str, Any]) -> dict[str, Any]:
    """Guarantee the correlation_id key is always present (null if unset)."""
    event_dict.setdefault(_CORRELATION_ID_KEY, None)
    return event_dict


def setup_logging(level: str = "INFO", json_output: bool = True) -> None:
    log_level = getattr(logging, level.upper(), logging.INFO)
    logging.basicConfig(format="%(message)s", level=log_level)

    renderer: structlog.types.Processor
    if json_output:
        renderer = structlog.processors.JSONRenderer()
    else:
        renderer = structlog.dev.ConsoleRenderer()

    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            _ensure_correlation_id,
            structlog.processors.add_log_level,
            structlog.stdlib.add_logger_name,
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            structlog.processors.EventRenamer("message"),
            renderer,
        ],
        wrapper_class=structlog.make_filtering_bound_logger(log_level),
        context_class=dict,
        logger_factory=_NamedPrintLoggerFactory(),
        cache_logger_on_first_use=True,
    )


def set_correlation_id(cid: str | None) -> None:
    """Bind (or clear) the correlation_id for all logging in the current context."""
    if cid is None:
        structlog.contextvars.unbind_contextvars(_CORRELATION_ID_KEY)
    else:
        structlog.contextvars.bind_contextvars(**{_CORRELATION_ID_KEY: cid})


def get_correlation_id() -> str | None:
    """Read the correlation_id currently bound in this context, if any."""
    return structlog.contextvars.get_contextvars().get(_CORRELATION_ID_KEY)


@contextmanager
def correlation_context(cid: str | None) -> Iterator[None]:
    """Scope a correlation_id to the ``with`` block, restoring the prior value after.

    Nests cleanly: an inner ``correlation_context`` restores the outer one on exit.
    """
    with structlog.contextvars.bound_contextvars(**{_CORRELATION_ID_KEY: cid}):
        yield
