# v3 Coverage Report

Current branch-coverage snapshot of the v3 clean-room SDK (`v3/src/tradex_v3`), generated
from the full test suite with `pytest-cov` and `coverage`.

## How to reproduce

```bash
cd v3
PYTHONPATH=src python -m pytest tests/ \
  --cov=src/tradex_v3 --cov-branch \
  --cov-report=term-missing \
  --cov-report=html:/tmp/v3-htmlcov \
  --cov-report=json:/tmp/v3-coverage.json
```

Reports: terminal `term-missing`, browsable HTML in `/tmp/v3-htmlcov/`, and JSON in
`/tmp/v3-coverage.json`.

## Current measured totals

Measured against the current v3 tree with the full suite passing:

| Metric | Covered | Total | Coverage |
|---|---:|---:|---:|
| Statements (lines) | 4,081 | 4,524 | **90%** |
| Branches | 799 | 1,042 | **77%** |
| Combined coverage.py rate | — | — | **88%** |

The coverage.py JSON report records 443 missed lines, 157 partial branches, and 243
uncovered branch arcs. The combined rate is coverage.py's default combined line/branch
rate; statement and branch rates are shown separately above.

## Per-package snapshot

| Package | Stmts | Miss | Line % | Branches | Miss | Branch % |
|---|---:|---:|---:|---:|---:|---:|
| adapters | 144 | 9 | 94% | 36 | 7 | 81% |
| analytics | 225 | 5 | 98% | 66 | 5 | 92% |
| brokers | 1,168 | 302 | 74% | 316 | 156 | 51% |
| config | 91 | 2 | 98% | 18 | 1 | 94% |
| datalake | 128 | 5 | 96% | 34 | 5 | 85% |
| domain | 765 | 19 | 98% | 142 | 8 | 94% |
| execution | 611 | 24 | 96% | 154 | 17 | 89% |
| infra | 564 | 26 | 95% | 110 | 13 | 88% |
| interface | 166 | 14 | 92% | 32 | 5 | 84% |
| replay | 70 | 1 | 99% | 14 | 3 | 79% |
| runtime | 225 | 16 | 93% | 56 | 10 | 82% |
| sdk | 234 | 12 | 95% | 36 | 11 | 69% |
| strategy | 129 | 8 | 94% | 28 | 2 | 93% |
| root (`tradex_v3/__init__.py`) | 4 | 0 | 100% | 0 | 0 | 100% |
| **TOTAL** | **4,524** | **443** | **90%** | **1,042** | **243** | **77%** |

## Coverage interpretation

The v3 contract and parity suites are green, but coverage is not uniform across the
implementation. The lower aggregate rate is primarily caused by the provider client and runtime
surface added after the earlier 95% snapshot; it is not evidence that the domain and
execution contracts regressed. Coverage is a quality signal, not a feature-parity claim.

### Highest-value remaining targets

1. **Provider clients and broker helpers** — `brokers/dhan_client.py` (60% lines),
   `brokers/upstox_client.py` (56%), `brokers/provider_common.py` (50%), and
   `brokers/dhan_instruments.py` / `upstox_instruments.py` (79% each). These need
   controlled transport/auth fault-injection tests, not live credentials.
2. **Runtime startup and SDK edges** — `runtime/startup.py` (82% lines),
   `sdk/session.py` (91%), and `sdk/session.py` has the lowest SDK branch rate at 69%.
3. **Persistence and transport** — `execution/sqlite_store.py` (86%),
   `infra/provider_client.py` (78%), and `infra/transport.py` (85%). Add deterministic
   connection, timeout, authentication, and persistence-failure cases.
4. **Residual domain/analytics branches** — `domain/value_objects.py` (92%),
   `domain/serialization.py` (95%), `analytics/indicators.py` (93%),
   `analytics/reports.py` (92%), and `strategy/scanner.py` (92%).

## Strongly covered areas

The current suite provides complete or near-complete coverage for the frozen domain,
option-chain and historical-series contracts, analytics engine, fee/pricing and
reconciliation services, execution state machine, infrastructure stream/health paths,
and strategy engine. Exact per-file values should be taken from the reproducible
`term-missing` output rather than copied from this summary.

## Scope and release interpretation

This report describes the v3 clean-room tree only. It does not import or measure the
legacy implementation outside `v3/`, and it does not claim production broker parity for
paths that require credentials or live network behavior. Those functional and
non-functional parity limitations remain tracked in `docs/feature-parity.md` and the
API decision register.
