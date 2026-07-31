"""Structured logging setup."""

import json

import structlog

from shared.logging.setup import (
    correlation_context,
    get_correlation_id,
    set_correlation_id,
    setup_logging,
)


def test_setup_logging_does_not_crash() -> None:
    setup_logging(level="INFO", json_output=False)
    log = structlog.get_logger("test")
    assert log is not None
    log.info("smoke")


def _emit_json(capsys, message: str = "hello") -> dict:
    setup_logging(level="INFO", json_output=True)
    log = structlog.get_logger("test.logger")
    log.info(message)
    line = capsys.readouterr().out.strip().splitlines()[-1]
    return json.loads(line)


def test_json_formatter_has_expected_keys(capsys) -> None:
    record = _emit_json(capsys)
    assert record["message"] == "hello"
    assert record["level"] == "info"
    assert record["logger"] == "test.logger"
    assert "timestamp" in record
    assert "correlation_id" in record


def test_correlation_id_absent_when_unset(capsys) -> None:
    set_correlation_id(None)
    record = _emit_json(capsys)
    assert record["correlation_id"] is None


def test_correlation_id_present_when_set(capsys) -> None:
    with correlation_context("abc-123"):
        record = _emit_json(capsys)
    assert record["correlation_id"] == "abc-123"
    assert get_correlation_id() is None


def test_correlation_context_restores_previous_value() -> None:
    set_correlation_id(None)
    with correlation_context("outer"):
        assert get_correlation_id() == "outer"
        with correlation_context("inner"):
            assert get_correlation_id() == "inner"
        assert get_correlation_id() == "outer"
    assert get_correlation_id() is None


def test_correlation_context_restores_prior_binding() -> None:
    set_correlation_id("existing")
    try:
        with correlation_context("temp"):
            assert get_correlation_id() == "temp"
        assert get_correlation_id() == "existing"
    finally:
        set_correlation_id(None)
