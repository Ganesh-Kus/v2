"""Configure the promoted root source tree for tests."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

_SRC = Path(__file__).resolve().parents[1] / "src"
_src = str(_SRC)
if _src in sys.path:
    sys.path.remove(_src)
sys.path.insert(0, _src)


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--run-live",
        action="store_true",
        default=False,
        help="run live broker tests (requires valid broker credentials)",
    )


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if config.getoption("--run-live"):
        return
    skip_live = pytest.mark.skip(reason="live tests require --run-live")
    for item in items:
        if "live" in item.keywords:
            item.add_marker(skip_live)
