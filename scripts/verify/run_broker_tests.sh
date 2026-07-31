#!/usr/bin/env bash
# Run the promoted root test suites.
#
# Usage: scripts/verify/run_broker_tests.sh <unit|contract|integration|e2e|all|help>

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
PYTHON="${PYTHON:-python}"
export PYTHONPATH="${ROOT}/src${PYTHONPATH:+:${PYTHONPATH}}"

run() {
    "$PYTHON" -m pytest "$@"
}

case "${1:-help}" in
    unit)
        run tests/unit -q
        ;;
    contract)
        run tests/contracts -q
        ;;
    integration)
        run tests/integration -q
        ;;
    e2e)
        run tests/e2e -q
        ;;
    all)
        run tests -q -m "not live"
        ;;
    help|--help|-h)
        cat <<'USAGE'
Usage: scripts/verify/run_broker_tests.sh <command>

Commands:
  unit         Run unit tests
  contract     Run protocol/contract tests
  integration  Run integration tests (live tests may be skipped)
  e2e          Run end-to-end tests
  all          Run all tests except live tests
USAGE
        ;;
    *)
        echo "Unknown command: $1" >&2
        exit 2
        ;;
esac
