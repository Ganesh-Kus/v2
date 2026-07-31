#!/usr/bin/env python3
"""Broker mypy error-count ratchet (TOS-P7-006).

Fails if mypy error count on src/plugins rises above the stored baseline.
Does not require zero errors (full clean still incremental).
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BASELINE = ROOT / "config" / "mypy_plugins_baseline.json"


def count_errors() -> int:
    proc = subprocess.run(
        [sys.executable, "-m", "mypy", "src/plugins/", "--no-error-summary"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        env={**__import__("os").environ, "PYTHONPATH": str(ROOT / "src")},
        check=False,
    )
    text = proc.stdout + proc.stderr
    m = re.search(r"Found (\d+) error", text)
    if m:
        return int(m.group(1))
    if proc.returncode == 0:
        return 0
    # Count "error:" lines as fallback
    return sum(1 for line in text.splitlines() if ": error:" in line)


def main() -> int:
    errors = count_errors()
    if not BASELINE.exists():
        print(f"FAIL: missing tracked baseline {BASELINE}", file=sys.stderr)
        print("Create it deliberately after a reviewed mypy run.", file=sys.stderr)
        return 2
    data = json.loads(BASELINE.read_text(encoding="utf-8"))
    max_errors = int(data.get("max_errors", errors))
    print(f"mypy plugins errors={errors} baseline_max={max_errors}")
    if errors > max_errors:
        print(f"FAIL: plugin mypy errors increased ({errors} > {max_errors})")
        return 1
    # Baselines change only through an explicit reviewed update.
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
