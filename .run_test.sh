#!/usr/bin/env bash
set -euo pipefail
PYTHONPATH=src python -m pytest tests/unit/plugins/brokers/test_broker_idempotency.py -q
