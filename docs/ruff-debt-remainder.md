# Repo-Wide Ruff Debt — Zero-Debt Completion Record

**Date:** 2026-07-31
**Branch:** `cleanup/remove-dead-temp-legacy-2026-07-31`
**Command:** `ruff check src tests`

## Result: ✅ Zero ruff findings

The 131 remaining findings documented in the previous inventory (below) were all
fixed in the final fix wave. `ruff check src tests` now reports **"All checks
passed!"**.

## Final Fix Wave (131 findings eliminated)

| Rule | Count | Disposition |
|---|---|---|
| `B017` | 52 | `pytest.raises(Exception)` → concrete exception. 51 sites target frozen-dataclass mutation tests (`FrozenInstanceError` — the classes are `@dataclass(frozen=True, slots=True, kw_only=True)`); 1 site in `test_gateway_data_probe.py` asserts `KeyError` (unknown-symbol lookup). One site (`test_ids_are_frozen`) asserts `TypeError` — `InstrumentId.value` is a read-only **property**, not a dataclass field, so mutation bypasses the frozen `__setattr__` and raises CPython's `TypeError: super(type, obj)` quirk. |
| `BLE001` | 32 | Narrowed exception types where safe (`value_objects` Decimal parse, `jwt_expiry` parse, `ws_decoder`, instrument-master fallbacks); intentional fail-closed/boundary catches annotated with `# noqa: BLE001 — <justification>` (risk manager, message-bus DLQ, health clock, batch skip with logging, token refresh, transport error mapping, ws reconnect, cache re-download, auth gates). |
| `DTZ005/007/011/001/006` | 23 | `datetime.now()` → `now(UTC)`; `date.today()` → `datetime.now(UTC).date()`; `strptime` → `replace(tzinfo=UTC)`; `fromtimestamp` → `tz=UTC`. Upstox/Dhan instrument adapters now yield tz-aware expiry consistently. |
| `RUF013/015/007/022`, `PERF102`, `SIM117` | 12 | `| None` annotations, `next(iter(x), default)`, `pairwise`→`zip`, sorted `__all__`, `for k in d`, merged `with` statements. |
| `S110/S112`, `TRY004`, `UP046`, `PYI034`, `FURB162`, `FLY002`, `EXE001`, `N999` | 12 | Logged instead of silent pass; removed `continue`; `TypeError`-check; PEP 695 generics; non-`self` return annotation; `fromisoformat`; f-string join; `chmod +x` shebang; per-file-ignore for the deliberate compatibility module name. |

## Issues caught & fixed during the wave

1. **`Decimal.InvalidOperation` does not exist (root cause of 18 test failures).**
   The exception class is module-level `decimal.InvalidOperation`; `Decimal.InvalidOperation`
   raises `AttributeError` inside the `except` clause itself. Fixed with
   `from decimal import InvalidOperation` in `src/domain/value_objects/__init__.py`,
   plus the same latent pattern in `src/plugins/brokers/common/market_data.py`
   `parse_decimal`. Repo-wide grep confirms zero remaining sites.
2. **FLY002 f-string conversion embedded Python comments into the CSV data.**
   The comments are now genuine Python `#` lines outside the parenthesized
   string concatenation; fixture content is byte-identical to the original join.
3. **`InstrumentId.value` is a property, not a field** — see the B017 row above;
   the honest `TypeError` assertion is documented in the test.

## Verification (final gate)

- **Full test suite:** `PYTHONPATH=src pytest -q` → **1675 passed, 2 skipped, 0 failed** (~8.3 min)
- **ruff:** `ruff check src tests` → **All checks passed!**
- **compileall:** clean
- **git diff --check:** clean
- **Code review:** `code-reviewer-deepseek-flash` — no actionable findings on the final wave.

## Note on the pre-commit hook

The repo's pre-commit hook runs `ruff --fix` (v0.4.4 hook vs. locally-installed
ruff 0.16.1); a fresh `ruff check src tests` is now clean regardless of version.

---

## Historical inventory (superseded — 131 findings, all fixed above)

*Recorded for archaeology; all items below were resolved in the final fix wave.*

- **Starting state:** 886 findings at the start of the cleanup pass; 778 fixed by
  the safe `ruff --fix` pass; 13 fixed by hand (`F821`×2, `F811`×2, `F841`×6,
  `RUF012`×2, `RUF059`×1); **131 remaining** (documented in the original
  `Remaining Findings by Rule` table: B017×52, BLE001×32, DTZ family×23,
  RUF013×3, RUF015×3, S110×3, SIM117×3, PERF102×2, plus 12 singles).
- **Semantic-safety audits performed:** FURB157 rewrites only touched
  integer-string `Decimal("0")`-style literals (no `Decimal(str(float))` → `Decimal(float)`
  in production `src/`); F401 removals verified against `__all__` exports and
  broker `register` entry points.
- **Non-blocking observation:** `test_risk_engine_property.py::test_engine_rule_order_matters`
  only wires a single rule ordering — a pre-existing test gap ("rule order matters"
  comparison never fully built). Flagged for awareness, not a regression.
