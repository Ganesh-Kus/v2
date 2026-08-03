"""WS-M interfaces (F21, F27, D-26).

Note: ``interface.check_connection`` is deliberately NOT re-exported here —
binding that name would shadow the ``check_connection`` submodule for
``import tradex_v3.interface.check_connection as mod``. Import the module
directly or use the ``tradex-check-connection`` console script.
"""

from tradex_v3.interface.api import HealthApp
from tradex_v3.interface.cli import run_cli
from tradex_v3.interface.tui import diagnose, render_status

__all__ = ["HealthApp", "diagnose", "render_status", "run_cli"]
