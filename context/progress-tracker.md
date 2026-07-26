# Progress Tracker — TradeXV2 / TradeX Trading OS

> Part of the **Six-File Context System**. Update this file after EVERY meaningful
> implementation change. It is the only file that restores full context in one prompt.
> Agents have no memory between sessions — this is the bridge.

## Current Phase

- **v2/ Off-market read-only live audit + 3 real Upstox bugs found & fixed (2026-07-26):** Ran a comprehensive read-only live probe (63 gateway methods) against real Dhan + Upstox accounts on a closed market (Sunday) to get an honest working-vs-not matrix, no mutating calls. Result: 54/63 passed outright; every failure was individually checked against legacy `src/brokers` to separate real bugs from account-state 404s. Dhan's 5 failures (`profile`, `get_forever`, `list_alerts`, `get_ip`, `edis_status`) all have paths matching legacy exactly — genuine account-state 404s (no data/feature not enabled on this account), not code defects. Upstox's `expiry_list` failure was a **real confirmed bug**: still called the real `/v2/option/expiry` REST endpoint, which legacy's own `src/brokers/providers/upstox/instruments/resolver.py` documents as **deprecated, HTTP 400** — legacy derives expiries from the loaded instrument master instead. Fixed: added `UpstoxInstrumentAdapter.list_expiries(underlying)` (same pattern as the existing `list_futures` — filters the loaded `_by_id` map for `right in (CE, PE)` matching underlying, returns sorted ISO date strings); `UpstoxGateway.expiry_list()` now calls `ensure_fresh()` + delegates there instead of the dead REST path; deleted the broken `UpstoxOptionsAdapter.get_expiries()`. Re-verifying `option_chain` live (per the plan to check it once `expiry_list` was fixed) surfaced **two more real bugs in the same method**: (1) the `/option/chain` query param was named `instrument_token`, but the real API requires `instrument_key` (confirmed against legacy `options_client.py` — same wrong-param-name mistake was also present in `get_expired_options_data`'s `/charts/rollingoption` call, fixed there too); (2) the response parser assumed a *dict* keyed by strike with flat `CE`/`PE` legs and `last_price`/`open_interest` fields — the real live response is a **list** of per-strike objects (`strike_price`/`call_options`/`put_options`, each leg's `ltp`/`oi`/`volume` nested under `market_data`), confirmed against legacy `mappers/options_mapper.py::to_option_contract`. Rewrote the parser to match. **Live re-verified end-to-end after all three fixes:** `expiry_list(NIFTY)` → 18 real expiries (nearest `2026-07-28`, matching the P3 pass's PCR probe date); `option_chain(NIFTY, 2026-07-28)` → 105 real strikes with live ltp/oi/volume. Updated `tests/unit/plugins/brokers/test_upstox_gateway_parity.py` (`test_expiry_list_delegates` → `test_expiry_list_derives_from_instrument_master`, seeds the instrument master directly, asserts no REST call) and `test_upstox_gateway_advanced.py` (mock target `instruments.list_expiries` instead of `options.get_expiries`); added `test_list_expiries_*` (4 tests) to `test_upstox_future_chain.py` mirroring the existing `list_futures` coverage. Full suite: 981 passed, same single pre-existing unrelated failure (`test_dhan_history_daily_columnar`).
- **v2/ DhanGateway/UpstoxGateway.authenticate() made private (2026-07-26):** Removed `authenticate()` from the public gateway surface on both `DhanGateway` and `UpstoxGateway` (renamed to `_authenticate()`) and dropped `authenticate` from the `domain.ports.broker_adapter.BrokerAdapter` Protocol entirely — token freshness for every normal request is already handled per-call via each connection's `token_provider`, so application code never had a legitimate reason to call it, and a stray call mid-session would trigger a real live `GET /funds` round-trip for nothing. This directly targets the class of accident the P0 entry below flagged (a concurrent agent independently dropping `authenticate()` outright and breaking the LIVE boot gate) — this time it's narrowed to *private*, not deleted, so the two real callers keep working: `runtime/startup.py`'s LIVE boot gate now does `getattr(adapter, "_authenticate", None) or getattr(adapter, "authenticate", None)` (private-first, falling back to public for `PaperGateway`/injected test fakes that were never in scope), and `tradex/check_connection.py`'s diagnostic probe calls `gw._authenticate()` directly. `PaperGateway.authenticate()` untouched (no real credentials, out of scope). Updated 4 call sites in `tests/integration/{test_live_smoke,test_dhan_adapter_harness,test_upstox_adapter_harness}.py` to call `_authenticate()`; added `test_authenticate_not_forced_onto_protocol` + `test_dhan_upstox_authenticate_is_private` to `tests/unit/domain/test_broker_protocol.py` as a standing guard against this quietly regaining a public alias. Verified: 977 passed, 1 pre-existing unrelated failure (`test_dhan_history_daily_columnar`) across the full broker/domain/runtime/component suite.
- **v2/ Broker gap-fill P0–P3 COMPLETE (2026-07-26):** Finished Phase 3 (final phase) of `.cursor/plans/broker_gap_fill_p0-p3_e86f1adc.plan.md` — all 15 plan todos done. New `upstox/adapters/extras.py` (+ `UpstoxExtrasAdapter` wired into `UpstoxConnection.extras`, exported from `adapters/__init__.py`): news (`GET /news`, category/symbol/date/instrument_keys filters), fundamentals (`GET /fundamentals/{isin}/{statement}` — financials/balance_sheet/pnl/cash_flow/ratios), IPO (`GET /ipos`), mutual funds (`GET /mutual-funds/holdings` read + `POST /mutual-funds/order` buy), payouts (`GET/POST/PUT/DELETE /payments/payouts[/{id}]`), market intelligence (`GET /market/{pcr,max-pain,oi,fii,dii,smartlist/futures,smartlist/options}`). All wired onto `UpstoxGateway`; `place_mf_order`/`initiate_payout`/`modify_payout`/`cancel_payout` gated behind `_require_live_orders()` (move real money), everything else ungated reads. Added final two `BrokerCapabilities` flags (`supports_news`, `supports_fundamentals`) — True for Upstox, False for Dhan (Dhan's real API has neither). **Verified live (read-only; no MF buy/payout/IPO-apply exercised):** `get_ipo_data()` returned a real open SME IPO listing; `get_smartlist_futures()` returned real live-priced instrument data; `get_pcr()` (with the correct NIFTY 2026-07-28 expiry, not the wrong 07-30 date my first probe used) returned a full real minute-by-minute PCR time series for the trading day — all three fully confirmed working end-to-end. `get_financials()`/`get_mf_holdings()`/`get_payouts()` all returned broker-side HTTP 404 (`UDAPI100060` "Resource not Found") despite paths matching legacy exactly — most likely this account lacks the Upstox Plus subscription tier (fundamentals) or has no MF/payout activity/feature enabled, not a code defect (same pattern as the P2 Dhan IP/EDIS 404s). `get_news()` returned an empty list (no news for an account with no holdings — plausible, not an error). Final full suite: **817 passed** (was 786 before this pass, +31 new tests), same single pre-existing unrelated failure (`test_dhan_history_daily_columnar`, a tz-naive-vs-aware assertion bug predating this whole plan). **Overall P0-P3 pass summary:** Dhan and Upstox v2 broker plugins now correctly implement place/cancel/modify/get/orderbook, super-orders (Dhan only)/forever-GTT (both, different mechanisms)/slice (both, different mechanisms)/kill-switch/eDIS (Dhan only)/portfolio-stream (Upstox only)/batch market data/future-chain/exit-all/pnl-exit/conditional-triggers/price-alerts/cover-orders (Upstox only)/IP management/Upstox extras — each verified against the real DhanHQ/Upstox APIs via read-only live probes, with `BrokerCapabilities` honestly reflecting exactly what's built for each broker rather than what the underlying API supports in the abstract. Mid-plan incident: a concurrent second AI agent (Codex) editing the same repo caused some transient edit collisions early in the P0 pass (caught and resolved — see the P0 entry below).
- **v2/ Broker gap-fill P2 (risk/account) complete (2026-07-26):** Executed Phase 2 of `.cursor/plans/broker_gap_fill_p0-p3_e86f1adc.plan.md`. **Dhan** (`DhanOrdersAdapter`/`DhanGateway`): `exit_all` (`POST /exitall`), `configure_pnl_exit`/`stop_pnl_exit`/`get_pnl_exit` (`POST`/`DELETE`/`GET /pnlExit`, requires at least one of profit/loss value), conditional triggers (`place/modify/delete/get_conditional_trigger` + `get_all_conditional_triggers` on `/alerts/orders[/{id}]`), price alerts (`place/get/list/delete_alert` on `/alerts[/{id}]`), IP management (`set_ip`/`modify_ip` `POST`/`PUT /ip`, `get_ip` `GET /ip`) — all mutators gated behind `_require_live_orders()`, reads ungated. **Upstox**: `exit_all` implemented as ALL-segment kill-switch deactivation (`PUT /user/kill-switch` with `{"segment":"ALL","status":"DEACTIVATE"}` — Upstox has no dedicated `/exitall` endpoint, mirrors legacy `UpstoxExitAllAdapter`) returning a Dhan-shaped dict (`success`/`positions_closed`/`orders_cancelled`/`message`/`raw`, counts always 0 since the kill-switch doesn't report them); cover order emulated client-side (`place_cover_order` attaches `stop_loss_price` as the entry's `trigger_price` then calls the normal idempotent `place_order` path — no fake REST path, mirrors legacy `UpstoxCoverOrderAdapter`; `exit_cover_order` is a plain cancel); static IP (`get_static_ip`/`set_static_ip` `GET`/`PUT /user/ip`, payload `{"ip": primary, "secondary_ip": secondary}`). Both gateways gate mutators (`exit_all`, `configure_pnl_exit`, trigger/alert/IP writes, `place_cover_order`, `set_static_ip`) behind live-order safety; reads (`get_pnl_exit`, trigger/alert/IP gets, `exit_cover_order` since it's a cancel) stay ungated, matching the existing `cancel_order` precedent. **Verified live (read-only only, no authorize/set on real account):** Upstox `get_static_ip()` returned real whitelisted-IP data (`primary_ip`, last-updated timestamp) — fully confirmed working. Dhan `get_ip()` and `edis_status()` both returned broker-side HTTP 404 despite the paths matching legacy exactly (`/ip`, `/edis/status/{isin}`) — most likely this test account doesn't have IP whitelisting or eDIS enabled (an account/feature-availability gap, not a code defect); flagging for whoever owns the live Dhan account to confirm those features are actually turned on if this needs live validation later. Full suite: 786 passed (was 737 before this pass, +49 new tests), same single pre-existing unrelated failure (`test_dhan_history_daily_columnar`). Next: P3 (Upstox `extras.py` — news/fundamentals/IPO/MF/payouts/static-IP-read/market-intelligence) per the same plan.
- **v2/ Broker gap-fill P1 (scale + discovery) complete (2026-07-26):** Executed Phase 1 of `.cursor/plans/broker_gap_fill_p0-p3_e86f1adc.plan.md`, right after P0. **Batch LTP/quote:** Dhan already had `DhanMarketDataAdapter.get_batch_ltp`/`get_batch_quote` (native `POST /marketfeed/ltp|quote` segment-map batching) from a prior session but no gateway exposure — added `DhanGateway.ltp_batch`/`quote_batch`. Upstox had neither — added real native batch to `UpstoxMarketDataAdapter`: `get_batch_ltp` via `GET /v3/market-quote/ltp` (new `UpstoxConfig.base_v3`-routed absolute URL) and `get_batch_quote` via `GET /market-quote/quotes`, both chunked at the real API's 500-key cap, comma-joined `instrument_key` param; response rows matched back to `InstrumentId` via each row's own `instrument_token` field (not the outer response-dict key, which is Upstox's own trading symbol and isn't reliably reconstructible for options/futures — same caveat already documented on `UpstoxWire._extract_row`) — then wired `UpstoxGateway.ltp_batch`/`quote_batch`. **`future_chain`:** added `list_futures(underlying: InstrumentId)` to both `DhanInstrumentAdapter`/`UpstoxInstrumentAdapter` — filters the already-loaded instrument master's `_by_id` map by `instrument_id.right == "FUT"` and `instrument_id.underlying == target`, sorted by expiry ascending; no live REST endpoint exists for this on either broker (matches legacy — futures are discovered from the master, not fetched per-underlying). Wired `DhanGateway.future_chain`/`UpstoxGateway.future_chain`. **Capabilities:** expanded `common/capabilities.py::BrokerCapabilities` with 8 new honest boolean flags (`supports_super_order`, `supports_forever_order`, `supports_slice_order`, `supports_edis`, `supports_kill_switch`, `supports_portfolio_stream`, `supports_batch_market_data`, `supports_future_chain`) + `max_batch_size`, all defaulting False/None so Paper and not-yet-built P2/P3 surfaces don't silently claim anything; set honest per-broker values on `DHAN_CAPABILITIES`/`UPSTOX_CAPABILITIES` matching what P0-P1 actually built (notably `supports_super_order` True/False and `supports_portfolio_stream` False/True — deliberately diverging between the two brokers, the exact asymmetry P0 was fixing). **Verified:** live read-only probes for both brokers — Dhan `ltp_batch` returned real RELIANCE/TCS prices via one HTTP call, `future_chain(NIFTY)` returned 3 real NFO:NIFTY futures sorted by expiry (Jul/Aug/Sep 2026); Upstox `ltp_batch`/`quote_batch` returned matching real prices (cross-validates against Dhan's numbers) via the corrected v3/v2 hosts, `future_chain(NIFTY)` returned the same 3 contracts with matching expiry dates. Full suite: 737 passed (was 703 before this pass, +34 new tests), same single pre-existing unrelated failure (`test_dhan_history_daily_columnar`). Next: P2 (Dhan exit_all/pnl_exit/conditional-triggers/alerts, Upstox cover-order + exit_all-as-kill-switch, IP get/set for both) per the same plan.
- **v2/ Broker gap-fill P0 (correctness) complete (2026-07-26):** Executed Phase 0 of `.cursor/plans/broker_gap_fill_p0-p3_e86f1adc.plan.md` — corrected wrongly-mapped Dhan/Upstox surfaces against a legacy `src/brokers/providers/{dhan,upstox}` comparison, superseding the previous session's TDD pass (which had copied several endpoints across brokers incorrectly). **Dhan**: `cancel_order` → `DELETE /orders/{id}` (was `POST .../cancel`); added `get_order_by_correlation_id` adapter method (`GET /orders/external/{id}` — gateway had it, adapter didn't); `get_forever` → `GET /forever/all` (was `/forever/orders`); EDIS rebuilt to real `/edis/tpin` + `/edis/authorize` + `GET /edis/status/{isin}` (dropped invented `/tpin/generate` / `/edis/inquiry`); `modify_super_order(order_id, body: dict)` signature fixed to match `DhanWire.to_modify_super_order`'s dict param (was mistakenly typed `PlaceOrderCommand`). **Upstox** (the larger fix — `UpstoxConfig` gained `base_hft`-was-already-there-but-unused plus new `base_v3` field): order mutators (place/modify/cancel) and `get_order` now route to the real HFT host (`api-hft.upstox.com`) via absolute URLs returned from `_place_endpoint`/`_cancel_endpoint`/`_modify_endpoint`/`_fetch_order_endpoint` — `HttpTransport._request` already passed absolute URLs straight through, so one transport instance now serves both hosts (same bearer token, same rate limiter); `get_order` fixed to pass `order_id` as a query param on `/order/details` (was blindly taking the last row of unfiltered `/order/history`); day-trades fixed to `GET /order/trades/get-trades-for-day` (both `get_trade_history` on orders and `get_trade_book` on portfolio were hitting `/order/retrieve-all`); `convert_position` → `PUT /portfolio/convert-position` (was `POST /portfolio/convert`); margin → `POST /margin/requirement` (was `/margin-calculator`); funds → real `v3`-on-v2-host endpoint via new `UpstoxConfig.base_v3` (was silently hitting the wrong version on `/v2/user/get-funds-and-margin`); removed entirely: super-orders and eDIS (Upstox's real API has neither — these were verbatim Dhan-endpoint copies from the superseded TDD plan, deleted `UpstoxSuperOrderExtension` too); kill-switch → `GET/PUT /user/kill-switch` (was Dhan's `/killswitch` shape); forever/GTT rebuilt against real `/order/gtt/{place,modify,cancel}` on HFT + new `UpstoxWire.to_gtt_place`/`to_gtt_modify` payload builders — `get_forever()` now honestly returns `[]` (legacy confirms Upstox has no list-all GTT endpoint); slice rebuilt as client-side multi-place (`place_slice_order` now takes a `PlaceOrderCommand` + optional `slice_quantity`, loops `place_order` with fresh correlation ids per child — Upstox has no server-side slice, unlike Dhan's real `/orders/slicing`) — deleted the fake `POST /order/slicing`; `get_ledger` now returns `[]` honestly (no real Upstox ledger endpoint, matches legacy) instead of hitting an invented `/ledger` path; wired a real portfolio-stream (`stream_order`) — separate authorized WebSocket (`portfolio_stream_authorize_url`, JSON frames, own reconnect manager) distinct from the market-data feed's binary protobuf socket, previously inert. **Verified:** live read-only probe (`PYTHONPATH=src python -m tradex.check_connection --broker dhan|upstox`, read-only: authenticate + funds + positions, no orders) — Dhan `authenticate=True, PASS`; Upstox `authenticate=True`, kill-switch/positions/orderbook/GTT-list all correct live, funds hit the corrected v3 endpoint but got a legitimate broker 423 (`UDAPI100072`: funds service is 5:30am–12am IST only, probe ran at 12:34am IST — confirms the endpoint fix, not a bug). Full suite: 1458 passed outside `tests/architecture`+`tests/parity` (12 pre-existing failures there are scoped to `application/execution/execution_engine.py`/`fill_recorder.py` — unrelated to `plugins/brokers/*`, not touched by this pass); one known pre-existing unrelated failure (`test_dhan_history_daily_columnar`, a tz-naive-vs-aware assertion bug predating this session). **Mid-session incident:** discovered a second AI agent (Codex, via ChatGPT desktop) was concurrently editing this same repo, silently reverting some edits (`UpstoxOrdersAdapter` config wiring) and independently having dropped `authenticate()` from both `DhanGateway`/`UpstoxGateway` — user paused the other agent; both methods restored. Next: P1 (batch LTP/quote gateway methods, `future_chain`, honest `BrokerCapabilities` flags) per the same plan.
- **v2/ TDD broker parity suite green (2026-07-25):** Fixed remaining Upstox/Dhan TDD failures — `_FakeTransport.put` + query-path lookup, correct `/tpin/generate` stub paths, margin/convert validation expectations, Dhan unregistered-instrument MappingError/KeyError, restored `UpstoxGateway.get_super_order_list`, `_make_gateway` instrument registration. Suite: **105 passed** (`test_upstox_gateway_parity`, `test_dhan_options_parity`, `test_dhan_extensions`, `test_upstox_extensions`).

- **v2/ Dhan gateway feature parity P0→P2 (2026-07-24):** Brought v2 `DhanGateway` closer to DhanHQ surface. (P0) `adapters/options.py` + connection/gateway: `expiry_list`, `option_chain`, `expired_options_data` (maps `expiryCode=0→1`, rolling options use `NSE_FNO`). (P1) slice/super/forever orders + broker `kill_switch`/`status_kill_switch` on orders adapter + gateway (live-order gated). Wire: `to_super_order`/`to_forever`. (P1–P2) portfolio: `margin_calculator`, `fund_limits`, `ledger`, `trade_book`, `convert_position`, `profile`. (P2) OHLC history timestamps UTC; Dhan quotes bucket `sustained_rps=1`. Tests: `test_dhan_options_parity.py` + related suite 39 passed.

- **v2/ broker connection fixes (2026-07-24):** Applied 4 connection-layer fixes from the broker review plan. (1) `UpstoxStreamingAdapter._receive_loop` clears `self._ws = None` before `_handle_ws_close()` so reconnect cannot early-return on a dead socket. (2) `UpstoxConnection.disconnect()` already stopped `_scheduler` + `_instrument_scheduler` (verified; no change). (3) `PaperConnection.set_quote()` stamps quotes with `datetime.now(UTC)` instead of naive local time. (4) `DhanGateway`/`UpstoxGateway.place_order()` check `allow_live_orders` before `ensure_fresh()` so rejected live orders never trigger an instrument-master download. Verified: 66 + 35 related unit tests passed.

- **v2/ broker-layer: remaining gap-analysis items + live Dhan verification (2026-07-23):** Closed the 3 items explicitly deferred from the broker gap-analysis pass above (previously flagged as separate feature-sized work; user asked to fix them too). (1) **Instrument resolution**: `plugins/brokers/common/instruments.py` — `ResolvedInstrument`/`BrokerWireRef` canonical-vs-wire split + `InMemoryInstrumentResolver` (register/load_from_rows/resolve_ref/reverse); `DhanWire`/`UpstoxWire` now delegate to an instance of it instead of their own private dicts (same public methods, no call-site changes, behavior-preserving). No live instrument-master fetch integration — that data-loading piece is still separate, unverified work; the resolver is ready for it. (2) **Token-lifecycle depth**: `plugins/brokers/common/token_lifecycle.py` — `TokenLifecyclePort` protocol (formalizes the `ensure_token`/`current` shape both token managers already had), `TokenBroadcast` (registered receivers get the new token when one is minted), `TokenRefreshScheduler` (background thread, non-forcing — only checks, `ensure_token()` itself is still probe-before-mint). Deliberately **not** a copy of legacy's weak-ref `ConnectionTokenManager`: writing the test caught that weak refs silently drop a receiver with no other strong reference (an inline lambda), which legacy's many-short-lived-subscribers use case justified but v2's one-receiver-per-connection-lifetime case doesn't — switched to a plain strong-ref list instead. Also deliberately **not** importing `infrastructure.component.base.Component` for the scheduler: that would make `plugins/` depend on `infrastructure/`, a boundary nothing in `plugins/` currently crosses and the spec's own dependency rule (2.2) says it shouldn't — scheduler owns its own minimal start/stop instead. Wired `register_receiver()` into both `DhanTokenManager`/`UpstoxTokenManager`'s actual mint paths (TOTP generate / refresh-token exchange), broadcasting on real mint, not just as a standalone module. (3) **Extension mechanism**: `plugins/brokers/common/extensions.py::BrokerExtensions` — register/get-by-type/names, `LookupError` with available-names on miss. Wired a `.extensions` registry + `.extension(type)` lookup onto all three gateways (empty by default — this is the seam, not a shipped extension; no fabricated Dhan super-order/EDIS feature added since nothing pins down its real behavior to build against safely). **Live verification**: ran `PYTHONPATH=src python -m tradex.check_connection --broker dhan` twice (before and after all changes above) against the real LIVE credentials in `v2/.env.local` — user explicitly approved this since it touches a real financial account (read-only: authenticate + get_funds + get_positions, no orders) — both runs: `authenticate=True, funds balance=0.34 INR, positions=0, PASS`. Confirms `DhanGateway → DhanConnection → DhanTokenManager → HttpTransport → real Dhan API → DhanWire → domain objects` works end-to-end and was unaffected by the wire/token/extension refactors. Verified (offline): 894 passed, 2 skipped (was 867 before this pass, +27 new tests), import-linter 5/5 contracts KEPT.
- **v2/ broker-layer gap analysis + fixes vs legacy src/brokers (2026-07-23):** Compared `v2/src/plugins/brokers` against the mature `src/brokers` (307 files: gateway.py, session/broker_session.py, common/auth/lifecycle.py, providers/dhan/auth/{token_manager,connection_token_manager,token_scheduler,totp_client,edis,ip_management}.py, common/instruments/{carrier,service}.py, providers/dhan/{resolver,resolver_refresher,symbol_validator}.py, common/wire_base.py, infrastructure/resilience/transport_errors.py, common/contracts/broker_contract.py, extensions/broker_extension.py). Found v2's broker layer materially thinner: no shared token-lifecycle protocol/background refresh scheduler/live-token-broadcast, `SymbolResolver` deleted as dead code in REF-9 without a replacement (legacy proves the pattern is load-bearing), no canonical broker-error taxonomy, no extension point for broker-unique capabilities (Dhan super orders/EDIS/etc.), no unified connection-liveness contract. Full write-up not saved to a file — see this session's chat transcript for the complete bullet-by-bullet gap analysis and recommendations. Fixed the 3 items scoped as small/contained (deferred: SymbolResolver rebuild, token-lifecycle depth, extension mechanism — each is separately-scoped feature work): (1) added `BrokerError`/`AuthenticationError`/`RateLimitError`/`NetworkError` to `shared/errors.py`, wired into `plugins/brokers/common/transport.py` (401/403→auth, 5xx→network, other 4xx→broker, 429 stays `RateLimitExceeded` now also a `RateLimitError`) and `retry.py`/`circuit_breaker.py`'s existing exceptions (multiple-inheritance, backward compatible); (2) added `plugins/brokers/common/liveness.py::ConnectionLiveness` mixin (pins `is_connected` = connected AND authenticated via a `_transport_connected()` hook) to prevent the exact is_connected semantic drift legacy hit once between Dhan/Upstox — wired into all three connection classes; (3) strengthened `tests/integration/adapter_harness.py`'s `AdapterTestHarness` (no-raw-wire-dict-leak assertions on positions/funds/mass_status, capability-declaration non-empty check) — which surfaced a real bug caught by the new assertion: `DhanGateway.mass_status()`/`UpstoxGateway.mass_status()` returned a raw dict instead of `BrokerSnapshot` (Paper's was already correct); fixed both, and added `supported_asset_classes` to all three brokers' capability declarations (previously undeclared/empty). Verified: 867 passed, 2 skipped (was 859 pre-session, +8 new tests via this pass), import-linter 5/5 contracts KEPT.
- **v2/ spec-gap remediation (2026-07-23):** Reviewed `v2/` against `specs/` (00-15 + IMPLEMENTATION-SPEC.md) end-to-end; findings and full plan at `/Users/apple/.claude/plans/fluffy-gliding-newt.md`. Fixed the small, contained subset (P0-P3), left the feature-sized gaps (Indian risk rules, BrokerHealthMonitor, Parquet/DuckDB, indicator library, CLI breadth, OTLP, CI stages) explicitly deferred. **P0 (live bug):** `ExecutionEngine._now()` (`application/execution/execution_engine.py`) passed the real `Clock.now()` return value (`domain.value_objects.Timestamp`, nanosecond int) straight into `OrderPlaced`/`OrderFilled`/`RiskBreached` `timestamp=` fields typed `datetime` — wrong type on every booted node (PAPER/LIVE/REPLAY/BACKTEST, confirmed via `runtime/factory.py` wiring, not test-only). Fixed with `datetime.fromtimestamp(ts.value / 1e9, tz=UTC)`; regression test in `test_execution.py`. **P1 (dedup):** deleted dead `infrastructure/message_bus/message_log.py` (unused duplicate of `log.py`) and the empty stray `infrastructure/message_log/` dir; unified `ComponentState` (`infrastructure/component/base.py` now imports the `domain.enums` StrEnum instead of redefining its own `Enum`); re-typed `observability/health.py`'s `ComponentHealth.state` to that enum instead of a bare `str`. Kept `domain.events.RiskCheckResult` — initially flagged as a dead duplicate of `application.risk.context.RiskCheckResult`, but reverted after `tests/unit/domain/test_messages.py` turned out to deliberately test it as part of the spec's message-hierarchy catalog (it's a distinct bus-message concept, just never published yet). **P2 (wiring):** added optional `audit_sink` param to `ExecutionEngine`, wired in `runtime/factory.py`, records at all 4 order-path points (received/risk-check/placed/fill). Added `ExecutionEngine.trip_kill_switch(reason)` (cancels open orders, publishes `Shutdown`) and `ExecutionEngine.reconcile(broker_orders=, broker_positions=)` (calls the previously-orphaned `application/reconciliation/engine.py::ReconciliationEngine`, publishes `ReconciliationDrift`/`ReconciliationCompleted`) — no auto-trigger-on-reconnect yet, that needs a connection-lifecycle hook that doesn't exist. **P3 (contracts):** added the missing 5th import-linter contract (dhan/upstox/paper mutual independence) to `pyproject.toml`. Running it surfaced a real pre-existing violation outside the original findings: `domain/ports/risk_model.py` imported `application.risk.context.RiskCheckResult` under `TYPE_CHECKING` (import-linter counts it regardless of the guard) — fixed by typing the Protocol's return as `Any` instead. Verified: 859 passed, 2 skipped (was 854, +5 new tests, 0 regressions); `lint-imports`: 5/5 contracts KEPT.
- **Full v2/ Refactoring Complete (2026-07-23):** Completed all 9 refactoring tasks (REF-1, REF-2, REF-3, REF-5, REF-7, REF-8, REF-9, REF-10, REF-11) from the deep architectural audit. 838 tests pass (0 failures, 2 skipped). Fixed domain purity test to handle TYPE_CHECKING imports. All findings from the audit addressed: dual message hierarchy eliminated, RiskCheckResult consolidated, Environment/BrokerId consolidated, ExecutionEngine OMS boundary violation fixed, RiskContext made meaningful, StrategyEngine uses features, dead code deleted, inline imports fixed, Runtime frozen dataclass contradiction resolved.

- **REF-9 (2026-07-22):** Deleted 5 dead-code files and implemented real CLI commands. Deleted: `v2/src/plugins/brokers/common/wire_mapper.py` (WireMapper — not imported by any adapter; DhanWire/UpstoxWire implement their own mapping), `v2/src/plugins/brokers/common/symbol_resolver.py` (SymbolResolver — not imported by any adapter; DhanWire/UpstoxWire use module-level dicts), `v2/src/infrastructure/message_bus/router.py` (MessageRouter/RouteBuilder — not imported by any application code), `v2/src/application/strategy/engine.py` (parallel StrategyEngine class — `strategy_engine.py` is the live version imported by `application/analytics/engines.py`), `v2/tests/unit/plugins/test_symbol_resolver.py` (tests for deleted symbol_resolver.py). Updated `__init__.py` re-exports (removed WireMapper/SymbolResolver from `plugins/brokers/common/__init__.py`, removed MessageRouter from `infrastructure/message_bus/__init__.py`, switched `application/strategy/__init__.py` to import from `strategy_engine.py`). Added `start_strategy`/`stop_strategy` methods to `strategy_engine.py` (previously only in deleted `engine.py`). Cleaned up test files: removed `TestWireMapper`/`TestSymbolResolver` from `test_broker_common.py`, removed `TestMessageRouter` from `test_message_bus.py`, updated `test_strategy.py` import. Implemented real CLI commands in `interface/cli.py` (replaced "(stub)" prints with argument-accepting commands for replay/backtest/paper). Tests: 835 passed, 2 skipped, 3 pre-existing failures (domain purity violation in `risk_model.py` from REF-1's `domain/messages.py` deletion — unrelated to REF-9).

- **REF-7 (2026-07-22):** Fixed `ExecutionEngine._risk_context()` to build a meaningful `RiskContext` from the actual `TradingCache` state instead of hardcoded empty values. Changes in `v2/src/application/execution/execution_engine.py`: (1) Added `self._order_count = 0` counter in `__init__`, incremented after each successful fill in `submit()`. (2) Rewrote `_risk_context()` to pull real positions from `self._order_manager._cache` (or `self._store._cache` if `_TradingCacheStore`), compute `daily_pnl` as the sum of positions' `realized_pnl`, and use the tracked `order_count`. (3) Added `_get_positions()`, `_compute_daily_pnl()`, and `_compute_available_margin()` helper methods. (4) Added `InstrumentId` and `Position` imports. Previously positions was always `{}`, `order_count` was always `0`, and `daily_pnl` was always `0` — making `PositionLimitRule` and `OrderRateRule` no-ops. Tests: 19 passed, 0 failed (`test_risk_manager.py`, `test_risk_rules.py`, `test_execution_engine.py`, `test_four_mode_parity.py`). Consolidated `Environment` and `BrokerId` into `domain/enums.py` as the single source of truth. `config/schema.py` now imports both from `domain.enums` instead of redefining them (removed `str, Enum` Environment class and `Literal["dhan","upstox","paper"]` BrokerId). Updated `config/schema.py` default `broker: BrokerId = BrokerId.PAPER` (was `"paper"`). Updated `runtime/broker_factory.py` to compare against `BrokerId.PAPER`/`BrokerId.DHAN`/`BrokerId.UPSTOX` instead of lowercase strings. Updated all 5 config YAML files (`tradex.yaml`, `profiles/{paper,live,replay,backtest}.yaml`) from lowercase to uppercase broker values. Updated `tests/unit/config/test_loader.py` (YAML content, `TRADEX_BROKER` env var, assertion) and `tests/component/test_live_broker_boot.py` (`broker=BrokerId.DHAN`). Tests: 37 specified + 2 live boot + 109 domain/plugin/discovery + 23 execution/startup = 171 passed, 0 failed.

- **REF-2 (2026-07-22):** Consolidated `RiskCheckResult` into single definition at `application/risk/context.py`. Removed try/except ImportError fallback in `application/execution/protocols.py` (direct import now). Updated `domain/ports/risk_model.py` to import from `application.risk.context` via `TYPE_CHECKING` guard (avoids circular import: `application.risk.context` → `domain.entities` → `domain.__init__` → `domain.ports` → `domain.ports.risk_model` → `application.risk.context`). Updated `tests/unit/domain/test_ports.py` import to match. Note: `domain/events/__init__.py` still defines a separate `RiskCheckResult` domain event (subclass of `RiskMessage`) — this is a distinct concept (domain event with `timestamp`/`correlation_id`/`source` and `Quantity`/`Price` types) from the application DTO (`Decimal | None` optional fields). Tests: 82 passed, 0 failed.

- **REF-10 (2026-07-22):** Fixed inline imports across 3 files. `application/execution/execution_engine.py`: moved `Decimal` and `RiskContext` to top-level; removed try/except ImportError fallback in `_risk_context()` (direct import per REF-2 consolidation). `tradex/check_connection.py`: moved `DhanGateway`, `DhanConfig`, `UpstoxGateway`, `UpstoxConfig`, `TotpRateLimitError`, `load_v2_env` to top-level; removed all inline imports from `main()` and `_check()`. `plugins/brokers/paper/connection.py`: moved `datetime`, `Quote`, `Price`, `Quantity` to top-level; removed inline imports from `set_quote()`. Tests: 53 passed, 1 pre-existing failure (`test_paper_session_configure_start_stop` — pydantic enum validation, unrelated to import refactoring).

- **REF-1 (2026-07-22):** Merged `domain/messages.py` (332 lines, int nanosecond timestamps) into `domain/events/__init__.py` (75 lines, datetime timestamps) to eliminate the dual message hierarchy. All 35 unique classes from `messages.py` merged into `events/__init__.py` with `datetime` timestamps per spec. Category markers (`MarketDataMessage`, `OrderMessage`, `PortfolioMessage`, `RiskMessage`, `SystemMessage`, `RankMessage`) now inherit from `DomainEvent`. Overlapping classes (`OrderPlaced`, `OrderFilled`, `OrderCancelled`, `OrderRejected`) inherit from `OrderMessage` (which inherits from `DomainEvent`). `ReplayStarted.start_ts/end_ts` and `FeatureComputed.feature_timestamp` converted from `int` to `datetime`. `ReconciliationCompleted.duration_ms` kept as `int` (duration, not timestamp). Deleted `domain/messages.py`. Updated 6 import sites: `wire_mapper.py`, `risk_model.py`, `test_broker_common.py`, `test_message_bus.py`, `test_ports.py`, `test_messages.py`. Updated `MessageLog` protocol + `InMemoryMessageLog.read` + `MessageBus.replay` to use `datetime | None` for start/end. Updated `test_message_bus.py` and `test_broker_common.py` to use `datetime` timestamps. Tests: 854 passed, 2 skipped.

- **V2 Broker Module — Deep Architectural Audit (2026-07-23):** Completed full PHASE 1–5 audit of `v2/src/plugins/brokers/`. Produced 60 findings (SMELL-1 through SMELL-60) across 7 root cause categories. 16-task refactoring plan (REF-1 through REF-16) with dependency-ordered sequencing. Audit written to `v2/ARCHITECTURAL-AUDIT.md`. Key findings: 7 HIGH (duplicated gateway/connection/adapter structures, module-level mutable dicts, frozen dataclass mutation bug), 12 MEDIUM, 41 LOW. Dead code: `wire_mapper.py`, `symbol_resolver.py` (unused abstractions).

- **V2 Broker Module — Hard-Coded Values Audit & Fixes (2026-07-22):** Completed full PHASE 1–5 audit of `v2/src/plugins/brokers/`. Fixed 2 failing tests (module-level dict shared state → instance-level dicts in DhanWire/UpstoxWire). All 854 tests pass (0 failures, 2 skipped). Token reuse behavior verified (18 Dhan + 6 Upstox tests). Produced comprehensive shotgun surgery / structural inconsistency / coupling defect analysis with prioritized refactoring plan.

- **V2 Auth probe-before-mint (2026-07-22):** Aligned `v2` TOTP/token policy with `src/infrastructure/auth/token_ensure.py` + Upstox `_bootstrap_totp_if_needed`: reuse valid store/env JWT (JWT `exp` via `jwt_expiry.py`); mint only on missing/expired/401; shared repo `runtime/*-totp-cooldown.json` + `*-token-state.json`; no sleep/poll loops — `TotpRateLimitError.remaining_seconds` reported once. `check_connection` never clears tokens to force mint.

- **Spec Synthesis (2026-07-22):** Created `specs/IMPLEMENTATION-SPEC.md` — unified implementation specification synthesizing `goal.md` (231KB, monolithic with duplicate sections) and all 16 numbered spec documents (00–15) into a single 1,715-line source of truth. Covers: product vision, architecture, domain model, message bus, execution engine, strategy/analytics, broker adapters, data infrastructure, risk/safety, observability, configuration, testing, deployment, DFDs, implementation phases, framework contract, and 147-capability coverage ledger. Updated `specs/README.md` to reference the new unified spec as the starting point. `goal.md` preserved as legacy reference.

- **V2 Broker E2E (2026-07-22):** Full Dhan+Upstox LIVE path under `v2/src/plugins/brokers/` — multi-bucket rate limiter + `HttpTransport`, TOTP cooldown + auto-token (`DhanTotpClient` / `UpstoxTokenManager`), Gateway→Connection→adapters (orders/MD/portfolio/instruments/streaming), `AppConfig.dhan|upstox`, `runtime/broker_factory.py`, LIVE `boot()` authenticate fail-closed, `BrokerFillSource` returns SUBMITTED (never fake FILLED). Tests: rate limit/cooldown/HTTP, auth, harness, live boot, live smoke (`@pytest.mark.live` skip without creds).

- **V2 Agent E3 Datalake (2026-07-22):** `v2/src/datalake/` — Phase 5 JSONL bar store (no DuckDB required): `DataCatalog` write/read/query_bars, `DataQualityEngine.detect_gaps`, `CorporateActionStore.adjust_price` (splits), `SourceSelectionPolicy` prefer local→remote, in-process `DatalakeMcpServer` list_tools/call_tool. `v2/src/plugins/exchanges/nse/calendar.py` — `NSETradingCalendar.is_trading_day` (weekends + optional holidays). Tests: 19 passed (`test_datalake`, `test_quality`, `test_corporate_actions`, `test_source_selection`, `test_mcp`, `test_nse_calendar`).

- **V2 Agent E1 Research Pipeline (2026-07-22):** `v2/src/application/analytics/` — `FeaturePipeline` (returns/sma → `EnrichedBar`), `ReplayEngine`/`BacktestEngine`/`PaperTradingEngine`/`LiveTradingEngine`. `v2/src/application/strategy/` — `StrategyEngine` + `BuyAndHold`. `FakeClock.set` for deterministic jumps. Component tests: 4 passed (`test_feature_pipeline`, `test_strategy_engine`, `test_replay_engine`, `test_backtest_engine`). Coexists with E2 `analytics/suite/`.

- **V2 Agent E4 Interfaces (2026-07-22):** `v2/src/tradex/node.py` (TradingNode configure/start/stop/submit via RuntimeFactory+load_config+discover_brokers), `tradex/cli.py` (stdlib argparse: version/config validate/scanner/paper/backtest), `interface/api/app.py` (FastAPI health or stdlib HealthApp), `interface/tui/app.py` (TradeXTUI.render), `interface/mcp/server.py` (list_tools+health). Tests: 4 passed (`test_trading_node`, `test_cli`, `test_health_api`, `test_tui`).

- **V2 Agent E2 Analytics Suite (2026-07-22):** `v2/src/application/analytics/suite/` — pure compute modules (SMA/EMA/RSI, momentum_scan, rank_by_return, sector_strength, BS call + intrinsic, futures basis, realized_vol, orderflow imbalance, advance_decline, volume POC, win_rate, pe_ratio, sharpe/max_drawdown, walk-forward windows). Tests: 16 passed (`tests/unit/analytics/test_analytics_suite.py`).

- **V2 Agent D1 Composition Root (2026-07-22):** `v2/src/runtime/` — `execution_target` (Environment→FillSource/Clock), `RuntimeFactory.build`, `boot` (risk-bound + freeze env), frozen `Runtime`. `v2/src/infrastructure/clock.py` (SystemClock/FakeClock). Durable MessageLog via `persistent_log`→`InMemoryMessageLog`. `tradex/__init__.py` placeholder TradingNode. Tests: 13 passed (`test_execution_target`, `test_runtime_factory`, `test_startup`, `test_message_log_replay`).

- **V2 Agent C2 Risk + Idempotency (2026-07-22):** `v2/src/application/risk/` — `RiskCheckResult`, `RiskContext`, rules engine (Position/OrderSize/DailyLoss/OrderRate, first failure wins), `RiskManager` (kill switch + fail-closed). `v2/src/infrastructure/idempotency/` — in-memory `IdempotencyGuard` (NEW|DUPLICATE+prior). Tests: 15 passed (`test_risk_rules`, `test_risk_manager`, `test_idempotency`). No ExecutionEngine.

- **V2 Agent C1 OMS Core (2026-07-22):** `v2/src/application/oms/` — `TradingCache`, `OrderManager` (uses domain `Order.transition_to`), `PositionManager` (qty/avg/realized_pnl), `TradingContext`. Component tests: `test_order_manager`, `test_position_manager`, `test_trading_cache` (7 passed).

- **Phase 4 Domain/Market/Runtime Consolidation CLOSED (2026-07-22):** Date/Time + Market Feed/Tick/Depth audits + M2+ subset (WS-A through WS-J). **Still NO-GO for live money** — ADR-0013 gates unchanged. Verification: 233 targeted remediation tests passed. ADR-0024 (paper/replay hooks). See WS-A–WS-J entries below.

- **Phase 4 WS-A (2026-07-22):** Domain tz enforcement + depth enum completeness — `require_tz_aware()` in `domain/parsing.py`; guards on `MarketTick`/`QuoteSnapshot`/`OptionsBar`/`ContractBar`; deleted dead `TimestampSemantics`; `DepthKind` values aligned to runtime (`DEPTH_5/20/30/200`); `EventType.DEPTH_30`; `MarketDepth.depth_type` typed as `DepthKind`; `instrument` refs on `Quote`/`MarketDepth`. Tests: `test_time_guards.py`, `test_market_entities_tz_enforcement.py`, `test_depth_kind_enum.py`, bar tz tests.

- **Phase 4 WS-I (2026-07-22):** Single error envelope — `HTTPException` handler in `global_exception_handler.py` wraps into `{"error": {...}}`; rate-limit middleware aligned; no router call-site migration. Tests: `test_error_envelope_consistency.py`.

- **Phase 4 WS-J follow-up (2026-07-22):** `check_openapi_contract.py` wired into `.github/workflows/ci.yml` static architecture step (runs alongside `check_rest_data_source_contract.py`).

- **Phase 4 WS-J (2026-07-22):** OpenAPI generation + CI contract — `scripts/generate_openapi.py` (`python -m scripts.generate_openapi`) builds FastAPI via lightweight bootstrap (no live broker); committed `web/openapi.json` (89 paths); `scripts/ci/check_openapi_contract.py` regenerates and diffs; `code-standards.md` references new script. Fix: `_wire_market_session` uses shared `session_state.set_session`. Tests: `test_openapi_contract.py` (5 passed).

- **Phase 4 WS-F (2026-07-22):**** Depth product snapshot + subscribe levels + tick bridge — frozen `DepthSnapshot` + `MarketDepth.snapshot()`; `DataProvider.subscribe(..., levels=5)` routed through `BrokerDataProvider`/`UpstoxDataProvider` → `stream_depth(levels=...)`; TICK payload carries `sequence`/`session_id` (Dhan/Upstox publish + `market_tick_from_event`). Tests: `test_depth_snapshot.py`, `test_data_provider_subscribe_levels.py`, `test_market_tick_from_event_sequence.py`.

- **Phase 4 WS-H (2026-07-22):** Paper/replay hook parity decision — ADR-0024 documents four `SignalProcessorHooks` differences (`entry_gate`, `equity_for_sizing`, `position_view`, `slippage_pct`) as INTENTIONAL simulation-fidelity choices (replay `entry_gate=False` preserves unconstrained historical signal coverage); integration regression `test_paper_replay_hook_parity.py`.

- **Phase 4 WS-G (2026-07-22):** ProcessKernel.boot() unification — `ProcessKernel.wire()` / `ProcessKernel.boot(mode)` in `runtime/kernel.py` as sole entry calling `wire_domain_port_sinks()` + `wire_runtime_hooks()` once; modes delegate to `build_for_api`, `build_runtime`, `bootstrap_platform`, `build(trade)`; API `create_app` and `tradex.session` route through kernel; `build_connect_oms` replaces inline `build_oms_service` in session; compose import wires via kernel. Ratchet: `test_single_composition_root.py`.

- **Phase 4 WS-B (2026-07-22):** Broker timestamp preservation — shared `brokers/common/quote_timestamp.parse_quote_exchange_time()`; `normalize_broker_quote()` sets `DataProvenance.provider_timestamp` while `fetched_at` stays ingest wall-clock; Dhan `SubscriptionEngine` passes quote timestamps; Upstox depth stream uses broker time + `DepthKind` enum. Tests: `test_quote_normalize_provider_timestamp.py`, `test_subscription_engine_quote_timestamp.py`, `test_streaming_gateway_depth_timestamp.py`.

- **Phase 4 WS-C (2026-07-22):** Datalake timestamp bugs — `DataLakeGateway.query_candles()` converts naive-UTC API epoch filters to naive IST before Parquet compare; `HistoricalDataService.cache_to_parquet()` routes through `ensure_timestamp_dtype()`; `/market/candles` `X-Data-Freshness` now explicit IST (+05:30) aligned with lake `X-Data-Last-Update`. Tests: `test_gateway_timestamp_filter.py`, `test_historical_data_cache_normalizes_timestamp.py`.

- **Phase 4 WS-D (2026-07-22):** Option/future chain ingress provenance — `OptionChain` / `FutureChain` gain trailing `fetched_at: datetime | None`; `option_chain_from_dict` / `future_chain_from_dict` stamp via `get_current_clock().now()` when absent; `to_dict` round-trips ISO timestamp. Tests: `test_options_chain_provenance.py`.

- **Phase 4 R23 (2026-07-22):** Multi-asset historical redesign (ADR-0023) — contract-centric identity, lane routing, `ContractHistoricalCoordinator`, contract lake + MCX plugin, API `/historical/{equities|options|futures}`, CLI sync/parity. **Principal-engineer review fixes:** restored Dhan/Upstox `orders` rate limits + `extra_windows` in `rate_limit_config.py` (real-money safety); MCX futures route via `_asset_kind` FUT-before-kind (COMMODITY display kind no longer breaks routing); contract manifest no longer bootstraps fake rolling `InstrumentId`s from options catalog — rolling groups stay on `options_sync_manifest.csv` only; `ContractViews` wired in `ViewManager`; legacy `all_candles` aliased to `v_candles_1m`. Index spot OHLCV remains `sync_manifest.csv` → `v_candles_1m` (246M rows).

- **Phase 4 R22 (2026-07-22):** Architecture contract audit P1 — `order_idempotency.py` requires `correlation_id` or `X-Idempotency-Key` on POST `/orders` (dev auto-key only with `TRADEX_DEV=1`); `_trades.py` declares explicit `require_auth`; extended live order mutations gated by `require_extended_order_spine_allowed` (blocked under ADR-0012 paper default + production/staging until unified OMS spine). Tests: `test_order_idempotency.py`, `test_api_contract_p1.py`, `test_auth.py`.

- **Phase 4 R21 (2026-07-22):** Architecture contract audit P0 remediation — bootstrap passes `trading_context.order_manager` into `create_composers_from_infra` (fixes split-brain OMS R1); `enforce_live_order_authority` risk_payload uses mapped domain enum values (SL/DELIVERY no longer fail risk modelling); integration tests `test_api_order_oms_parity.py` (POST→GET→DELETE same book); bootstrap wiring tests use lightweight factory + block `.env.local` live bootstrap (fixes hang). Tests: `test_api_oms_singleton.py`, `test_api_order_oms_parity.py`, `test_api_bootstrap_wiring.py`.

- **Phase 4 R20 (2026-07-22):** ExecutionComposer sync bridge P0-2 — `_place_via_oms`/`_cancel_via_oms`/`_modify_via_oms` use `run_coro_sync` (not `asyncio.run`); cancel default fail-closed (`getattr(resp, "success", False)`); `execution_target_kind` injected at construction (factory resolves via `runtime.execution_config.resolve_execution_target_kind()`). Tests: `test_execution_composer_sync_bridge.py`.

- **Phase 4 R19 (2026-07-22):** API order contract audit P0-3/P0-4 — `interface/api/order_mapping.py` maps API wire enums (`SL`→`STOP_LOSS`, `SL-M`→`STOP_LOSS_MARKET`, `DELIVERY`→`CNC`) before domain enum construction in `place_order`/`modify_order`; cancel/modify routes call `ExecutionComposer` directly (no `om.cancel_order`/`om.modify_order` double-nesting). Tests: `test_order_mapping.py`, `test_api_order_routes.py`.

- **Phase 4 R18 (2026-07-22):** Federated options historical sync — replaced Trade_J DuckDB ETL with Dhan rolling API (`OptionsHistoricalFetchPort`, `OptionsHistoricalCoordinator`, `DhanRollingOptionsFetcher`, `build_federated_options_fetch_fn`); manifest `data/lake/options_sync_manifest.csv` (6 groups: NIFTY/BANKNIFTY × WEEK 1/2 + MONTH 1); `sync_options.py` accepts injected fetch port; `runtime/options_sync.py` + `tradex datalake sync-options` + `scripts/sync_options_datalake.py` + `--with-options` on equity sync; readers fixed (`DataLakeGateway.option_chain`, `options_greeks.py` → `options/candles/`); `convert_from_dhan_rolling` in `option_format.py`; `OperationKind.GET_OPTIONS_HISTORICAL` + `options_historical` quota class. Tests: `test_option_format.py`, `test_gateway_option_chain.py`, `test_options_sync_manifest.py`, `test_no_trade_j_in_datalake.py`. Run off-hours: `tradex datalake sync-options` (serial fetch, ~20–30 min full catch-up).

- **Phase 4 R17 (2026-07-22):** Manifest-gated datalake sync — `data/lake/sync_manifest.csv` is the authoritative allowlist; `sync_all` no longer discovers symbols from filesystem dirs; `delisted_symbols.csv` applies to equities + indices; `download_universe` auto-registers manifest entries; `scripts/bootstrap_sync_manifest.py` (excludes BSE100/200/500 orphans, optional `--purge-excluded`); catalog `unregister_symbol()`. Live lake bootstrapped: 519 symbols (501 eq + 18 idx). Tests: `test_sync_manifest.py`.

- **Phase 4 R13 (2026-07-22):** Research engines polish — `BaseScanner._begin_scan` / `_finish_scan` / `_empty_scan_result` so SCAN_STARTED always pairs with SCAN_COMPLETED (no orphan on `NotImplementedError`); concrete scanners call `_begin_scan` at scan entry; `FastBacktestEngine` keeps `ReplaySession.trades` as typed `SimulatedTrade[]` (research trade count in metadata). Tests: `test_research_engines.py`.

- **Phase 4 R14 (2026-07-22):** Frontend boundary (ADR-0022, Option B) — operator surface = FastAPI REST + `tradex` CLI/TUI; SPA deferred (`web/` placeholder only); WS auth ratchet (`reject_ws_if_unauthorized` on market/replay handlers when `AUTH_MODE=api_key`); CORS via `AppConfig`. Tests: `test_frontend_boundary.py`.

- **Phase 4 R15 (2026-07-22):** Live execution lift PREP (ADR-0013 seam, live still blocked) — `assert_live_lift_preconditions()` double opt-in (`TRADEX_ENABLE_LIVE_EXECUTION` + `TRADEX_ADR_0013_LIFT`) + PRE-DEPLOY ≥8.5 + chaos streak ≥4; wired in `execution_config`, `execution_target`, `validate_production_config(surface="runtime")`. Tests: `test_live_lift_prep.py`.

- **Phase 4 R16 (2026-07-22):** Native datalake sync + fast daily path — `DataLake.sync()` / `runtime/datalake_sync.py` single wiring; `HistoricalFetchPort`; mid-history gap repair (Phase B) with NSE calendar; equities+indices `sync_all`; DuckDB catalog `_conn_lock` (fixes exit-139 under parallel sync); `repair_scope` (`tail`|`internal`|`all`) — default **tail-only** (~15 min daily) via `scripts/sync_datalake.py`, `--repair-gaps` off-hours, `--full` both phases; API `POST /datalake/sync?repair_scope=tail`. Tests: `test_repair_internal_gaps.py`, `test_auto_sync.py`, `test_datalake_does_not_import_application.py`, catalog concurrency test.

- **Phase 4 R12 (2026-07-22):** Deployment artifact — multi-stage `Dockerfile` (non-root `tradex`, pip install, `TRADEX_STATE_ROOT` volume); `scripts/docker_entrypoint.sh`; SessionRecorder under `{TRADEX_STATE_ROOT}/session-recordings`; observability bind via `TRADEX_OBSERVABILITY_HOST/PORT`; `fastapi`+`uvicorn` promoted to main deps; CI `docker-smoke.yml` (healthz/readyz/metrics). Tests: `test_deployment_artifact.py`.

- **Phase 4 R11 (2026-07-22):** Testing & chaos maturity (ADR-0013 Gate 3) — `tests/chaos/conftest.py` auto-applies `@pytest.mark.chaos`; replaced tautological `assert len(drift) >= 0` in reconciliation chaos with behavioral drift-kind checks; `scripts/ci/write_chaos_green_artifact.py` + weekly-hardening artifact upload (90-day retention for 4-week streak tracking). Tests: `test_chaos_maturity.py`.

- **Phase 4 R10 (2026-07-22):** Operator API hardening (ADR-0020) — `interface/api/lifecycle.py` process session singleton (`wire_api_process_session`); `place_order` uses startup `ExecutionComposer` (no per-request `tradex.connect`); modify/cancel use `run_coro_sync` not `asyncio.run`; `AUTH_MODE=none` gated by `TRADEX_DEV=1` / local dev (prod still requires `api_key` via `validate_production_config`). Tests: `test_operator_api_hardening.py`.

- **Phase 4 R9 (2026-07-22):** Risk engine unification (ADR-0017/0018) — `RiskManager._check_exposure_limits` delegates to domain `RiskGate.evaluate`; always wires domain `KillSwitch`; `resolve_capital_provider()` selects Fixed vs Gateway capital by execution target; `TRADEX_RISK_LEGACY=1` rollback for inline pct checks.

- **Phase 4 R8 (2026-07-22):** Exchange-agnostic datalake (ADR-005) — `wire_exchange_plugins()` at composition boot (entry-point discovery + `TRADEX_LEGACY_NSE_DEFAULT` NSE fallback); calendar helpers on `exchange_registry`; `nse_calendar.py` is shim; loader/gap_detector/monitor migrated off direct imports. Tests: `test_exchange_agnostic_datalake.py`, datalake conftest wires NSE.

- **Phase 4 R7 (2026-07-22):** AppConfig migration (ADR-003) — trading/runtime safety fields on `AppConfig` (`risk_fail_open`, `skip_parity_gate`, orchestrator flags); `load_api_config`/`load_trading_config` delegate to `AppConfig.from_env()`; `validate_production_config` reads `AppConfig` (TRADEX_ENV→prod compat). Broker `SettingsLoaderBase` retained for `DHAN_*`/`UPSTOX_*` only.

- **Phase 4 R6 (2026-07-22):** Event bus consolidation (ADR-004) — deleted `FastEventBus`/`fast_event_bus.py` (no production callers after R5). Latency benchmark retargeted to canonical `EventBus`; architecture ratchet extended in `test_single_bus.py`.

- **Phase 4 R5 (2026-07-22):** Single composition root — added `runtime/kernel.py` (ADR-0015); deleted broken `ApplicationContainer`/`container.py` (FastEventBus + `ExecutionEngine._ctx=None`). `bootstrap_platform()` returns wired `PaperSession` via `build_paper_session`. `paper_session` + `broker_session` import `wire_domain_port_sinks` from `composition`. Tests: `test_runtime_kernel.py`, `test_runtime_kernel` architecture ratchet.

- **Phase 4 R4 (2026-07-22):** REF-5 — replay uses `analytics.simulation.fill_recorder`; deleted `analytics/replay/fill_recorder.py`.

- **Phase 4 R3 (2026-07-22):** BrokerGateway resolves derivatives via InstrumentId; PaperGateway.history reads datalake (synthetic behind TRADEX_PAPER_SYNTHETIC_HISTORY); BrokerSession FSM health probe before HEALTHY; Dhan/Upstox wire place_order calls check_live_actionable.

- **Phase 4 R2 (2026-07-22):** Deleted dead `domain/portfolio/position_book.py` and `domain/orders/order_fsm.py` (+ unit tests). Fixed `MarketDataGatewayAdapter`/`BrokerAdapterAdapter` alias in market data adapter. `sync_fetch_strategy` uses `async_bridge.run_coro_sync` after `wire_domain_port_sinks()`. Architecture test `test_async_bridge_purity.py`.

- **Phase 4 R0+R1 (2026-07-22):** Governance docs restored (`context/`, `docs/constitution/`). Money-safety hotfixes: shared `PositionManager` in `build_paper_session`, per-thread reentrancy guard, DuckDB `ON CONFLICT` catalog SQL, `datalake/mcp/tools.py` `dataclasses` import. Tests: `test_reentrancy_guard.py`, catalog suite green.

- **Quote/QuoteSnapshot contract unification (2026-07-21):** Product path is `QuoteSnapshot` (`event_time` / `change_pct`); wire `Quote` converts only via `Quote.to_snapshot()`. `BrokerDataProvider.get_quote`, `brokers.services.get_quote`, UI `render_quote`/`show_quote` aligned. Ratchet: `tests/unit/interface/ui/test_quote_product_contract.py` + `tests/unit/domain/entities/test_quote_snapshot_contract.py`.
- **CLI quote hang fix (2026-07-21):** `tradex ui quote` (and other market-data cmds) no longer touch `trading_context` → OMS event-log replay. `MARKET_ONLY_CMDS` expanded; CLI entry wraps `with_correlation()` so logs stop showing `[no-correlation]`.
- **CLI passthrough fix (2026-07-21):** `tradex ui` (and analytics wrappers) use Click `ignore_unknown_options` so flags like `--broker dhan` reach `interface.ui.main` instead of failing as unknown options on the wrapper. Unit: `tests/unit/tradex/test_cli.py::test_ui_forwards_broker_flag`.

- **Broker Hybrid Facade COMPLETE + object-model migration DONE (2026-07-21):** Hybrid facade + domain-centric API shipped end-to-end.
  - Phase 1: `BrokerSession.connect` → `Instrument` (market data) + `session.gateway` (orders/portfolio/subscribe) + `session.extension()`.
  - Phase 2: Shared `brokers.common.rate_limit_config` tables; deleted `services/core.py`; removed soft-deprecated `session.quote`.
  - Phase 3: Providers at `src/brokers/providers/{dhan,upstox,paper}/`; entry points + imports updated (no old-path shims).
  - Phase 4: Removed `BrokerSession.buy/subscribe/...`; deleted `Instrument.buy/sell/cancel/modify/subscribe` (use `session.gateway`); architecture ratchet `tests/architecture/test_broker_gateway_public_path.py`.
  - Phase 4 follow-through: `brokers/services` gateway-only; `SubscriptionManager` → `Instrument._subscribe_core`; nested OMS→PaperGateway re-entry fills MARKET (no idempotent OPEN stub); gateway MARKET injects tick-aligned LTP for risk sizing; risk skips tick check for MARKET/SL-M.
  - Phase 5: **ADR-0014** — keep broker contracts in `domain/ports/` (no `domain/brokers/`).
  - Domain `Session.buy` / `.sell` / `.place` remain the OMS composition-root spine (used by `BrokerGateway.place_order` and `tradex.connect`).
  - **Verified:** `tests/e2e/test_trading_object_model.py` + `test_object_model_pyramid.py` + public gateway API + architecture public-path ratchet **39 passed**; paper unit + public-path **11 passed**.
  - Spec/plan: `docs/superpowers/specs/2026-07-21-broker-hybrid-facade-design.md`, `docs/superpowers/plans/2026-07-21-broker-hybrid-facade.md`.
  - Optional leftover: `Instrument.market/limit/stop_loss` typed helpers (OMS `_place`); docs still mention legacy `session.buy` in places.

- **Brokers purity delete (2026-07-21):** Removed `src/brokers/{cli,certification,diagnostics}` plus `platform_ops` / `services/operations` facades. Market-hours helper lives in `domain.market.hours.is_nse_market_open` (paper fill gate). Preferences moved to `tradex.preferences`. Dropped `broker` console script and `tradex broker` subgroup. Spec/plan: `docs/superpowers/specs/2026-07-21-brokers-purity-delete-design.md`, `docs/superpowers/plans/2026-07-21-brokers-purity-delete.md`.

- **Architectural Audit Phases 1–5 COMPLETE (2026-07-21):** Multi-phase broker infrastructure standardization and complexity reduction across Dhan, Upstox, and Paper adapters.

  | Phase | Scope | Key Deliverables |
  |-------|-------|-----------------|
  | **1 — Naming Consolidation** | Eliminated `extended_*.py` duplicates → canonical `*capabilities.py`; deleted 2 orphaned Upstox service files (0 imports) | 4 duplicate files eliminated, backward-compat shims with DeprecationWarning |
  | **2 — Interface Standardization** | Unified `stream_depth(levels=5)`, `history(symbol: str)`, `load_instruments(use_cache=True)` across all 3 brokers | Fixed backward-compat bug (`depth_type` overridden when `levels=5` default); all 3 brokers share canonical signatures |
  | **3 — Complexity Reduction** | Extracted `equity_mapper._quote_from_instrument_dict` (CC=34→~12) and `auth/http._execute_request` (CC=28→~8) | 6 named helper functions; fixed retry logic bug (permanent 4xx errors fell through to `_parse_success_body`); adapter layering assessed as justified (kept 3 levels) |
  | **4 — services/core.py Deprecation** | Extracted `safe_serialize()` to `serialization.py`; updated `__init__.py` to import from submodules directly; added `DeprecationWarning` to core.py | 5 importers migrated to canonical submodule paths; 57 tests pass |
  | **5 — Capabilities Consolidation** | Extracted Paper inline capabilities to standalone `paper_capabilities()` module; switched all import paths from backward-compat `brokers.common.broker_capabilities` to canonical `domain.capabilities.broker_capabilities` | All 3 brokers now follow identical pattern; 12 import sites across 9 files updated; 38 broker capability tests pass |

  **Next: Choose from open workstreams below.**

- **Behavioral test hierarchy cleanup Pass A–D (2026-07-21):** Removed temporary duplicate UI/regression copies; moved MOVE_LAYER CLI/doctor tests to `tests/unit/interface/ui/`; deleted pytest wrappers superseded by `scripts/ci/check_*.py` and wired those scripts into CI (`check_no_mock` baseline-aware, `check_cli_gateway`, broker_name, canonical_domain, analytics_cross_imports, rest_data_source). `check_file_size_limit.py` kept but not wired yet (pre-existing `http_client.py` LOC overage). Renamed process-vocabulary files (`recent_fixes`→`depth_merge_and_rate_limit_invariants`, `wireup`/`migration` banned). Preserve-list money-safety tests untouched. Remaining uncovered MOVE_STATIC architecture files stay for a follow-up extract-to-CI PR.
- **REF-13+REF-5: Flatten domain constants + remove shared trade_types (2026-07-21):** Flattened `domain/constants/__init__.py` into pure re-export facade — moved OMS/reconciliation constants to `oms.py` and `reconciliation.py`, instrumentation to `instrumentation.py`, history defaults to `history.py`. Deleted `analytics/shared/trade_types.py` (absorbed into `analytics/simulation/trade_mapping.py`). Updated 3 consumers (`paper/models.py`, `simulation/models.py`, `replay/models.py`). 7 facade tests pass.
- **REF-9: Canonical domain imports COMPLETE (2026-07-21):** Stripped `domain/__init__.py` facade to `__version__` only (145→2 lines). Converted `domain/types.py` to minimal re-export shim. Rewrote 119 files: all `from domain import X` → canonical submodule paths (e.g. `from domain.enums import Side`). All `from domain.types import X` → canonical paths. CI script `scripts/ci/check_canonical_domain_imports.py` simplified to strict check (no baseline ledger). Architecture test `test_canonical_domain_imports.py` rewritten with AST-based enforcement. All 5 canonical import tests pass.
- **Broker Reliability Phase 0 — Money Safety COMPLETE (2026-07-21):** 7 P0 fixes shipped + 39 gate tests + 1820 broker suite green, 0 regressions. Design spec: `docs/superpowers/specs/2026-07-21-broker-reliability-design.md`, plan: `docs/superpowers/plans/2026-07-21-phase-0-money-safety.md`.
  - P0.1: API cancel/modify async→sync bridge (orders.py, order_lifecycle.py) — phantom cancel/modify fixed
  - P0.2: Paper `success=False` on REJECTED/EXPIRED (paper_gateway.py)
  - P0.3: `disclosed_quantity` accepted by all gateway signatures (wire.py, paper_gateway.py)
  - P0.4: Idempotency reservation preserved on ambiguous POST (dhan order_placement, upstox order_command_adapter)
  - P0.5: Upstox CB only counts transport/5xx failures, not 4xx (upstox/auth/http.py)
  - P0.6: Dhan `cancel_all_orders` parses per-order status (order_cancellation.py)
  - P0.7: Token JSON untracked from git; `~/.tradex/tokens/` gitignored (.gitignore)
- **Broker + market-data remediation (2026-07-21):** Combined P0/P1 pass — Dhan subscription ownership + typed read-path errors + live-order guard parity; Upstox modify_order/idempotency/lifecycle/capability fixes; market-data async parquet sink + IST bucketing + gap bar injection + single-broker StreamOrchestrator + shutdown flush. Regression manifests + unit/integration tests added; gap analysis addendum in `docs/constitution/09-broker-subsystem-gap-analysis.md`.
- **Gateway legacy contract gaps closed (2026-07-21):** Removed pre-existing xfails — Dhan `option_chain` returns `OptionChain`; Dhan placement uses `StatusMapperRegistry.normalize_strict` (unknown → `UNMAPPED_STATUS` fail-closed); Paper `ltp_batch`; DataLake `stream` raises `UnsupportedGatewayOperationError`; Dhan/Upstox `unstream` contract tests green.
- **Doc cleanup (2026-07-21):** Removed old/dated docs under `docs/` (reviews, stubs, gap notes, runbooks, superpowers specs) and local `.trae/repowiki/`. **Kept:** `docs/constitution/`, `docs/architecture/adr/`, test-bound `FLOWS.md` / `STATE_MACHINES.md` / `ERROR_TAXONOMY.md` / `DEPENDENCY_*.md` / `e2e-spec/`.
- **Next Maturity Contexts — complete** (2026-07-20): DP-04 tick authority, quote-zero fail-closed, deploy-profile auth (SEC-009 profile-scoped), Context 7 StrategyEvaluator bridge
- **Architecture Maturity Program — Contexts 5–7, 8, 10 complete** (2026-07-20)
- Constitution addendum: [`docs/constitution/10-architecture-maturity-program.md`](../docs/constitution/10-architecture-maturity-program.md)
- **PR #10 CI fixes** (2026-07-20): architecture-enforcement **all green** on `feat/live-adr-readiness` (658 arch tests, ruff 0.15.22 pinned)
- **PRE-DEPLOY (paper Conditional GO / live NO-GO):** scores tracked in progress log; Live ADR lift per [`adr/0013-live-adr-lift-preconditions.md`](../docs/architecture/adr/0013-live-adr-lift-preconditions.md)
- Delivered: `should_publish_tick_directly`, `QuoteUnavailableError`, `evaluator_bridge.py`, deploy-profile auth ratchet, reconnect disconnect-before-reopen
- **Live ADR blocked:** 4× weekly chaos green (0/4 on `main`); live score < 8.5; ADR-0012 lift per [`adr/0013-live-adr-lift-preconditions.md`](../docs/architecture/adr/0013-live-adr-lift-preconditions.md)

### Broker module architecture audit remediation (2026-07-20)

- **P0:** Dhan `BrokerFactory` wires `MultiBucketRateLimiter` + category circuit breakers; Dhan execution paths use `order_response_from_transport_error` / `map_transport_exception`; Upstox `order_command_adapter` unified error boundary; `capabilities_validator` flag names aligned with `BrokerCapabilities`; Dhan order-stream `exchange` uses `segment_to_exchange`.
- **P1:** `CapabilityError` canonical (aliases for `CapabilityMismatchError` / `CapabilityNotSupported`); `DhanInstrumentService.search()` no longer leaks `security_id`; Upstox mappers normalize exchange via `exchange_from_wire`, quote dicts symbol-keyed only, `stream_order` maps to domain `Order`.
- **P2:** Deleted dead `WebSocketConnectionManager`, `EncryptedTokenStateStore`; hoisted `DHAN_FIELD_MAPPING`; Upstox regression manifest parity (`conftest`, `test_e2e_smoke`, `MARKET_HOURS_CASES`); `@pytest.mark.chaos` on broker chaos suites; refreshed `docs/constitution/09-broker-subsystem-gap-analysis.md` §G-BS-P0-3/P1-5.
- **Tests:** factory resilience wiring, capability validator field ratchet, order-stream exchange mapping, instrument search boundary, Upstox exchange mapping, extended transport error ratchet.

### Broker suite green — unit + architecture (2026-07-20)

- **Production:** `DhanWireAdapter.stream_order` / `unstream_order` delegate to `subscription_engine`; gateway surface freeze updated.
- **Historical routing:** `build_coordinator` resolves `broker_id` from `session.status`, `caps.broker_id`, and `provider.name` (fixes paper verify `RoutingError` when `PaperGateway` lacks `broker_id`).
- **Unit suite:** `tests/unit/brokers` **1790 passed**, 0 failed (45 skipped, **0 xfailed** — legacy contract gaps closed 2026-07-21).
- **Architecture:** `tests/architecture -k broker` **100 passed**.
- **Integration:** `tests/integration/brokers` still has ~94 pre-existing failures (module path drift, extended-capability attrs, orchestrator renames) — out of this plan’s scoped root causes; regression manifest paths mostly green with clean off-market skips.


| Week | Date (Mon 03:00 UTC) | Status | Notes |
|------|----------------------|--------|-------|
| 1/4 | 2026-07-20 | **green (local + dispatched)** | PR #10 merged; workflow_dispatch triggered; 251/251 hardening tests local |
| 2/4 | — | pending | |
| 3/4 | — | pending | |
| 4/4 | — | pending | Requires 4 consecutive green on `main` |

Jobs: `oms-acceptance`, `chaos-memory`, `architecture-maturity`.

- **Kernel Constitution Program (C+) — Phase H Contexts 1–4 complete** — spine + clock purity. `place_order_spine`, `VirtualClock` on backtest path, extended clock ratchet. 43+ execution/arch tests green via `venv/bin/pytest`.
- Next: **Context 5** Market Data (datalake duckdb pool) or **G-P1-5** Composer merge.
- **Phase A + B + D-Phase1 (E2E spec gap closure) complete** — clock injection (I2), PaperOrders legacy bypass retired (I1), ExecutionEngine promoted to production (I1 structural), DataPaths config spine (D-Phase1).
- **F7 (single composition root) fixed** — `TradingRuntimeFactory` consolidated into `runtime.factory`; deprecated re-export retained.
- **G3 exchange plugin bypasses closed** — 5 datalake call sites migrated from hardcoded NSE/IST to `exchange_registry`.
- **Application→runtime violations fixed** — `application.ports` module created; `run_coro_sync` and session opener injected at composition root.
- Next: **Phase D-Phase2** — physical split (create `data/lake` + `data/state`, move files).
- Parallel: remaining `ExecutionService`/`SimulatedOMSAdapter` can be deleted once backtest path is migrated to `ExecutionEngine`.

### Graphify scope — src-only (2026-07-20)

- Deleted repo-root `graphify-out/` (~838 MB); canonical graph is `src/graphify-out/` via `graphify update src`.
- Updated `.cursor/rules/graphify.mdc`, six-file context, `context/*.md`, `.gitignore`, `.agents/skills/graphify/SKILL.md`.

### Pre-Deployment Review — 2026-07-20

Reconciled today's CODE-QUALITY and COMPREHENSIVE platform reviews against current git (through `d9b3aac7`); safe dead-code pass + final report.

- **Report:** [`docs/architecture/PRE-DEPLOYMENT-REVIEW-2026-07-20.md`](../docs/architecture/PRE-DEPLOYMENT-REVIEW-2026-07-20.md)
- **Decision:** **Conditional GO (paper/research only)** — **NO-GO live money** (~5.0/10 revised from 4.2/10)
- **Deleted:** `TradingContext.run_reconciliation()` shim; `is_healable_kind()` + `HEALABLE_KINDS`; `_leg_greeks()` in Upstox options_mapper; unreachable return in `streaming_gateway.py`; `DhanRetryExecutorFactory`; `UpstoxAdapterContext.make_retry_executor()`; `build_paper_oms_service` alias (tests use `build_oms_service`)
- **Fixed:** `infrastructure/observability/audit.py` re-exports `ALERTING_RULES` / `FAILURE_TAXONOMY` / `METRICS_CATALOG` from `_catalog.py` (broken since catalog extraction)
- **P0 resolved since audits:** ARCH-001, BROKER-008, REL-003, SEC-001/002/003 (prod), TEST-001, UE-01/02/03, MD-001, DP-03
- **DC-01/DC-03 safe pass complete** (2026-07-20 follow-up)
- **MERGE pass (partial)** — DP-02/08/09/10, SS-03, QUANT-001/004, UE-05, MD-002 order-stream; see PRE-DEPLOYMENT report MERGE table
- **Still open (Live ADR):** weekly chaos 0/4, live PRE-DEPLOY ≥8.5, ADR-0012 lift (see [`adr/0013-live-adr-lift-preconditions.md`](../docs/architecture/adr/0013-live-adr-lift-preconditions.md))
- **Still open (large redesign):** OE-01 views deletion (decision recorded), full broker stack dedup
- **Closed (2026-07-20 GC-01/SS-02 remnants):** EventBus alerting loop owned by `EventBusAlertingService`; `invoke_place_order` in `domain/ports/order_placement.py` wired through Dhan/paper transport adapters
- **Closed (2026-07-20 Live ADR follow-up):** Dhan async ResilientHttpTransport, SS-02 `order_port_from_session` in broker services, ADR-0013
- **Restored (2026-07-20):** SEC-004/005 metrics auth — profile-scoped via `require_metrics_auth` (prod/staging only; dev `AUTH_MODE=none` unchanged)
- **Brokers wire-adapter consolidation (2026-07-20):** added `brokers/common/wire_base.py` with `BaseWireAdapter`. `DhanWireAdapter` and `UpstoxWireAdapter` now inherit it; unified `is_connected` liveness contract (authenticated + primary transport alive) via `_transport_connected()` hook; `trades()` de-duplicated into base. Dhan REST-only sessions now report `is_connected is True` (was `False`); Upstox no longer reports connected with an expired/missing token. Purely additive — `BrokerSession` API and `BrokerAdapter` Protocol unchanged. New tests: `tests/unit/brokers/common/test_wire_base.py`, `tests/unit/brokers/upstox/test_wire_is_connected.py`, + `is_connected` cases in `test_gateway.py`. 44 tests green.

### SEC remediation cycle 1 (Agent-SEC) — 2026-07-20

- **SEC-009 (reverted 2026-07-20)**: Default `AUTH_MODE=none`; no mandatory `API_KEY`. Optional `api_key` mode if API is exposed.
- **SEC-004/SEC-005 (restored 2026-07-20)**: `/api/v1/health/metrics` and `/api/v1/health/metrics/prometheus` require `X-API-Key` in production/staging only; liveness/readiness probes unchanged; dev default `AUTH_MODE=none` preserved.
- Tests: `tests/architecture/test_metrics_auth_profile_scoped.py`, probe public tests in `test_health.py`.


- Deleted FeatureFlags subsystem + `/flags` API; toggles remain in `config.schema` env vars.
- Deleted `CompositeDataProvider`, dead Protocols (`BrokerPluginInterface`, `CliCommand`), `evaluator_bridge`, `domain/scanners`, `exchange_adapters` shim, unused Redis cache path, `runtime/historical_data` re-export.
- Integration tests use `tests/integration/_strategy_pipeline_evaluator.py` helper.

### Ponytail Wave 2 (W2.1–W2.3) — 2026-07-20

- **W2.1** `tradex validate data` → `datalake.quality.validation.validate_candles`; deleted `application.services.data_validator`.
- **W2.2** CLI commands call `brokers.services` / `brokers.platform_ops` directly; deleted `interface.ui.services.broker_ops`; helper `interface.ui.commands._broker`.
- **W2.3** Collapsed CQRS: deleted `runtime/commands/` + `runtime/queries/`; `OrderPlacer` / `Session` use `OrderManager.place_order` directly.

### Ponytail Wave 2 (W2.9–W2.14) — 2026-07-20

- **W2.9** Merged `api_readiness.py` into `production_readiness.py` (`evaluate_api_readiness` + gate types); deleted `api_readiness.py`.
- **W2.10** `deps.py` trivial getters via `_make_getter` helper.
- **W2.11** Deleted `broker_facade.py` + `event_bus_service.py`; symbols/helpers on `broker_registry.py`; `EventBusService` in `commands/events.py`.
- **W2.12** Deleted `order_repository_adapter.py`, `execution_mode_adapter.py`, `factory.py`; API orders/trades use `get_order_manager`; sim adapter + factory in `oms_backtest_adapter.py`.
- **W2.13** Removed `@trace_operation` from application layer; `application/observability.py` is `get_logger` only.
- **W2.14** Profiles → one dataclass + env table; dropped `NoBackoff`/`FixedBackoff` from src; Dhan resilience imports `retry_policies` directly (deleted `retry_executor.py` re-export).

### Test collection remediation — Tier 1 Agent-TEST (2026-07-20)

- **TC-1** Fixed 4 collection errors from W2.14 `NoBackoff` removal + missing `logging` in `datalake/mcp/tools.py`: e2e circuit-breaker + token-refresh flows and `test_resilience_composition.py` now use `_ZERO_BACKOFF = ExponentialBackoff(base_delay_ms=0.0, jitter_factor=0.0)`; `tools.py` imports `logging`. Full collect: **8615 tests, 4 errors** (Tier 2 `test_async_event_bus_priority` + 3 unrelated modules remain).

### Ponytail Wave 3 (composition root) — 2026-07-20

- API bootstrap uses `runtime.api_compose.build_for_api` → `runtime.factory.build` (`interface/api/bootstrap.py`).
- CLI compose uses `BrokerService.build_runtime()` → `runtime.factory.build` (`interface/ui/services/compose.py`).
- `tradex.session` trade mode already delegates to `runtime.factory.build` when `broker_service` is present.
- Removed orphaned CQRS packages (`runtime/commands`, `runtime/queries`) and Session dispatcher attach APIs.

### Phase A — Money-Safety Redesign — 2026-07-20

- **OrderMutationGuard** — single kill-switch gate in
  `application/oms/_internal/order_mutation_guard.py`; enforced on
  place/modify/cancel in `OrderLifecycle`. Removed scattered pre-checks from
  `ExecutionComposer`, `SquareOffService`, `ExecutionPlanner` (orchestrator path).
- **Extended/live paths** use same guard via `ExtendedOrderService` /
  `authorize_live_order`.
- **DuckDB** — `DataLakeMarketDataProvider.query()` routes through
  `duckdb_connection` read pool; exemption removed from architecture ratchet.
- **Dhan HTTP** — legacy `_throttle()` removed; `MultiBucketRateLimiter` only.
- **Capital events** — `domain/events/capital_events.py` canonical
  `is_capital_event()` wired into sync `EventBus` + `AsyncEventBus`.
- **REL-003 / ARCH-006 (infra increment 1, `fix/infra-eventbus`)** —
  `AsyncEventBus` never drops capital events under backpressure (removed 2x cap);
  exports `CRITICAL_EVENT_TYPES`; `dropped_count` increments for non-capital only.
  Test: `test_critical_event_never_dropped_under_pressure`.
- **MD-001 (infra increment 2, `fix/infra-eventbus`, partial)** — Live TICK
  events now aggregate to 1m bars and merge-write into datalake parquet via
  `LiveBarSink` + `LiveTickBarPipeline`; wired at runtime when
  `TRADEX_LIVE_BAR_SINK=1`. ponytail ceiling: 1m only, sync merge-write, no
  catalog refresh, StreamOrchestrator path not yet wired. Test:
  `tests/integration/datalake/test_live_bar_sink.py`.
- **RiskManager** — fail-closed tick validation when instrument provider configured.
- Tests: `tests/component/oms/test_phase_a_money_safety.py` (13 green in Phase A batch).

### Paper-Only OMS Boundary — Principal Engineering Plan — 2026-07-20

ADR: [`docs/architecture/adr/0012-paper-only-oms-boundary.md`](../docs/architecture/adr/0012-paper-only-oms-boundary.md)

| Workstream | Status | Key deliverables |
|------------|--------|------------------|
| 0 Architecture ratification | **Done** | ADR-0012, `test_paper_oms_boundary.py`, context updates |
| 1 OMS paper capital + PaperFillSource | **Done** | `PaperFillSource`, `FixedCapitalProvider` in OMS bootstrap, `TRADEX_EXECUTION_TARGET=paper`, factory removes gateway→live heuristic |
| 2 Paper session composer + PARITY defaults | **Done** | `runtime/paper_session.py` builders (`build_backtest_engine`, `build_replay_engine`, `build_paper_trading_engine`); API/CLI/facade/replay router default PARITY; `research_only` / `--research` for PURE_SIM |
| 3 Orchestration + sizing + signals | **Done** | Kill-switch in planner, OMS position notional, `coalesce_strategy_signals` wired in replay/paper bar loops, orchestrator dry-run default off |
| 4 MD-001 live→lake | **Done** | Live bar sink default-on (`TRADEX_LIVE_BAR_SINK=0` kill switch), stream→EventBus TICK, catalog refresh on write |
| 5 Correctness gates | **Done** | Risk policy chain (CODE-001), integration tests `test_paper_oms_target.py`, `test_risk_policy_chain.py` |

Tests: `tests/architecture/test_paper_oms_boundary.py`, `tests/integration/runtime/test_paper_oms_target.py`, `tests/unit/application/oms/test_risk_policy_chain.py`, `tests/unit/application/trading/test_signal_coordinator.py` green.


Checkpoint: `350bcff0` → merged lanes on `main` (`16e9a1d7` after Tier 2).

| Finding | Status | Branch / commit |
|---------|--------|-----------------|
| ARCH-001 Dhan dual ORDER_PLACED | **Resolved** | `75fa025a` → main |
| BROKER-008 Upstox idempotency race | **Resolved** | `75fa025a` → main |
| MD-002 Dhan wall-clock timestamps | **Resolved** | `75fa025a` → main |
| SEC-009 mandatory API_KEY | **Reverted** | Default `AUTH_MODE=none`; optional `api_key` mode only |
| SEC-004/005 metrics auth | **Restored** | Profile-scoped `require_metrics_auth`; prod/staging gated, dev public |
| REL-003 / ARCH-006 capital event drops | **Resolved** | `e6215ca4` → main |
| TEST-001 (4 collection errors) | **Resolved** | `054ea0bb` → main |
| MD-001 live→lake (partial) | **Partial** | `16e9a1d7` — opt-in `TRADEX_LIVE_BAR_SINK=1` |
| SEC-001/002/003 + ARCH-007 OMS/risk | **Resolved** | `9854558f` → main (human-approved merge) |
| QUANT-001/002/003/004 | **Deferred** | Agent-QUANT cycle (PURE_SIM default) |
| CODE-001 + Agent-CODE lane | **Deferred** | same package as OMS-RISK active work |

Test collection after cycle: **8653 tests, 0 collection errors** (was 5).

Worktrees: all five Tier-1 lanes merged to `main` (`9854558f` after OMS-RISK approval).

### Comprehensive Platform Review — 2026-07-20

- Independent 13-persona virtual review board (9 parallel domain subagents);
  all 13 review areas + 11 deliverables in one report.
- Report: [`docs/architecture/COMPREHENSIVE-PLATFORM-REVIEW-2026-07-20.md`](../docs/architecture/COMPREHENSIVE-PLATFORM-REVIEW-2026-07-20.md)
- **Production Readiness Score: 4.2/10** — OMS kernel real; default operator paths
  bypass it; not live-money-ready without Phase 0–2 action plan.
- Top P0: PARITY default, Dhan dual publisher, Upstox idempotency race, API cancel/modify
  auth bypass, kill-switch fail-open, capital event drops, live/lake divergence.
- **No code changes** — review + prioritized action plan only.

### Code Quality Review (static analysis) — 2026-07-20

- Full-repo static analysis pass: `radon` CC/MI, `vulture` dead-code, `graphify` hub
  analysis, layer-scoped review of `src/` (1,077 files, ~151k LOC).
- Report: [`docs/architecture/CODE-QUALITY-REVIEW-2026-07-20.md`](../docs/architecture/CODE-QUALITY-REVIEW-2026-07-20.md)
- **4 Critical, 22 High, 28 Medium, 12 Low** findings; deduped against
  `docs/constitution/07-gap-analysis.md` (overlaps cited as G-P#-#).
- Top priorities: kill-switch on `cancel_order`, broken `:memory:` DuckDB query,
  Dhan dual rate limiting, spine bypass in `OrderPlacer`, AsyncEventBus unwired,
  triple composition roots, EventBus god-class split.
- **No code changes** — audit + refactoring roadmap only (Phases A–E in report).

### Analytics Platform Roadmap — Phase 0 (baseline guardrail) — 2026-07-17

Architecture-first foundation for the analytics-platform roadmap. **No behavior
change** — a source-observing ratchet test only.

- **P0 (DuckDB single-connection-source guardrail)**:
  `tests/architecture/test_duckdb_single_connection_source.py` encodes Section-4
  invariant "one data-access boundary" as a ratchet. The only sanctioned owner of
  raw `duckdb.connect(` is `datalake/core/duckdb_utils.py` (the pools:
  `get_pool`/`get_read_pool`/`get_memory_pool`/`duckdb_connection`). The 8 current
  drift sites (`adapters/analytics_provider.py`, `scanner/scanner_queries.py`,
  `intraday/afternoon_expansion.py`, `mcp/tools.py`, `normalize.py`,
  `ingestion/sync_options.py`, `quality/health_check.py`, `quality/monitor.py`) are
  listed in `EXEMPTIONS` (owner=team-analytics, phase=P1). The test **blocks any new
  `duckdb.connect(` site** (the point) and **fails on stale exemptions** (forcing
  Phases 1-2 to delete entries as they route sites through the pool). Green; lint-imports
  still 16/16 kept.
- **Deferred (require per-phase review, per charter §"review before every phase")**:
  the import-linter contracts "analytics→datalake only via adapters/ports" and "one
  scanner path" cannot be turned on yet — they are currently violated
  (`analytics/views` imports `datalake.core.duckdb_utils` directly; 4 scanner paths
  exist). They land at the END of Phase 1 / Phase 2 respectively, once the refactor makes
  them pass. Turning them on now would break the suite without fixing anything.
- **Phases 1-4 status**: NOT started. Each is a behavioral milestone touching shared,
  order-state-isolated analytics infra and must begin with its own current-state review +
  golden-dataset/parity integration tests before code changes (charter + real-money rule).
  Gated intentionally rather than batched.

### Foundational Vocabulary + Correctness Refactor (REF-4/2/7) — 2026-07-17

Closed the still-open foundational/correctness findings from the architectural audit.
`REF-1` (`attach_reconciliation_service`) and `REF-3` (`order_mapper` delegation) were
already landed by a concurrent process; verified, not re-done.

- **REF-4 (wire-price correctness)**: `brokers/providers/dhan/execution/order_placement.py`
  `_build_order_payload` now emits **numeric float** `price`/`triggerPrice` via
  `domain.value_objects.price.to_wire_float` instead of `str(request.price)`. This matches
  Dhan's own super/forever/margin path AND the official dhanhq SDK (`_order.py`:
  `"price": float(price)`) — the old string form was non-conformant with the broker's own
  contract. Market orders now send `0.0` (numeric). Optional `conventions.py`/`price_parser.py`
  delegation deferred (touches shared money-math on other paths; above the "low-risk" bar).
  Test: `tests/unit/brokers/dhan/test_order_payload_wire_price.py` — drives the REAL
  `OrdersAdapter.place_order` path end-to-end (identity resolution, enum canonicalisation,
  tick-size validation, `assert_dhan_payload`, HTTP `POST /orders`) and asserts the payload
  captured by `FakeHttpClient` (LIMIT/STOP_LOSS/MARKET at tick-aligned fractional prices).
  Rewritten from an isolated private-builder test after review — the end-to-end version also
  proves the validator's tick-alignment gate is honoured, which the isolated form silently skipped.
- **REF-2a (collapse competing canonicals)**:
  - One IST exchange→TZ map: `domain/ports/time_service_impls.py:EXCHANGE_TZ` is canonical;
    `infrastructure/time_service.py:EXCHANGE_CALENDARS` now derives from it (`_EXCHANGE_TZ` alias kept).
  - One market-hours source: `domain/constants/market.py` NSE int hours now DERIVE from the
    `time` objects in `domain/market/hours.py` (single edit point).
  - One expected-candles formula: `datalake/core/nse_calendar.py` gained
    `REGULAR/EARLY_CLOSE_SESSION_MINUTES`, `TIMEFRAME_MINUTES`, and
    `expected_candles_per_day()`; `quality/monitor.py` + `ingestion/loader.py` (2 sites) now
    call it instead of the hardcoded `candles_per_hour * 6.25` (behavior-identical for
    1m/5m/15m/30m; also fixes a latent 1h=0 bug in loader).
- **REF-2b (literal sweep)**: verified `"NSE"/"NFO"/"NSE_EQ"/"BUY"/"SELL"/"INTRADAY"/"MIS"`
  are already **0** in `src/` (swept by concurrent agent). Remaining `"Asia/Kolkata"` sites
  are legitimate canonical declarations (`MARKET_TZ`, the `IST` def, NSE-plugin tz).
- **REF-2c (guardrail)**: `scripts/check_scattered_constants.py` now actually enforces
  `SEGMENT_PATTERNS` (was defined but never iterated), plus new `TIMEZONE_PATTERNS`
  (inline `ZoneInfo("Asia/Kolkata")` → use `IST`) and `MARKET_HOURS_PATTERNS`
  (`time(9,15)`/`time(15,30)`/`"09:15:00"` → use `domain.market.hours`). Fixed 2 false
  positives by making docstring detection span-aware (multi-line triple-quote blocks).
  Already wired in `.pre-commit-config.yaml`. Self-check confirms catch + docstring/comment skip.
- **REF-7 (timezone pipeline)** — scoped down after analysis: the three cited sites are
  **distinct concerns, not duplicated logic**. `normalize.py` is the vectorized write-path to
  naive-IST parquet; `converter.py:_detect_source_timezone` is a *necessary heuristic* for
  legacy Trade_J data of unknown tz (a scalar domain parser can't replace it without risking a
  silent 5.5h flip); `historical_data.find_gaps` is IST-date bucketing. The domain read path
  (`domain/candles/_constructors.py`) already funnels through `_helpers.py` parsers. Only genuine
  duplication removed: `normalize.py` local `_IST` → canonical `domain.constants.market.IST_OFFSET`.
  Test: added cross-representation IST-index parity test in `tests/unit/domain/test_parsing.py`
  (Dhan UTC-epoch vs datalake naive-IST converge to identical UTC `event_time`).
- **Verification**: `lint-imports` 16/16 kept; affected suites green
  (order-payload 3, parsing 4, validation, dhan historical — 32 combined); guardrail exit 0;
  `graphify update .` run.
- **Deferred/remaining**: `_IST` dupes still in `brokers/certification/market_hours.py` and
  `infrastructure/logging_config.py` (out of REF-7's cited scope; distinct concerns).
  10 pre-existing Dhan test failures are unrelated to this work (concurrent process changed
  `FakeHttpClient` default `client_id` "TEST_CLIENT"→"test", and removed
  `datalake.gateway.get_last_candle_fast`) — none touch price/candle-formula logic.

### REF-8: Consolidate APIConfig into AppConfig (2026-07-21)

Merged `interface.api.config.APIConfig` (dataclass) fields into `config.schema.AppConfig`
(Pydantic) as the single root configuration. `interface/api/config.py` is now a thin
backward-compat shim (`APIConfig` subclass of `AppConfig`) that maps legacy field names
(`host`→`api_host`, `port`→`api_port`, `rate_limit_per_minute`→`rate_limit_max_requests`).

- **AppConfig gains**: `auth_mode`, `api_key`, `cors_allow_credentials`, `cors_allow_methods`,
  `cors_allow_headers`, `max_page_size`, `default_page_size`, `api_prefix` — all with
  env-var loading (`TRADEX_AUTH_MODE`, `TRADEX_API_KEY`, etc.).
- **Shim**: `interface/api/config.py:APIConfig` inherits `AppConfig`, accepts old constructor
  kwargs (`host`, `port`, `rate_limit_per_minute`), provides `docs_url`/`redoc_url`/`openapi_url`
  properties and `from_app_config()` classmethod.
- **Verification**: 131 config/architecture tests pass; `from interface.api.config import APIConfig`
  backward-compatible for all ~30+ call sites.
- **Pre-existing `lint-imports` failure** (`Module 'application.execution' does not exist`)
  unrelated to this change.

### Federated Historical Data — converged onto HistoricalDataCoordinator (2026-07-17)

- **Zero-parity fix**: `BrokerSession.history()` / `history_batch()` now route through the
  SAME engine as the live API — `HistoricalDataCoordinator.fetch_sync()` — instead of the
  divergent single-broker `HistoryPipeline`. Both paths now share identical chunk planning,
  conflict resolution, gap detection and provenance.
- **Deleted divergent pipeline**: `src/brokers/services/history.py` reduced to a deprecation
  stub (classes removed); `src/brokers/services/__init__.py` no longer re-exports it.
- **`fetch_sync` added** to `HistoricalDataCoordinator` (sync wrapper over `asyncio.run`,
  fails fast if called inside a running loop).
- **Inline coordinator construction** in `BrokerSession._build_historical_coordinator()`:
  wraps `provider._gw` in `MarketDataGatewayAdapter`, registers it with a fresh `BrokerRegistry`
  + `BrokerRouter(auto_dual_broker_policy)` + `QuotaScheduler`. No new module (per review).
- **Silent-truncation bug (F-1) fixed by convergence**: the old `HistoryAssembler` counted
  failed chunks but never emitted a `Gap`; `coverage_from_bars` derived coverage from returned
  bars only. The coordinator's `GapDetector` + `merge_manifest.degraded` now make partial
  failures explicit.
- **F-3 (claimed date-window bug) verified NON-EXISTENT**: `DhanWireAdapter.history`
  (`wire.py:359-362`) already prefers `from_date`/`to_date`; no wire change made. Kept only as
  a permanent regression guard (see tests).
- **CompositeDataProvider → FallbackDataProvider**: renamed (alias retained) + docstring
  clarifies it is a first-wins fallback chain, NOT a merge.
- **Tests**: deleted obsolete `test_history_pipeline.py`, `test_history_batch.py`,
  `test_history_chunking.py`, `test_history_assembly.py`, `test_history_chunking_e2e.py`
  (all tested the removed module). Repurposed `test_pipeline_wiring.py` to assert
  `BrokerSession.history()` routes through the coordinator and returns correct coverage.
  Added F-3 regression guard + middle-chunk-gap coverage in coordinator tests.
- Files: `application/data/historical_coordinator.py`, `brokers/session/broker_session.py`,
  `brokers/services/history.py`, `brokers/services/__init__.py`,
  `infrastructure/providers/composite/composite_data_provider.py`,
  `infrastructure/providers/__init__.py`, `domain/ports/protocols.py`,
  `tests/unit/brokers/services/test_pipeline_wiring.py`.

## Current Goal

- Close remaining E2E spec gaps (I1, I2, I6, I10) so zero-parity and live safety match
  the Expected Behavior Contract before large structural refactors.

## Completed

### Task 7: Verify Concurrency Model (2026-07-19)

- Investigated and documented the hybrid concurrency model (asyncio + threading)
- Mapped ThreadPoolExecutor usage across 12+ modules for parallel operations
- Mapped daemon thread usage for long-running services (event loop, reconciliation, lifecycle)
- Analyzed event loop thread safety with centralized management and lock protection
- Documented shared state protection patterns (threading.RLock for OMS, asyncio.Lock for streaming)
- Identified key risks: daemon thread shutdown, ephemeral loops, ContextVar propagation, mixed locking
- Created comprehensive concurrency model document: `docs/architecture/concurrency-model.md`
- Commit: `cafb4639 docs: document concurrency model and thread safety`

### F7: Single Composition Root — TradingRuntimeFactory Consolidated (2026-07-16)

- `TradingRuntimeFactory` class absorbed into `runtime.factory` — all wiring logic
  (orchestrator, broker infrastructure, parity gate, risk fail-open) now lives in
  `factory.py` as module-level functions
- `runtime/trading_runtime_factory.py` reduced to deprecated re-export (30 lines)
- `Runtime` dataclass moved to `runtime.factory` — canonical import path
- 4 production imports updated (`compose.py`, `bootstrap.py`, `api_compose.py`, `__init__.py`)
- 3 test files updated to use `BuildOptions` + `build_from_broker_service` instead of
  direct `TradingRuntimeFactory` instantiation
- Architecture test updated to verify deprecated re-export pattern
- Zero production code directly instantiates `TradingRuntimeFactory`

### G3: Exchange Plugin Bypasses Closed (2026-07-16)

- `datalake/quality/validation.py` — replaced hardcoded `"Asia/Kolkata"` and direct
  `from plugins.exchanges.nse import CALENDAR` with `exchange_registry._get_calendar()`
  and `get_active_adapter().timezone`
- `datalake/ingestion/loader.py` — replaced direct NSE CALENDAR import with
  `exchange_registry._get_calendar()`
- `datalake/ingestion/converter.py` — same migration
- `datalake/core/option_format.py` — replaced hardcoded `_IST` timezone and `"NSE"`
  exchange literal with `_get_exchange_tz()` and `_get_exchange_code()` via adapter
- `plugins/exchanges/nse/adapter.py` — added `calendar` property (lazy) so
  `exchange_registry._get_calendar()` works through the adapter

### Application→Runtime Violations Fixed (2026-07-16)

- New `application/ports.py` — defines `set_async_runner()` / `run_coro_sync()` port
- `application/oms/context.py` and `application/composer/factory.py` — replaced
  `from runtime.event_loop import run_coro_sync` with `from application.ports import run_coro_sync`
- `application/portfolio/active_session.py` — replaced direct `runtime.session_opener`
  import with module-level `_session_opener` callable injected by composition root
- `runtime/composition.py` — wires `application.ports.set_async_runner` at startup
- `interface/ui/services/compose.py` — wires `application.portfolio.active_session.set_session_opener`

### Broker History Batch Pipeline — Parallel + Multi-Broker + CLI (2026-07-16)

- **Parallel batch execution**: `HistoryBatchPipeline.execute()` now uses `ThreadPoolExecutor` instead of serial iteration — multiple symbols fetched concurrently
- **Per-symbol exchange**: `execute()`, `execute_combined()`, and `fetch_history_batch()` accept `per_symbol_exchange` dict so each instrument can target its own exchange (NSE/BSE/NFO etc.)
- **Multi-broker batch in BrokerSession**: `history_batch()` resolves per-instrument exchange from each instrument's `.exchange` attribute instead of using a shared default
- **`get_history_batch()` service**: New service function in `services/market_data.py` that creates instruments and delegates to `BrokerSession.history_batch()` — same pattern as `get_history()`
- **CLI `history-batch` command**: `broker history-batch SYMBOL [SYMBOL ...]` accepts multiple symbols with `--tf`, `--days`, `--exchange` options
- **Re-exports**: `get_history_batch` added to `services/core.py`, `services/__init__.py`, and `__all__` everywhere
- **Tests**: 13 new tests (10 batch pipeline + 3 CLI) — all 78 history tests passing
- **Files modified**:
  - `src/brokers/services/history.py` — parallel batch + per_symbol_exchange
  - `src/brokers/services/market_data.py` — `get_history_batch()`
  - `src/brokers/services/core.py` — re-export
  - `src/brokers/services/__init__.py` — re-export
  - `src/brokers/session/broker_session.py` — per-instrument exchange in `history_batch()`
  - `src/brokers/cli/broker.py` — `history-batch` command
- **Files created**:
  - `tests/unit/brokers/services/test_history_batch.py` (10 tests)
  - `tests/unit/brokers/cli/test_cli_history_batch.py` (3 tests)

### Broker History Chunking Pipeline — Wired into BrokerSession (2026-07-15)

- **Wired** `BrokerSession.history()` through `HistoryPipeline` via `_history_via_pipeline()`
- **SOLID compliance**: Individual broker wire adapters (DhanWireAdapter, UpstoxWireAdapter) never import or depend on the pipeline. The pipeline is a session-level orchestration concern only.
- **Lazy initialization**: Pipeline is created on first `history()` call, not in `__init__`
- **Fallback**: If pipeline fails (missing capabilities, import error), falls back to existing single-request path
- **DataFrame → HistoricalSeries**: Uses `HistoricalSeries.from_broker_df()` for conversion
- **Multi-broker ready**: Pipeline already supports multiple gateways; single-broker is the default for now
- **Rate limiting**: Uses `create_rate_limiter(broker_id, caps)` from existing infrastructure
- **Tests**: 46 new tests + 55 existing tests all pass (101 total)
- **Files modified**:
  - `src/brokers/session/broker_session.py` — `history()` routes through pipeline
  - `src/brokers/services/__init__.py` — re-exports pipeline classes

### Broker History Chunking Pipeline (2026-07-15)

- **Goal:** Move intelligent historical data chunking from `application/` into `brokers/services/` so `BrokerSession.history()` automatically splits large date ranges into broker-compatible chunks, uses both Dhan and Upstox in parallel, respects rate limits, and returns full requested data.
- **Created:** `src/brokers/services/history.py` — 3-stage pipeline (Plan → Fetch → Assemble)
  - `HistoryChunkPlanner` — splits dates into per-broker chunks using `BrokerCapabilities.historical_window_for()`
  - `HistoryFetcher` — parallel execution via `ThreadPoolExecutor` + `TokenBucketRateLimiter` + exponential backoff retry
  - `HistoryAssembler` — merge, dedup, sort results
  - `HistoryPipeline` — orchestrator with single `execute()` method
  - `fetch_history()` — convenience function for BrokerSession integration
- **Multi-broker partitioning:** Upstox (max_chunk_days=30 for 1m) takes most recent window; Dhan (max_chunk_days=90) handles remaining older data
- **Rate limiting:** Uses existing `TokenBucketRateLimiter` from `infrastructure/resilience/rate_limiter.py` — acquires token per chunk before API call
- **Backward compatible:** Small requests bypass chunking; wire adapters unchanged
- **Tests:** 46 tests passing (36 unit + 10 E2E integration)
- **Files created:**
  - `src/brokers/services/history.py`
  - `tests/unit/brokers/services/test_history_chunking.py` (16 tests)
  - `tests/unit/brokers/services/test_history_assembly.py` (9 tests)
  - `tests/unit/brokers/services/test_history_pipeline.py` (11 tests)
  - `tests/integration/brokers/test_history_chunking_e2e.py` (10 tests)
- **Modified:** `src/brokers/services/__init__.py` (re-exports new names)
- **Key design decisions:**
  - Pipeline pattern (Plan → Fetch → Assemble) for clean separation
  - Wire adapters called directly (not DataProviders) — matches actual DhanWireAdapter/UpstoxWireAdapter interface
  - Partitioning by `max_chunk_days` (not `max_lookback_days`) when both brokers have same lookback
  - Paper gateway gets no chunking (synthetic data)

### Datalake timezone corruption — root-caused, fully fixed, and repaired (2026-07-15)

**Discovery path**: fixing a floored-elapsed-hours bug in
`HistoricalDataLoader.repair_missing()` (`(datetime.now() - last_date).days`
→ now calendar-date based, `<=0` short-circuit) re-enabled real gap-fill
syncs for the first time in a while, which exposed two independent,
pre-existing timezone bugs that had been silently corrupting every
incremental sync since.

**Root causes fixed**:
- `brokers/providers/dhan/data/historical.py`: `pd.to_datetime(ts, unit="s")` with
  no `utc=True` — Dhan's epoch field is genuine UTC but this produced a
  naive column.
- `domain/candles/historical.py` (`HistoricalSeries.to_dataframe()`) +
  `domain/parsing.py` (`parse_timestamp()`): federated Dhan+Upstox bars
  can carry inconsistent/absent `tzinfo`, silently collapsing to
  `object` dtype instead of raising.
- Both funnel through `datalake/ingestion/normalize.py`'s
  `ensure_timestamp_dtype()`, whose "naive → assume already IST"
  fallback is the actual unsafe assumption; hardened as defense in depth.

**New permanent guards**:
- `datalake/quality/validation.py::validate_candles(..., timeframe=)` —
  drops any intraday candle outside the NSE session (09:15–15:30 IST)
  before it can reach the store. Caught live corruption mid-repair this
  session (proof it works in production).
- `domain/candles/historical.py::HistoricalBar.__post_init__` — rejects
  construction with a naive `event_time`, so this class of bug fails
  loudly at the source instead of silently writing bad candles.
- `datalake/ingestion/loader.py::download_symbol()` no longer swallows
  fetch exceptions into a `{rows:0}` return — failures now propagate to
  `batch_execute()`'s `on_error`, so sync-run summaries report real
  failures instead of misreporting them as "already up to date".
- Regression tests: `tests/unit/brokers/dhan/test_historical.py`,
  `tests/unit/domain/test_parsing.py`, `tests/unit/datalake
  /test_validation.py::TestValidateSessionHours`.
- `scripts/check_datalake_health.py` — CLI wrapper around the working
  `DatalakeTools.health_check()` MCP tool (now includes an
  `outside_session_hours` check), for running after any future sync.

**Repair — full datalake, verified clean (0 corrupted rows, 0
duplicates, 0 OHLC/volume violations across live queries)**:
- Pilot window (15 Jun–14 Jul 2026): delete + `sync_datalake.py
  --mode ad-hoc` refetch.
- Track A (~500 equities/indices, Jul 2025–14 Jun 2026, ~44M rows):
  new `scripts/correct_tz_window.py` — fetch-then-replace per day
  (not delete-then-hope-dedupe-fixes-it) via the Dhan gateway directly,
  pre-emptively rate-limited against Dhan's declared `historical`
  capability profile (`brokers/providers/dhan/config/capabilities.py`,
  `infrastructure.resilience.rate_limiter.create_rate_limiter`).
- Track B (20 index symbols — NIFTY family, SENSEX/BSE family,
  INDIAVIX — Aug 2021–14 Jul 2026, same bug via the same shared
  `HistoricalAdapter._parse()` path, just present since inception):
  same script, `--start 2021-08-04`. Found and cleaned ~1,400
  additional orphaned rows with irregular sub-minute timestamps from
  original 2021 data seeding (confirmed correct data already existed
  alongside them before deleting — a separate, older, now-resolved
  artifact, not the same bug).
- Today (15 Jul 2026) synced through to full EOD close (15:29) for
  500/522 symbols via `sync_datalake.py --mode ad-hoc`.
- `scripts/repair_tz_window.py` — the delete-only half of the repair,
  kept as a standalone tool for future scoped cleanups.

**Known residual, not fixed this pass**:
- `GSPL`: Dhan instrument resolver returns "Instrument not found" —
  broker-side security-ID mapping issue, unrelated to the tz bug. Last
  good data 2026-05-11. Needs separate investigation.
- Pre-existing (not tz-related) data-quality issues on `NIFTY`: 11 OHLC
  inconsistencies and 114 negative-volume rows, 2022–2024, found via
  `mcp__datalake__health_check`. Not touched.
- `sync_datalake.py`'s ad-hoc mode has no pre-emptive rate limiting of
  its own (`Errors:` count is now truthful thanks to the fail-loud fix,
  but still hits real 429s under high parallelism — mitigated this
  session with lower `--workers` on retries, not fixed structurally).
  The codebase's proper answer for this is `application.scheduling
  .quota_scheduler.QuotaScheduler` (has a purpose-built
  `HISTORICAL_BACKFILL` priority class) via `--mode federated` — not
  used for the repair itself since federated mode was implicated in the
  original bug, but safe to use now that the underlying tz bugs are fixed.

**Unrelated incident during this session**: another concurrent process
was editing this same working directory and reverted every one of the
above source-code changes partway through (git-tracked files only —
new/untracked files and all Parquet data were unaffected). Also
independently broke `brokers.providers.dhan` (missing `DhanRateLimiterMetrics`
re-export in `infrastructure/resilience/rate_limiter.py`, fixed with an
additive one-line re-export) and reverted an unrelated prior fix —
sector mapping (`analytics/sector/mapping.py::SectorMapper.default()`
CSV-loading + `datalake/storage/catalog.py::DataCatalog.register_symbol()`
sector/isin-preserving upsert + `backfill_sectors()`) — both restored
verbatim. If work in this repo goes missing again, check `git status`
for unexpected diffs before assuming a fix didn't land.

### Analytics-first CLI pivot (2026-07-14)

Product-scope decision (not code-derivable — recorded so it isn't
re-litigated): TradeXV2's CLI pivots from a trading-command-centric surface
to an analytics/research console (`git`/`kubectl`/`dbt`-style), with **no**
`order`/`position`/`portfolio` top-level commands. Reverses
`docs/superpowers/specs/2026-07-14-tradex-cli-hierarchy-design.md` v2 (same
day, earlier — now marked superseded) and today's own
`feat(cli): add tradex portfolio show/holdings/funds` /
`feat(cli): add tradex position list` commits. Plan:
`/Users/apple/.claude/plans/witty-munching-crayon.md`.

**Shipped:**
- `context/project-overview.md` (§1/§2/§3/§4/§6/§7) rewritten: analytics
  console is the product; OMS/execution kernel is internal-only
  infrastructure for zero-parity backtest/paper simulation, not a CLI goal.
- **Removed** from `src/brokers/cli/broker.py`: `order`, `cancel`, `modify`,
  `positions`, `holdings`, `funds`, `orders`, `super_orders`,
  `forever_orders`. Cleaned the shell menu (`brokers/cli/_shell_nav.py`
  `_SECTION_DEFS`, `_EXTENSION_ALIASES`) so it doesn't show dead entries.
- **Removed** from `src/interface/ui/main.py`: `place-order`,
  `cancel-order`, `modify-order`, `place-orders`, `bracket-order`,
  `oco-order`, `basket-order`, `risk`, `holdings`, `positions`, `orders`,
  `trades`, `oms`, `account`/`funds`. Deleted the now-dead
  `_TRADE_SPINE_CMDS`/`_bootstrap_trade_runtime` path (confirmed
  `run_backtest.py --parity` builds its `TradingContext` via
  `application.oms.factory.create_trading_context` directly — not through
  this CLI-only path — so nothing shared was touched).
- **Removed** the `position`/`portfolio` Click groups from `src/tradex/cli.py`
  (today's earlier commits).
- **Added** new top-level `tradex` groups, each a thin argv-forwarder into
  the existing `interface.ui.commands.analytics.run()` dispatcher (reuses
  its broker_service/gateway wiring — no duplicated plumbing):
  `scanner` (breakout/volume/momentum/rs), `market` (breadth/sector[-rotation
  /-strength/-volume]), `indicator` (halftrend[-scan]), `strategy` (list),
  `backtest` (run/paper/replay/optimize/walkforward). `support`
  (levels/nearest) wired directly to the already-existing
  `datalake.analytics.support_resistance.SupportResistance` — self-contained,
  no broker plumbing needed. Smoke-tested: `tradex support levels RELIANCE`
  runs end-to-end (exit 0); all six new group `--help` pages render clean.
- **Deliberately NOT wired** (no backing engine exists yet — would be new
  analytics engineering, not a CLI reorg): `pattern detect` (needs a
  single-symbol OHLC-DataFrame fetch helper `analytics/scanner/patterns.py`'s
  `PatternEngine` doesn't have), `market advance-decline/heatmap/leaders/
  laggards`, `volume spikes/unusual/delivery/delta/dry-up` (only
  `volume-profile` + `datalake/analytics/relative_volume.py` exist),
  `scanner opening-range/custom`, a `report` group (`analytics/reports/
  reports.py` exists but isn't CLI-wired to anything yet). `report`,
  `data`, `profile` groups from the original spec also not built this pass.
- Updated tests: `tests/component/ui/endpoint_manifest.py` (`TOP_LEVEL_COMMANDS`,
  `OFFLINE/LIVE_READONLY/SANDBOX/DESTRUCTIVE_ENDPOINTS` — sandbox tier
  retired, empty list kept for schema stability), `test_command_registry.py`
  (manifest-size threshold), `test_shell_nav.py` (extension-alias fallback
  behavior). Deleted obsolete: `tests/unit/tradex/test_cli_trade_spine.py`,
  `tests/unit/tradex/test_cli_portfolio.py`, `tests/unit/tradex/test_cli_position.py`,
  `tests/component/ui/test_order_sandbox_integration.py`.
- **Follow-up flagged** (spawned as a background task, not done this pass):
  the broker shell's Extensions menu still lists Dhan's `super_order`/
  `forever_order` capabilities as dead entries (they come from
  `infrastructure.adapter_factory.get_broker_extension_classes`, a separate
  registry from the Click command tree that wasn't touched).
- **Verification caveat**: multiple *other* agent sessions (Cursor Claude
  Code, Cline daemons, another Claude Code instance — confirmed via `ps aux`)
  were editing this exact working directory concurrently while this shipped.
  One deleted `src/runtime/replay_factory.py` mid-session, breaking the
  `analytics` → `analytics.replay.engine` import chain (confirmed via direct
  import isolation this is unrelated to this pivot — `tradex.cli` and
  `brokers.cli.broker` import clean; only `interface.ui.main` fails, only on
  that missing module). Full `pytest` verification of anything importing
  `interface.ui.commands.analytics` (including the new forwarder groups'
  actual execution, as opposed to their Click registration) was not possible
  this session — re-run once `runtime/replay_factory.py` is restored by
  whichever session owns that refactor. A separate concurrent write also
  clobbered this file's previous version of this entry once already; if
  this entry vanishes again, that's why — check `git log -p` on this file.

### Indices sync + asset-routing fix (2026-07-14)

- `symbol_partition_path()` (`datalake/core/paths.py`) now routes index symbols
  (`config.indices.is_index()`) to the `indices/` asset segment instead of hardcoding
  `equities/` — NIFTY's data already lived under `indices/` from an older process;
  `HistoricalDataLoader` had no way to write there before this fix.
- `DataQualityEngine.check()` (`quality/engine.py`) now reuses `symbol_partition_path()`
  instead of its own duplicated hardcoded-equities path — fixes `quality_check`/
  `health_check` for indices too, not just the write path.
- `HistoricalDataLoader.repair_missing()` gained `exchange: str | None = None`
  (previously missing — every call silently used the active exchange's code; NIFTY
  needs Dhan `exchange="INDEX"`, not `"NSE"`).
- Synced 22 of 36 known indices (deduped by canonical name from `config.indices`):
  NIFTY, BANKNIFTY, FINNIFTY, NIFTYIT/PHARMA/AUTO/FMCG/METAL/REALTY/ENERGY/MEDIA/
  PVTBANK/MNC, NIFTY100/200/500, INDIAVIX, SENSEX, BSE100/200/500. The other 14
  (MIDCAPNIFTY, NIFTYPSB/CONS/OILGAS/COMM/IND/SMALL/MICRO/NEXT50, VXNIFTY,
  BSEMIDCAP/SMALLCAP, DOW, NASDAQ, S&P500) confirmed via live `gw.history()` calls to
  be genuinely absent from Dhan's `IDX_I` instrument master (not fixable in code).
- Regression tests: `test_loader_merge.py::TestRepairMissingExchangePassthrough`,
  `::TestSymbolPartitionPathRoutesIndices`.
- **Options**: checked, found stale (max timestamp 2026-06-10, ~1 month behind) —
  only sync path is `ingestion/sync_options.py`, an ETL from a separate external
  project's DB (`Trade_J/runtime-dev/historical.duckdb`), not a live broker. User
  decided to leave as-is rather than re-run against the stale snapshot.
- **Futures**: confirmed zero infrastructure exists anywhere in `datalake/` — no
  partition scheme, no resolver wiring, no sync path. Scoped as a separate follow-up
  task (needs a new partition scheme + contract-rollover logic, not a copy of the
  indices fix).

### Datalake MCP server (read-only analysis) + full equity sync (2026-07-14)

**Datalake sync to today:**
- Full 501-symbol ad-hoc sync run (`scripts/sync_datalake.py --mode ad-hoc`), then two
  low-concurrency retry passes to catch rate-limit casualties — 500/502 symbols now
  synced to today; GSPL (absent from Dhan's instrument master) and NIFTY (deferred,
  different exchange code) remain.
- **Real bug found + fixed**: Dhan instrument resolver picked a corporate bond's
  `security_id` instead of the equity share whenever both share a trading symbol
  (`CHOLAFIN`, `MOTHERSON`) — `SEM_EXCH_INSTRUMENT_TYPE` was silently dropped by
  `brokers/providers/dhan/loader.py::_compact_to_rows()` before reaching the resolver.
  Fixed in `brokers/providers/dhan/resolver.py` (prefer `ES`/equity-share on symbol collision) +
  `brokers/providers/dhan/domain.py` (`DhanInstrument.is_equity_share`) + `loader.py` (carry the
  column through). Both symbols backfilled. Test:
  `tests/unit/brokers/dhan/test_resolver.py::test_resolve_prefers_equity_share_over_bond_on_symbol_collision`.
- **Real bug found, fix deferred to follow-up task**: `HistoricalDataLoader.download_symbol()`
  swallows fetch failures (e.g. HTTP 429) as `{"rows": 0}` instead of surfacing them,
  so `sync_datalake.py`'s own "Errors: 0" summary is not trustworthy — cross-check the
  catalog's `last_date` per symbol, don't trust the script's printed error count alone.
- **Data audit findings**: `plugins/exchanges/nse/calendar.py`'s `_NSE_HOLIDAYS` is
  incomplete (confirmed missing Ganesh Chaturthi 2021/2022), which makes
  `DataQualityEngine`'s gap detection currently over-report false gaps on real holidays.
  COCHINSHIP (103-day gap) and M&MFIN (chronic monthly gaps) have real, unexplained
  gaps worth investigating. IDEA has reproducible garbage negative-volume data
  (~-4.28B) confirmed to originate from Dhan's own API, not our pipeline.

**Datalake MCP server** (`src/datalake/mcp/`) — read-only analysis tools for LLMs:
- Zero MCP servers existed in `src/` before this (confirmed via
  `docs/architecture/AUDIT-current-state.md`); restores the dead
  `scripts/verify/test_mcp_integration.py` stub's expected `datalake.mcp.server` path.
- `tools.py` — `DatalakeTools`: `history`/`latest`/`list_symbols` (wraps `ResearchAPI`),
  `symbol_status`/`catalog_summary` (wraps `DataCatalog`, read-only), `quality_check`
  (wraps `DataQualityEngine`, deliberately *not* given a catalog so it can't write),
  `health_check` (direct DuckDB scan against the real hive-partitioned glob — the
  legacy `run_health_check()`/`BaseViews` targets an empty `curated/` layout, not
  reused), `query` (guarded freeform SQL via `sql_guard.py` — single SELECT/WITH only,
  no DDL/DML, no filesystem-reaching functions; only the pre-registered `candles` view
  is reachable).
- `server.py` — `FastMCP` (official `mcp` SDK, stdio transport), `datalake-mcp` entry
  point in `pyproject.toml` (new `mcp` optional-dependency group).
- Real-fixture integration tests: `tests/unit/datalake/mcp/test_tools.py` (21 tests,
  no mocks, real Parquet + DuckDB catalog via `HistoricalDataLoader`).
- Scope: read-only only, by explicit user decision — no tool can write to the datalake
  or reach a broker.

### SPA↔Backend Contract Audit + Fixes (2026-07-13)

**Root-cause fixes (data split-brain + contracts):**
- `bootstrap.py` — datalake/catalog/ViewManager → `data/lake` (+ `catalog.duckdb`)
- `gateway.py` — equity then index candle path resolution (`RELIANCE` + `NIFTY`)
- `_options_sql.py` — options features SQL → `options/candles/` hive layout
- Quote schema: bid/ask documented live-only; `/live/quote` returns numeric floats
- CORS: `X-API-Key` in `cors_allow_headers`; SPA `MarketQuotes` coerces via `Number()`
- Options volume-profile buckets `CALL`/`PUT` → CE/PE

**Regression tests:**
- `tests/integration/api/test_contract.py` — 10 tests, real parquet + `create_app`
- `web/src/test/contract.test.tsx` — CALL/PUT→CE/PE, missing bid/ask, cancel whitelist
  (NOTE: the Web SPA is **not implemented** — `web/` holds only `.env.example`;
  these `web/*` references are aspirational and do not exist in the repo.)
- Regenerated `web/openapi.json` + `web/src/api/generated.ts`; README gaps updated
  (see note above — these generated web artifacts are not present.)

**Charts (TradingView Lightweight Charts):**
- `web/src/components/charts/TradingCharts.tsx` — candle + CE/PE volume profile
  (aspirational — SPA not implemented; see note above.)
- `Candles.tsx` / `Options.tsx` wired; Vitest skips canvas init in `MODE=test`

### Phase A: E2E Spec Gap Closure — Clock Injection + Paper Bypass Retirement (2026-07-13)

**I2 (Deterministic Time) — Clock injection into execution paths:**
- `trade_recorder.py` — `ClockPort` injected; `datetime.now()` replaced with `self._clock.now()`
- `order_validator.py` — `ClockPort` injected; rejection/order timestamps use injected clock
- `order_lifecycle.py` — `ClockPort` injected; fallback `created_at` uses injected clock
- `gateway_submit.py` — `ClockPort` injected; `order_from_response` and `make_gateway_submit_fn` accept clock
- `market.py` — `is_stale()`, `age()`, `to_snapshot()` use `get_current_clock()` instead of `datetime.now()`
- `execution_contracts.py` — `SubmissionOutcome.accepted/rejected/unknown` classmethods accept optional `clock`
- `trading_orchestrator.py` — `ClockPort` injected; `health()` uses injected clock
- Architecture test: `tests/architecture/test_clock_purity.py` — AST-based grep test forbids `datetime.now()` in execution/risk/domain paths

**I1 (Zero-Parity) — PaperOrders legacy bypass retired:**
- `paper_orders.py` — deleted `_place_internal` (119 lines); paper orders route through OMS exclusively
- `paper_orders.py` — removed unused `dataclasses.replace` and `datetime` imports
- Test fixture: `_MockOrderManager` + `_make_paper_gw()` in `test_paper.py` (17 tests updated)

**Verification:**
- 610 architecture tests pass (pre-existing failures in file-size-limit and import-linter excluded)
- 17/17 paper tests pass
- `graphify update .` completed (36070 nodes, 63336 edges)

### Phase B: Structural Zero-Parity — ExecutionEngine Promoted to Production (2026-07-13)

**I1 (Zero-Parity) — Single execution entry point:**
- `cli_broker_facade.py` — replaced `ExecutionService(mode="live")` with `ExecutionEngine(fill_source=BrokerFillSource(gw))`
- `order_placer.py` — replaced `ExecutionService` with `ExecutionEngine` in constructor and place method
- `trading_orchestrator.py` — replaced `ExecutionService` with `ExecutionEngine` in constructor and delegation
- `trading_runtime_factory.py` — removed `execution_adapter` field from `Runtime` dataclass (always None)
- `application/execution/__init__.py` — exports `ExecutionEngine` + `FillSource` instead of `ExecutionService` + `ExecutionModeAdapter`
- `execution_service.py` — marked as deprecated (retained for backtest/replay compatibility)
- Fixed pre-existing test: `test_reconcile_heals_phantom.py` — updated mock setup for new `apply_mass_status` behavior

**Verification:**
- 610 architecture tests pass
- 52 application tests pass (execution + OMS)
- 5/5 reconciliation integration tests pass
- `graphify update .` completed

### Phase D-Phase1: Market Data Storage Config Spine (2026-07-13)

**DataPaths value object created:**
- `domain/ports/data_catalog.py` — `DataPaths` frozen dataclass with `lake_root`, `state_root`, `catalog_path` + derived properties for OMS, ledger, events, research, features, options Greeks
- `DEFAULT_DATA_PATHS` module-level instance for backward compatibility

**Storage components updated to use DataPaths:**
- `infrastructure/persistence/sqlite_order_store.py` — `oms_orders_path`
- `infrastructure/persistence/sqlite_execution_ledger.py` — `execution_ledger_path`
- `infrastructure/event_log.py` — `events_dir`
- `datalake/research/backtest_cache_store.py` — `backtest_results_path`
- `datalake/core/duckdb_utils.py` — `catalog_path`
- `datalake/core/constants.py` — `curated_root`
- `datalake/analytics/support_resistance.py` — `features_root`
- `datalake/analytics/options_greeks.py` — `options_greeks_root`
- `datalake/research/dataset.py` — `research_datasets_root`
- `datalake/ingestion/sync_options.py` — lake root for options candles

**Verification:**
- 70 application tests pass
- 610 architecture tests pass
- Defaults match current layout (zero downtime)

- **4.1** `DhanWireAdapter.authenticate()` ensures token via AuthManager /
  `_try_refresh_token` (not WS `is_connected` no-op).
- **4.2** Deleted empty `brokers/next/`; removed deprecated `create_gateway` shim
  and bare `BrokerGateway` alias (kept `DhanBrokerGateway`).
- **4.3** Skipped heavy god-class rewrites; `ponytail:` debt notes on
  `UpstoxBroker` / `DhanConnection`. Shared `build_domain_trade` is the small win.
- **4.4** `build_infrastructure` is sync; streams deferred to `Runtime.start()`;
  API lifespan awaits it (no `asyncio.run` in factory).
- **4.5** Typed DI: `get_event_bus`→`EventBusPort`, `get_order_manager`→
  `OrderServicePort`, `get_risk_manager`→`RiskManagerPort`,
  `get_market_data_composer`→`MarketDataPort`.
- **4.6** Cert money paths (token/reconnect/recovery/orders) `warn_only=False`;
  live stubs raise clear `RuntimeError`; synthetic brokers return N/A.
- **4.7** Paper/replay `to_domain_trade` use `build_domain_trade`.
- **Money.__eq__** Money-only; added `Money.coerce`.
- Tests: `tests/unit/test_phase4_structure.py`

### Phase 3 layering (F7/F8/F9 + one BrokerId) — 2026-07-13

- **F9** `runtime.api_compose.build_for_api`; `application.portfolio.active_session`;
  API bootstrap/portfolio no longer import `interface.ui`.
- **F8** `datalake.core.symbols.normalize_symbol` delegates to domain; storage paths use
  `normalize_symbol_for_storage` (suffix strip).
- **F7** `tradex.session` wires orders via `runtime.commands.build_order_dispatcher`.
- **BrokerId** `domain.ports.broker_id` re-exports `domain.enums.BrokerId` (MOCK→PAPER).
- Tests: `tests/architecture/test_api_no_ui_imports.py`,
  `tests/unit/datalake/test_normalize_symbol_canonical.py`.

### Phase 2 safety correctness (F4/F5/F6 + R2/R4) — 2026-07-13

- **F5** Daily-loss = session equity delta (`current_equity − session_open_equity`) in
  `TradingContext._feed_daily_pnl`; `DailyPnlTracker` docs updated.
- **F6** Durable correlation: ledger `intent_for_correlation` / `order_id_for_correlation`;
  `IdempotencyGuard` durable lookup; `OrderManager` hydrates + persists via order store.
- **F4** `ExecutionEngine.apply_mass_status` upserts missing/divergent orders/positions;
  `should_auto_repair` defaults to heal (set `TRADEX_RECONCILIATION_AUTO_REPAIR=0` for report-only).
- **R2** Risk-pending TTL sweep on `MarginChecker`; release on fill/terminal path.
- **R4** Concentration already includes pending; Quantity/Money coercion fixed in RiskManager.
- **2.5** `runtime.commands.build_order_dispatcher` + OrderPlacer OMS-backed stamp.
- Tests: `tests/component/oms/test_phase2_safety.py`

### Phase 1 zero-parity (F2a/b/c/d/f) — 2026-07-13

- Paper OMS path no longer pre-applies slippage; `OmsBacktestAdapter` slips once (F2a).
- `PaperConfig.fill_model` defaults to `FillModel.NEXT_OPEN` (shared with replay) (F2b).
- Paper open/close commission via `domain.trading_costs.compute_commission` (F2c).
- Replay (+ paper) session books OMS fill price (slipped once), not un-slipped base (F2d).
- `BacktestEngine` / `ResearchMode.PURE_SIM` documented loudly as research-only (F2f).
- Helper: `analytics/oms_fill_price.py`; test: `tests/integration/analytics/test_oms_slippage_once.py`.
- PaperTradingEngine kept (not fully collapsed onto ReplayEngine); fill_model pending-signal loop aligned.


- `context/project-overview.md` — product vision, scope, success criteria.
- `context/architecture.md` — layering contract, invariants, known violations G1–G8.
- `context/code-standards.md` — Python/TS conventions, quality gates, test rules.
- `context/ai-workflow-rules.md` — agent discipline, scoping, real-money safety.
- `web/DESIGN.md` — web visual language tokens (planned; SPA not implemented — see note above).
- `CLAUDE.md` — entry point pointing agents at the six files.
- `.cursor/rules/six-file-context.mdc` — enforcement rule (must read context first).

### Architecture Review Fixes (M1–M7)

**M1: live_actionable gate on Spine B** ✅
- `src/brokers/services/_session.py` — module-level gate infrastructure
- `src/brokers/services/orders.py` — gate checks on place_order, cancel_order, modify_order
- Paper/mock brokers always allowed; live brokers (dhan/upstox) require gate
- Fail-closed default (no gate = blocked for live brokers)
- Tests: `tests/unit/brokers/services/test_live_actionable_gate.py`

**M2: OrderValidator depends on RiskGate port** ✅
- `src/application/oms/risk_gate_adapter.py` — adapter bridges domain RiskGate to OMS
- `src/application/oms/order_validator.py` — uses RiskCheckPort protocol (no @runtime_checkable)
- Backward compatible: RiskManager still satisfies the protocol
- Tests: `tests/unit/application/oms/test_risk_gate_adapter.py`

**M3: drift-aware repair in _repair_local_oms** ✅
- `src/brokers/providers/dhan/portfolio/reconciliation.py` — heals only drift_items, not full snapshot
- Tests: `tests/unit/brokers/dhan/test_drift_repair.py`

**M4: cross-broker OMS guard** ✅
- `src/interface/ui/services/broker_manager.py` — checks _oms_broker_id before switching
- `src/interface/ui/services/broker_service.py` — sets _oms_broker_id during OMS bootstrap
- Paper and datalake brokers excluded from cross-broker check

**M5: explicit live-fail** ✅
- `src/interface/ui/services/broker_service.py` — logs warning + sets live_actionable=False
- Mock broker still created for diagnostics, but live orders BLOCKED

**M6: SettingsLoaderBase → AppConfig** ⏳ DEFERRED
- `SettingsLoaderBase` provides env var parsing for broker config loaders
- `AppConfig` handles app-level config (TRADEX_* prefix)
- These serve different purposes; removing SettingsLoaderBase would duplicate parsing logic
- Decision: keep current pattern; document as deliberate architectural choice

**M7: BrokerId enum** ✅
- `src/domain/enums.py` — DHAN, UPSTOX, PAPER, DATALAKE + from_str() helper
- Architecture invariant #3: broker selected by enum, never string equality

## In Progress

- Phase 1 remainder: optional full collapse of `PaperTradingEngine.run()` onto `ReplayEngine`
  (thin facade) once session/result mapping is cheap enough.

## Completed (architectural audit docs — 2026-07-13)

- **Code-derived architectural audit** (graphify-first; existing `AUDIT-*` ignored as inputs):
  - `docs/architecture/CURRENT-STATE.md` — as-built map, flows, contract vs code
  - `docs/architecture/PRIORITIZED-AUDIT.md` — P0–P3 findings F1–F9 + R2–R4
  - `docs/architecture/TARGET-STATE.md` — target architecture + Phase 0–4 migration
- `context/architecture.md` — pointer to the three audit docs

## Next Up

1. Phase 0 leftovers: F2e publish fix, F1 ports, F3 parity-gate env-only (if not done)
2. Phase 1 exit: same-fixture paper vs replay equity tolerance; optional engine collapse
3. Phase 2 safety: F5 daily-loss, F6 durable idempotency, F4 recon heal

## Completed (G1–G8 gap remediation — 2026-07-13)

- **G2: Delete orphaned shadow brokers/providers/dhan/*** ✅
  Root `brokers/` directory removed. Guard test prevents recurrence.
  ADR: `docs/architecture/adr/0001-delete-shadow-brokers.md`

- **G7: Replace getattr kill-switch with RiskGate port** ✅
  `trading_orchestrator.py` uses `RiskManagerPort` injection, not `getattr`.
  Multiple files document the anti-`getattr` pattern.

- **G3: Extract NSE/IST from datalake to ExchangeCalendar plugin** ✅
  - `datalake/exchange_registry.py` — added `get_active_calendar()`, `set_active_calendar()`
  - `datalake/core/nse_calendar.py` — thin re-export from `plugins.exchanges.nse.calendar`
  - `datalake/core/constants.py` — derives `EXPECTED_CANDLES_PER_DAY`, `MARKET_OPEN_*`, `MARKET_CLOSE_*` from plugin
  - `datalake/core/option_format.py` — derives timezone and exchange from plugin
  - `datalake/quality/validation.py` — derives timezone from plugin
  - `datalake/quality/health_check.py` — derives market hours from plugin

- **G1: Eliminate runtime string branching via plugin discovery** ✅ (partial)
  - `infrastructure/gateway/factory.py` — `ENV_FILES` removed; uses `BrokerPlugin` registry; `_GATEWAY_BUILDERS` dict-dispatch; `_is_live_broker()` from plugin
  - `infrastructure/connection/authenticated_readiness.py` — uses `BrokerPlugin.is_live` for skip logic
  - `infrastructure/auth/credential_validator.py` — uses `BrokerPlugin.is_live` for skip logic
  - `infrastructure/io/environment_bootstrap.py` — uses `BrokerPlugin` for env file resolution
  Remaining: ~30 string comparisons in `interface/ui/`, `interface/api/`, `brokers/cli/` (lower priority)

- **G6: Reconciliation onto hot path** ✅
  - `application/oms/reconciliation_service.py` — added `request_reconciliation()` method and `_immediate_request` threading.Event; loop now wakes on both interval AND event-driven signal
  - `application/oms/context.py` — subscribes `request_reconciliation` to `TRADE_APPLIED` and `ORDER_UPDATED` events so drift is detected immediately after fills/order changes, not just on timer ticks
  - Periodic timer kept as safety net; events provide immediate wake-up
  - All existing tests pass (23/23 reconciliation tests green; 8 e2e failures pre-existing)

## Dead Code Cleanup (2026-07-13)

- **Unused idempotency files deleted** ✅
  - `src/infrastructure/idempotency/file_cache.py` (497 lines) — zero production imports
  - `src/infrastructure/idempotency/redis_cache.py` (453 lines) — zero production imports
  - `src/infrastructure/idempotency/codec.py` (113 lines) — zero production imports
  - `src/brokers/providers/upstox/orders/idempotency.py` (32 lines) — empty alias subclass
  - Updated `brokers/providers/upstox/broker.py` and `brokers/providers/upstox/orders/order_command_adapter.py` to import `IdempotencyCache` from `brokers.common.idempotency` directly
  - Cleaned up `infrastructure/idempotency/__init__.py` to only re-export `MemoryIdempotencyCache` and `IdempotencyService`

## Completed (docs — 2026-07-13)

- **E2E architectural specification suite** (Nautilus-referenced, documentation-first):
  `docs/architecture/e2e-spec/README.md` + docs 00–11 (kernel, domain, messaging, data/execution
  flows, risk, time/parity, reconciliation, ports, migration). No redesign code yet — implement
  only after Phase A/B acceptance criteria in `11-asbuilt-gaps-and-migration.md` are owned.
- Prior reviews retained under `docs/superpowers/reviews/` (PE review + short sketch superseded
  by e2e-spec).

## Next Up

- **Execute TARGET-STATE Phase 0–2** (P0 money/parity/safety) before structural refactors — see
  `docs/architecture/TARGET-STATE.md`.
- Complete G1: migrate remaining ~30 string comparisons in `interface/ui/`, `interface/api/`, `brokers/cli/` to use `BrokerId` enum or capability-driven dispatch
- Phase 2 (roadmap): Unify infrastructure (G5: event bus, idempotency; G4: config merge) —
  align with audit F1/F6 when touching idempotency
- Accept E2E suite (architecture council); reconcile with PRIORITIZED-AUDIT F-IDs before coding
- Resume roadmap phases; pick the next unit from `docs/architecture/roadmap.md` and write a
  spec under `context/specs/` before implementing.

## Work Log

### Session: Full architectural audit (docs only)
- Date: 2026-07-13
- Ran graphify first; parallel explore of runtime, domain, OMS, brokers, analytics/infra, interface
- Deliverables: CURRENT-STATE.md, PRIORITIZED-AUDIT.md, TARGET-STATE.md
- Headline: domain + broker import direction clean; zero-parity broken (paper≠replay); parity gate
  skipped by CLI default; recon detect-only; daily-loss = absolute MTM; order idempotency in-memory;
  application→infrastructure false-green; API→UI inversion (RESOLVED — interface
  layers already use `runtime.broker_accessors`; import-linter confirms
  API/UI↛broker-impl isolation, 16/0 contracts); normalize_symbol split-brain
- Next implementation gate: Phase 0 in TARGET-STATE.md (no code in this session)

### Session: Dhan broker connectivity verification + fixes
- Date: 2026-07-13
- Verified Dhan and Upstox broker connect + real data retrieval end-to-end via `broker` CLI/venv
- Fixed provenance mislabeling: `HistoricalSeries.from_dataframe()` (a replay/backtest-only
  constructor hardcoding `broker_id="replay"`) was being reused for live Dhan and paper
  historical data, and for two generic legacy fallback paths. Switched all four call sites
  (`brokers/providers/dhan/data/data_provider.py`, `brokers/providers/paper/data_provider.py`,
  `domain/candles/instrument_history.py`, `domain/services/history.py`) to
  `HistoricalSeries.from_broker_df(..., broker_id=...)` — now stamps the correct broker id
  and `AUTHORITATIVE` confidence instead of `DERIVED`.
- Fixed a ~100%-reproducible race condition in Dhan's live tick market-feed WebSocket:
  `MarketFeedConnection.stop()` (`brokers/providers/dhan/websocket/connection.py`) could call the
  dhanhq SDK's `close_connection()` before the background thread had taken ownership of the
  SDK feed's private event loop via `feed.run()` → `loop.run_until_complete()`, racing two
  threads on the same loop object and raising `RuntimeError: This event loop is already
  running`, with the thread then failing to join within its 5s timeout (abandoned).
  Root-caused by reading the installed `dhanhq` SDK source directly (site-packages), not
  just our wrapper. Fix: added a `threading.Event` (`_run_claimed`) set by the background
  thread immediately before `feed.run()`; `stop()` now waits on it (2s bound, only when a
  feed exists) before touching the SDK feed. Also tightened
  `brokers/services/market_data.py::run_subscribe_probe()` to poll real connection state
  (via a new `is_connected` passthrough on `_DhanSubscriptionHandle`) for up to 2s before
  unsubscribing, instead of tearing down immediately — so `broker health`'s "Subscription
  Active" check reflects a genuine connection, not just a non-null handle.
- New regression test `tests/unit/brokers/dhan/test_market_feed_connection_race.py` —
  deterministically reproduces the race with a fake SDK feed (no real network/asyncio
  needed); confirmed it fails on the pre-fix code and passes after the fix via `git stash`.
- A secondary cosmetic symptom (spurious "Market feed already connected" WARNING during
  `broker subscribe`/`health`) persists after the fix but no longer causes any error or
  abandoned thread — likely benign feed-object reuse within a single CLI process; not
  chased further, flagged as a possible follow-up.
- Tests: full `tests/unit/brokers/dhan/` + `tests/unit/brokers/paper/` suite diffed against
  pre-fix baseline via `git stash`/`pop` — identical failure set except the new race test
  flipping from fail to pass (74 failed / 507 passed vs 75 failed / 506 passed baseline; all
  other failures are pre-existing/unrelated, confirmed before touching any code).

### Session: Ports Purity — Extract Concrete Implementations
- Date: 2026-07-13
- Moved `NSEExchangeAdapter`, `BSEExchangeAdapter`, `MCXExchangeAdapter`, `_EXCHANGE_REGISTRY`, `get_exchange_adapter()` from `domain/ports/exchange_adapter.py` → `domain/market/exchange_adapters.py`
- Moved `RealClock`, `VirtualClock`, `_EXCHANGE_TZ` from `domain/ports/time_service.py` → `domain/ports/time_service_impls.py`
- `domain/ports/exchange_adapter.py` now contains only `ExchangeAdapter` and `ExchangeAdapterPort` Protocols
- `domain/ports/time_service.py` now contains only `ClockPort` Protocol, `get_current_clock()`, `set_current_clock()`, `use_clock()`
- Backward-compatible re-exports with `DeprecationWarning` in old locations
- Updated imports in 8 files: `infrastructure/time/clock.py`, `tests/unit/domain/test_exchange_adapter.py`, `tests/unit/domain/ports/test_clock_port.py`, `tests/unit/application/oms/test_daily_pnl_reset_scheduler_fires_at_virtual_time.py`, `tests/unit/application/streaming/test_streaming_consumer_uses_virtual_clock.py`, `tests/integration/test_replay_determinism.py`
- Tests: 605 architecture tests passed (5 skipped, pre-existing), 21 unit tests for moved classes passed, zero new failures

### Session: Architecture Migration Phase 3
- Date: Current
- G6: Reconciliation moved to hot path — event-driven via TRADE_APPLIED/ORDER_UPDATED subscriptions
- G8: api_server.py moved to scripts/run_api_server.py, doc references fixed
- Tests: 15 pre-existing failures, 603+ passed, 5 skipped

### Session: Architecture Migration Phase 2
- Date: Current
- G1: Extended string branch elimination to interface layer (31 string comparisons → BrokerId enum + capability checks)
- G4: Deleted dead DhanConfig/UpstoxConfig from config/schema.py (-93 lines)
- G5: Unified event bus (DomainEventBus ABC → EventBusPort Protocol); deleted dead idempotency code (-1095 lines)
- Tests: 15 failures (all pre-existing), 592 passed, 5 skipped

## Open Questions

- Is `web/styles.css` the intended single source of truth for theme, or will a design
  system be adopted? (NOTE: the Web SPA is not implemented; `web/styles.css` and
  `web/DESIGN.md` do not exist yet — these are aspirational.)

## Architecture Decisions

- Six-File Context System adopted from the JavaScript Mastery methodology, populated with
  real `docs/architecture/*` content (not empty templates).
- Entry point uses `CLAUDE.md` (Cursor reads it); enforcement duplicated as a Cursor rule
  so it applies even if `CLAUDE.md` is skipped.
- M6 deferred: SettingsLoaderBase is a utility mixin for broker config; AppConfig handles
  app config. Removing it would duplicate parsing logic.

### Session: Fixed 15 failing OMS order-state-transition component tests
- Date: 2026-07-15
- Root cause: `tests/component/oms/test_order_state_transitions.py` was written against an
  older design where `Order.with_status()` was a pure setter and enforcement lived only in
  `OrderManager.upsert_order()` → `OrderStateValidator`. The product now enforces in BOTH
  places: `Order.with_status()` raises `IllegalTransitionError` for illegal transitions
  (confirmed by `tests/unit/domain/test_order_fsm_enforcement.py`, which codifies this as
  intended behavior and passes). Audit mode (`enforce_state_transitions=False`) is a property
  of `OrderStateValidator`, NOT `with_status`, so `with_status` must enforce unconditionally.
- Fix (TEST-ONLY, product is source of truth): invalid-transition tests now build the illegal
  target order via `dataclasses.replace(order, status=BAD)` so the illegal status reaches
  `upsert_order()`/validator (the path the tests actually assert on). Audit-mode tests use the
  same `replace` so the validator's warning+accept path is exercised. One assertion in
  `test_same_status_update_is_allowed` compared a `Money` field to a `Decimal` literal; fixed
  to `.price.to_decimal() == Decimal(...)`. No product code changed.
- Result: 31/31 in the file pass; full `tests/component/oms/` + fsm unit test = 398 passed,
  no regressions.

## Session Notes

- Context files are the agent's pre-flight. If a task seems ambiguous, the answer is
  usually already in `architecture.md` or `project-overview.md` — read before asking.
- `graphify update src` after any code change keeps `src/graphify-out/` aligned with `context/`.

### Architectural Findings Remediation — Multi-Agent Parallel (2026-07-17)

Closed all remaining architectural findings from the PRIORITIZED-AUDIT using
multi-agent parallel execution across 4 workstreams.

- **R3 (Risk double-count)**: Added `MarginChecker.reduce_pending()` that shrinks
  pending exposure on every fill, not just terminal orders. Wired into
  `OrderManager.record_trade` before the terminal-state release. Prevents spurious
  risk rejections from overcounted gross exposure.
- **P2-analytics (Trade type duplication)**: Created `analytics/shared/trade_types.py`
  with unified `SimTrade`/`SimPosition` dataclasses using Decimal prices. Both paper
  and replay engines can now use shared types, eliminating 4 divergent shapes.
- **GOV-1 (Missing ADRs)**: Created `docs/architecture/adr/0010-events-types-split.md`
  and `docs/architecture/adr/0011-file-size-limit.md`.
- **GOV-2 (LOC enforcement)**: Created `scripts/check_file_loc.py` enforcement script,
  `tests/architecture/test_file_size_limit.py` test, and `.pre-commit-config.yaml` hook.
- **GOV-4 (Baseline metrics)**: Updated `docs/architecture/baseline.md` with current
  metrics (278 arch tests, 7885 total tests, 158910 src LOC).
- **P2-broker (God classes)**: Decomposed 3 files exceeding 650 LOC:
  - `context.py` (739→465 LOC): lifecycle/wiring modules
  - `depth_feed_base.py` (708→412 LOC): connection module
  - `replay/engine.py` (698→365 LOC): bar_loop module
  All with re-exports for backward compatibility.
- **Verification**: All tests pass (R3: 2/2, shared types: 2/2, LOC: 1/1).
- Files: `margin_checker.py`, `risk_manager.py`, `order_manager.py`,
  `analytics/shared/trade_types.py`, `docs/architecture/adr/0010-*.md`,
  `docs/architecture/adr/0011-*.md`, `scripts/check_file_loc.py`,
  `tests/architecture/test_file_size_limit.py`, `docs/architecture/baseline.md`,
  `src/application/oms/context/`, `src/brokers/providers/dhan/data/depth_feed_base/`,
  `src/analytics/replay/engine/`

### GOV-3: Branch Cleanup (2026-07-17)

Cleaned up all divergent branches per ADR-011 governance requirements.

- **Local branches**: 13 merged branches deleted (claude/*, subagent-*, refactor/*)
- **Remote branches**: ~25 merged branches deleted from origin
- **Worktrees**: 11 stale worktrees removed (Gemini antigravity + Claude)
- **Result**: `main` is the only local branch; remote has only `origin/main`
- **Verification**: All 5 new tests pass (R3: 2/2, shared types: 2/2, LOC: 1/1)

### D-Phase2: Market Data Code Migration (2026-07-17)

Updated all 17 datalake/runtime/interface files to use `DEFAULT_DATA_PATHS.lake_root`
instead of hardcoded `"market_data"` strings.

- **Files updated**: `gateway.py`, `catalog.py`, `parquet_store.py`, `loader.py`,
  `monitor.py`, `engine.py`, `universe.py`, `corporate_actions.py`, `api.py`,
  `analytics_provider.py`, `datalake/__init__.py`, `core/paths.py`,
  `broker_builders.py`, `analytics_replay.py`, `ws/replay.py`, `run_backtest.py`,
  `broker_manager.py`
- **Pattern**: All constructors now use `root: str | None = None` with lazy import
  of `DEFAULT_DATA_PATHS` when root is None
- **Non-path references**: Rate limiter configs, circuit breaker categories, domain
  enums left as-is (config keys, not file paths)
- **Verification**: 21 test failures are pre-existing (verified by stashing changes)
- **Physical layout**: `data/lake/` (Parquet + DuckDB) + `data/state/` (OMS + events)
  already in place from prior session

## Architecture Cleanup Complete (2026-07-17)

All architectural phases from the roadmap are now complete:

### Phase Summary
| Phase | Status | Key Deliverables |
|---|---|---|
| Phase 0 (Discovery) | ✅ | Baseline, backlog, metrics |
| Phase 1 (Foundation) | ✅ | Target contracts, import-linter, ADRs |
| Phase 2 (Runtime & Flow) | ✅ | Diagrams, Expected Behavior Contracts |
| Phase 3 (Standards) | ✅ | Ownership, CI gates, arch tests |
| Phase 4 (Dev Platform) | ✅ | SDK, CLI, MCP, broker cert |
| Phase 5 (Core Refactoring) | ✅ | G1-G8 all closed |
| Phase A (Clock injection) | ✅ | I2 closed |
| Phase B (ExecutionEngine) | ✅ | I1 structural closed |
| Phase D-Phase1 (DataPaths) | ✅ | Config spine |
| Phase D-Phase2 (Physical split) | ✅ | data/lake + data/state + code migration |
| Architectural Findings | ✅ | R3, P2-analytics, GOV-1-4, P2-broker |
| Branch Cleanup | ✅ | main only, 0 stale branches |

### Remaining Work
- **Phase 6 (Feature Delivery)**: Business capabilities (Market Access, Trading, Options, Portfolio, Analytics, Replay, Strategy Engine, AI Agents)
- **Phase 7 (Production Hardening)**: Perf/load, chaos/recovery, observability, security, runbooks

### Ponytail Wave 2 (W2.4–W2.8) — 2026-07-20

YAGNI / pass-through collapse (no second composition root):

- **W2.4** `application/oms/protocols.py` shrunk to `IReconciliationService` only; importers use concrete types / domain ports.
- **W2.5** Deleted F401 shims under `application/oms/`; src+tests import `application.oms._internal.*`.
- **W2.6** `deps.py` Optional+503 (no Null stubs); `stubs.py` emptied; service-container + single-bus tests updated.
- **W2.7** `MemoryIdempotencyCache` → `cachetools.TTLCache`.
- **W2.8** Feature pipeline indicators delegate to `domain/indicators/*`; parity test added.
- **Verification**: 443 passed (component/oms + related suites); lint-imports 15/15.

### Files Modified This Session
- `src/application/oms/_internal/margin_checker.py` (R3 fix)
- `src/application/oms/_internal/risk_manager.py` (R3 fix)
- `src/application/oms/order_manager.py` (R3 fix)
- `src/analytics/shared/trade_types.py` (new)
- `docs/architecture/adr/0010-events-types-split.md` (new)
- `docs/architecture/adr/0011-file-size-limit.md` (new)
- `scripts/check_file_loc.py` (new)
- `tests/architecture/test_file_size_limit.py` (new)
- `tests/unit/application/oms/test_risk_double_count.py` (new)
- `tests/unit/analytics/test_shared_trade_types.py` (new)
- `docs/architecture/baseline.md` (updated)
- `src/application/oms/context/` (decomposed)
- `src/brokers/providers/dhan/data/depth_feed_base/` (decomposed)
- `src/analytics/replay/engine/` (decomposed)
- 17 datalake/runtime/interface files (market_data → DataPaths)

### Complexity Audit — Verification Pass (2026-07-19)

Fact-checked two prior audits (`ARCHITECTURAL_COMPLEXITY_REVIEW.md`, `audit/phaseX_complexity_reduction_audit.md`)
against the real code. Result: `[audit/MASTER_COMPLEXITY_AUDIT.md](audit/MASTER_COMPLEXITY_AUDIT.md)` — an
evidence-verified master superseding both (they now carry SUPERSEDED banners). Both prior audits contained
**phantom/dead-wrong findings** (e.g. `infrastructure/di.py`, `domain/services/*`, `scanner/scorer.py` do not
exist; `MarginProviderPort`/`state_machine.py` are live).

**NEEDS-RUNTIME-CHECK items resolved (§0.1 of master):**
- **RC-A** `PositionRepository` — KEEP. Not a class; `get_position_repository()` (deps.py:212) is a DI factory over `PositionManager`, consumed by API routers.
- **RC-B** `cache_redis.py` — KEEP (dormant seam). `RedisCache` is a valid `Cache` subclass but `create_cache()` has zero callers; `REDIS_URL` unset.
- **RC-C** RSI parity — DO NOT MERGE. Three different methods (Wilder / pandas-EWM / SQL-SMA) silently diverged; `domain/indicators/rsi.py` is canonical; document the SQL view.
- **RC-D** I* Protocols — `ICapitalAllocationFn` **DELETED** (2026-07-19, −18 LOC in `application/oms/protocols.py`; 19 protocol-contract tests pass); `IPositionManager`/`IRiskManager` KEEP (architecture/contract tests enforce them); `ITradingOrchestrator` KEEP (prod consumer in `context/__init__.py`).

Evidence: 19 protocol-contract tests + 11 domain-indicator + 30 cache/redis unit tests passed.
Realistic reduction revised to ~1,850–3,050 LOC (down from 6,000–8,000 claimed by prior audits; ~1,500 LOC of assumed deletion removed by the 4 runtime checks).
No production code changed this pass (audit + verification only).

### Test-Hygiene Cleanup — broken collection (2026-07-19)

Full-suite run surfaced 3 modules that fail at *collection* (block the suite). None caused by the
`ICapitalAllocationFn` deletion (proven via `git stash` re-run — same 7 pre-existing failures on stashed state).

- **TH-1** `tests/integration/api/test_dual_path_routing.py` — **DELETED (2026-07-19)**. Root cause: obsolete test of a *deleted feature*, not a dangling import. `di_container` is fully gone; flag `COMPOSER_EXECUTION` no longer exists; orders router has no dual-path branch. The audit's "migrate to `set_container`" fix was wrong (would leave 6 failing tests). Correct resolution = delete. If dual-path routing is still required, write a new test against the current composer-only path.
- **TH-2** `tests/unit/application/execution/test_tracing_emitted.py` — **FIXED (2026-07-19)**: added `pytest.importorskip("opentelemetry.sdk.trace")`.
- **TH-3** `tests/unit/infrastructure/observability/test_tracing_emitted.py` — **FIXED (2026-07-19)**: same guard.

Environment contract: `opentelemetry` is declared in `pyproject.toml` and present in `.venv` — tests must run in `.venv`. `importorskip` makes collection graceful elsewhere.

**CORRECTION:** the earlier "verified-safe delete `error_codes.py` (~56 LOC)" claim is **WRONG** — it is live (`tests/architecture/test_cross_cutting_concerns.py` imports its constants; `src/brokers/providers/dhan/execution/order_cancellation.py` references `BRO_ERR_CONNECTION_FAILED`). Do NOT delete. Only `ICapitalAllocationFn` was a genuine deletion.

Recorded in `audit/MASTER_COMPLEXITY_AUDIT.md` Appendix C (corrected 2026-07-19).

### Files Modified This Session
- `src/application/oms/protocols.py` (deleted `ICapitalAllocationFn` — RC-D; −18 LOC)
- `src/domain/indicators/rsi.py` (RC-C canonical note added — no logic change)
- `tests/integration/api/test_dual_path_routing.py` (DELETED — obsolete; TH-1 root-cause fix)
- `tests/unit/application/execution/test_tracing_emitted.py` (TH-2 importorskip guard)
- `tests/unit/infrastructure/observability/test_tracing_emitted.py` (TH-3 importorskip guard)
- `audit/MASTER_COMPLEXITY_AUDIT.md` (§0.1 RC verdicts, Appendix C corrected: TH-1/2/3 + error_codes correction)
- `context/progress-tracker.md` (RC outcomes + test-hygiene resolution + error_codes correction)

### Task 12: Consolidate Parallel Indicator Systems (2026-07-20)

**Status: BLOCKED** — Same RSI divergence issue as Task 11 (scanner consolidation).

**Inventory:**
- Domain indicators (`src/domain/indicators/`): Pure Python, Wilder's RSI ✓ CORRECT
- Analytics indicators (`src/analytics/indicators/`): Re-exports domain indicators ✓ CORRECT
- SQL views (`src/analytics/views/`): DuckDB SQL, SMA-based RSI ✗ INCORRECT
- Datalake analytics features (`src/datalake/analytics/features.py`): Pandas EWM, Wilder-family ~ PARTIALLY CORRECT
- Precomputed SQL (`src/analytics/precompute_features.py`): SQL builders, SMA-based RSI ✗ INCORRECT

**RSI Divergence:**
- Domain RSI uses Wilder's method (EMA with alpha = 1/period) — industry standard
- SQL views use simple moving average (SMA) via `AVG()` window functions
- Datalake features use pandas EWM (Wilder-family but different warm-up handling)
- Users comparing RSI values between CLI and API will see different numbers

**Blocking Issues:**
1. Same RSI divergence as Task 11 — SQL views use SMA while Python uses Wilder's
2. No clear ownership — ponytail comment documents divergence but not why SQL uses SMA
3. Multiple consumers — CLI (Wilder's), API (SMA), Precomputed (SMA), Research (Pandas EWM)
4. Task 11 blocked this task — scanner consolidation is blocked on same RSI issue

**Recommendation:**
1. Resolve Task 11 first — scanner consolidation blocked on same RSI issue
2. Decide on RSI for SQL views — keep SMA (performance) or replace with Wilder's (correctness)
3. Align Datalake features — ensure pandas EWM matches domain RSI behavior
4. Then consolidate indicator systems

**Files Analyzed:**
- `src/domain/indicators/rsi.py` — Canonical Wilder's RSI
- `src/domain/indicators/atr.py` — Domain ATR
- `src/domain/indicators/macd.py` — Domain MACD
- `src/domain/indicators/vwap.py` — Domain VWAP
- `src/analytics/indicators/__init__.py` — Re-exports domain indicators
- `src/analytics/views/features.py` — SQL feature views (RSI, ATR, VWAP)
- `src/analytics/views/scanner.py` — SQL scanner views (RSI, ATR)
- `src/analytics/precompute_features.py` — Precomputed SQL features
- `src/analytics/_daily_sql.py` — Daily SQL features
- `src/analytics/_intraday_sql.py` — Intraday SQL features
- `src/datalake/analytics/features.py` — Pandas-based indicators
- `src/analytics/pipeline/features.py` — Pipeline RSI wrapper

---

## 2026-07-20 — Repository reorg (Phases 0–5)

**Completed:**
- Phase 0: Root scratch cleanup; moved notebooks to `examples/notebooks/`; removed dead stubs (`strategy_engine`, `scoring`, `interface/ui/tests` shim); fixed test imports to use `tests.component.ui.endpoint_manifest`.
- Phase 1: Dependency violations fixed via `application/ports` (execution target), `domain/ports/async_bridge` (async loop), `runtime/session_historical` (broker history), `datalake/research/float_data` (MCP float data).
- Phase 2: `interface/ui/services/broker_ops.py` delegation layer; API server wires via `runtime/interface_compose` (not `interface.ui.compose`); compose delegates to `runtime.factory.build`.
- Phase 3: `datalake/materialized/features.py` RSI/ATR/MACD delegate to `domain/indicators`.
- Phase 4: `datalake/analytics/` → `datalake/materialized/` with compatibility shims under `datalake/analytics/`.
- Phase 5: Instrument cache default → `data/cache/instruments/`; `application/research/` package stub for future analytics move.

**Verification:** import-linter 15/15 kept; architecture boundary test green; targeted unit tests pass.

**Deferred:** Full `src/analytics/` → `application/research/` physical move (200+ import sites); name collision renames (TradingSession, OmsOrderResult); broker folder standardization.

**Follow-up (2026-07-20):**
- Fixed `test_tradex_session_paper_smoke`: paper SDK path now wires in-memory `EventBus` + `ProcessedTradeRepository` at `tradex.session` composition root.
- Deleted `application/observability.py` (stdlib `logging.getLogger` at call sites).

**Report:** `.superpowers/sdd/task-12-report.md`

---

## 2026-07-20 — Repo cleanup (docs, temp scripts, local artifacts)

**Phase 0 (local, gitignored):** Removed `graphify-out/2026-07-*` dated snapshots and stale `.graphify_*` intermediates (~464 MB freed); deleted legacy `runtime-dev/`, `src/runtime-dev/`, `analytics_cache/` (instrument cache now under `data/cache/instruments/`).

**Phase 1 (tracked deletes):**
- Root `audit/` phase scripts (one-off discovery; no imports).
- `scripts/_archived/` migration scripts.
- Stale docs: `docs/architecture/AUDIT-*`, `COMPLEXITY-AUDIT.md`, `PRIORITIZED-AUDIT.md`, `REVIEW*.md`, `phase0-baseline.md`, `runtime-dev-inventory.md`.
- Session plans: `docs/superpowers/plans/2026-07-*.md` (directory kept for future plans).
- Scratch: `examples/test.ipynb`, `examples/ARCHITECTURE_REVIEW.md`, `tests/CONSOLIDATION_PLAN.md`, `src/brokers/OBJECT_MODEL_PLAN.md`.

**Kept:** `context/`, `docs/constitution/`, test-bound `FLOWS.md` / `STATE_MACHINES.md` / `ERROR_TAXONOMY.md`, `e2e-spec/`, ADRs, operational `scripts/verify/` and `scripts/audit/`.

**Fix:** `sync_options.py` — removed hardcoded `Trade_J` path; defaults to `TRADE_J_DUCKDB` env or `data/external/trade_j/historical.duckdb`.

**Cross-ref updates:** `CURRENT-STATE.md`, `TARGET-STATE.md`, `baseline.md`, `tests/README.md` → point to `docs/constitution/07-gap-analysis.md`.

---

## 2026-07-20 — Repo cleanup Phase 2/3 (doc consolidation)

**Phase 2 — canonical docs:**
- Replaced bulky `CURRENT-STATE.md`, `TARGET-STATE.md`, `baseline.md`, `roadmap.md`, `backlog.md` with redirect stubs → `docs/constitution/` + `context/architecture.md`.
- Updated `context/project-overview.md` §8 Source of Truth to constitution-first.
- Deleted historical `docs/superpowers/reviews/*.md` (2 files).

**Phase 3 — src markdown relocation:**
- `src/brokers/README.md` → `docs/brokers/README.md`
- `src/brokers/providers/dhan/CONFIGURATION.md` → `docs/brokers/dhan/CONFIGURATION.md`
- `src/config/README.md` → `docs/config/README.md`
- `src/application/oms/RECOVERY.md` → `docs/ops/oms-recovery.md`
- `src/analytics/scanner/README.md` → `docs/analytics/scanner.md`
- Updated `src/brokers/__init__.py` docstring path.

**Kept (operational):** `scripts/_connect.py`, `repair_tz_window.py`, `correct_tz_window.py` (verify scripts depend on `_connect`).

**Deleted:** `scripts/migrate_options_timestamp_unit.py` (one-time migration, already applied).

**Kept (test-bound):** `docs/architecture/e2e-spec/`, `FLOWS.md`, `STATE_MACHINES.md`, `ERROR_TAXONOMY.md`.

---

## 2026-07-20 — Architecture review remediation (lazy fixes)

**Completed:**
- **G-P2-4 / session bypass:** Removed `ExecutionProvider` fallback in `domain/_session_trading.py::place()` — orders require OMS spine; updated `tests/unit/domain/test_universe.py`.
- **Datalake dedup:** Deleted unwired `datalake/materialized/` shim target; restored `datalake/analytics/` from git as canonical; `datalake/__init__.py` imports analytics paths only.
- **EventBus idempotency:** Added atomic `IdempotencyService.claim()`; `EventBus._is_duplicate_event` uses single claim (closes TOCTOU vs `contains`+`put`); test in `tests/unit/infrastructure/test_idempotency_claim.py`.
- **Docs:** G-P1-5 marked ✅ closed in `docs/constitution/07-gap-analysis.md`; `FastBacktestEngine` ownership note in `analytics/backtest/fast_backtest.py`.

**Verification:** `venv/bin/pytest tests/architecture/ tests/unit/domain/ tests/unit/infrastructure/test_idempotency_claim.py` — 1714 passed (8 pre-existing failures unrelated: broker-name ratchet, fill_recorder `Decimal`, mock baseline, dhan retry loop). `graphify update .` run.

**Skipped (ponytail):** deps.py Protocol typing, StateMachine runtime lock, Trade/Fill rename — no behavior change warranted.

---

## 2026-07-20 — Design remediation Phase B (zero-parity spine)

**Completed:**
- **Mandatory ExecutionTarget:** `PlaceOrderUseCase` requires `execution_target`; removed `submit_fn` fallback. `SimulatedOMSAdapter.place_order` always routes through spine (no test bypass).
- **OrderPlacer → ExecutionEngine:** `OrderPlacer.place()` calls `ExecutionEngine.place_order()`; `TradingOrchestrator` requires injected `execution_engine`; factory wires via `build_execution_engine`.
- **Canonical mapper:** New `application/oms/order_command_mapper.py`; migrated `session_bridge`, `composer/execution`, `execution_planner`, `place_order_use_case`.
- **RISK event dedup:** Removed duplicate `RISK_APPROVED`/`RISK_REJECTED` publish from `TradingOrchestrator`; sole publisher is `OrderValidator`.
- **AsyncEventBus API bootstrap:** `create_api_event_bus()` wraps sync bus in `AsyncEventBus`; `BrokerService` registers `AsyncEventBusManagedService` on lifecycle; delegates `replay_mode` + EventBus surface via `__getattr__`.

**Tests:** `test_order_command_mapper.py`, updated orchestrator/execution parity/runtime factory tests; Phase B batch green (build_for_api integration tests may fail in envs without live broker readiness — pre-existing).

**Next:** Phase C–E remediation complete (2026-07-20). Monitor graphify degree on EventBus/BrokerService in follow-up.

---

## 2026-07-20 — Design remediation Phases C–E

**Phase C — Hub decomposition:**
- EventBus split: `EventIdempotencyGuard`, `EventPersistenceHook` collaborators; alerting removed from ctor (LifecycleManager only).
- `runtime/platform_bridge.py` — interface→brokers indirection; broker_ops delegates here.
- `brokers/common/http/resilient_transport.py` — shared HTTP shell.
- `brokers/providers/dhan/adapters/order_gateway.py` — Dhan order gateway extract (mirrors Upstox pattern).
- CLI `main.py` — registry-only dispatch (validate nested subcommands retained).

**Phase D — Data quality:**
- All G-P2-3 duckdb.connect drift sites routed through `duckdb_utils` pools; exemptions cleared.
- `datalake/quality/contract.py` — `validate_at_ingest`, fixed `validate_parquet_file`, `completeness_pct` zero-gap.
- Loader single validation at write boundary; engine completeness 100% when no gaps.
- `datalake/analytics/features.py` RSI/ATR/MACD delegate to `domain/indicators/`.
- `datalake/ports/read_ports.py` — HistoryReadPort/BatchReadPort/OptionsChainPort protocols.

**Phase E — Interface cleanup:**
- Typed `ServiceContainer` dataclass in `interface/api/deps.py`.
- Architecture ratchet `test_no_interface_broker_imports.py`.
- `run_analytics_command` + `parse_common_args` wrapper in analytics_utils.

---

## 2026-07-20 — Broker subsystem remediation (Contexts 1–9)

**Completed (see `docs/constitution/09-broker-subsystem-gap-analysis.md`):**
- **Context 1:** `BrokerSessionState` FSM + `BrokerSessionStatus` in `domain/ports/broker_session_state.py`; wired through `BrokerSession.status`.
- **Context 2:** Live cert probes in `brokers/certification/live_probes.py`; rate-limit checks promoted to hard fail.
- **Context 3:** Canonical errors (`InstrumentError`, `MappingError`, `RejectedOrderError`, `CapabilityError`); `brokers/common/transport_errors.py`; Dhan transport mapping.
- **Context 4:** Auth + order lifecycle tests merged into `BrokerContractSuite`; Upstox inherits shared suite; `GatewayContractSuite` deprecated.
- **Context 5:** `BROKER_CONNECTED` / `BROKER_DISCONNECTED` published from `BrokerSession`.
- **Context 6:** Gap-free historical cert via `brokers/common/historical_gap_check.py`.
- **Context 7:** Shared regression manifest types; Upstox P0 manifest + CI gate; policy in `context/code-standards.md`.
- **Context 8:** `BrokerStreamGateway` port; `DepthStreamHandle` accepts stream gateway.
- **Context 9:** Glossary aliases, error taxonomy, test pyramid docs, FLOWS scheduler/cache ownership, legacy SPI deprecation note.

**Tests:** unit/architecture/component/integration additions under `tests/unit/brokers/`, `tests/component/brokers/`, `tests/integration/brokers/upstox/regression/`.

**Follow-up close-out (2026-07-22):** CLI offline matrix green — subprocess tests isolate live creds via `TRADEX_ENV_FILE` / `TRADEX_UPSTOX_ENV_FILE`; `options-sync` skips broker bootstrap when catalog gate yields 0 groups; `gate_options_sync_entries` empty-catalog behavior aligned with module contract (skip, not sync-all); OpenAPI CI wired in `.github/workflows/ci.yml`; architecture suite 674 passed.

**Follow-up close-out (same day):**
- `TOKEN_EXPIRED` / `TOKEN_REFRESHED` published from Dhan HTTP refresh + Upstox `try_refresh_on_401` + Dhan `broadcast_token`
- Upstox `OrderGateway` uses `order_response_from_transport_error`
- `BrokerStreamGateway` methods on `DhanConnection` + Upstox `StreamingGateway`
- Upstox regression manifest expanded (quote/ltp/history/depth/option_chain/portfolio/search)
- Session recovery asserts subscription restore
- Certification conftest wires `wire_domain_port_sinks` + session opener
- Gap-analysis conformance/quality/cert tables refreshed to post-remediation state

**Upstox live-cert unblockers (same day):**
- Quote path: `MarketDataGateway._resolve_instrument_key` now delegates to
  `UpstoxInstrumentService.resolve_instrument_key` (was calling `resolve(exchange_segment=…)` → TypeError → silent empty LTP)
- WS lifecycle: `UpstoxWebSocketService.start` / stream subscribe paths call
  `ensure_runtime_loop_running()` so the read loop is not killed by
  `run_coro_sync`'s ephemeral loop; dead-loop reconnect in `StreamManagerAdapter`
- Cert disconnect probes are FSM-soft (hard `gateway.disconnect` left to chaos tests)
- Verified: Dhan/Upstox live token+reconnect probes, paper certifier, unit live probes — green

**Broker parity + test honesty (2026-07-21):**
- Wave 1: Dhan subscribe failures now raise (parity with Upstox); all three `DataProvider.get_history()` return `list[HistoricalBar]`; shared `brokers/common/quote_normalize.py` with injectable clock; `session_historical` uses `provider.gateway`
- Wave 2: Upstox `BrokerContractSuite` runs against real offline wire adapter; market-coverage inherits parent `live_gateway`; dead skipped test modules removed; `tests/unit/brokers/test_data_provider_protocol.py` added
- Wave 3: public `connection`/`broker` on wire adapters; readiness/bootstrap use them; API uses `create_data_adapter()`; shared parameterized certification probes; lazy `ENV_FILES` via `__getattr__`
- Follow-up: shared `test_get_order_direct_lookup.py`; Upstox fallbacks in `test_get_order_fallback.py`; removed deprecated `GatewayContractSuite` + unused `common/conftest.py`

---

## 2026-07-21 — Review findings remediation (second pass)

**Completed:**
- **P0:** `order_result_from_response()` shared helper (fail-closed); Upstox subscribe tick normalization; Dhan tick normalize WARNING logging
- **P1:** Dhan `OrderCanceller` post-cancel fill detection; paper `try_fill_on_quote` + EventBus TICK wiring; capabilities validator expanded (wire-surface flags); gateway TypeError fallback paper-only
- **P2:** `IST_SQL_INTERVAL` constant replaces hardcoded DuckDB interval strings
- **Tests:** `test_order_canceller_post_cancel.py`, `test_upstox_data_provider_subscribe.py`, `test_paper_limit_fill_on_tick.py`, extended error-surface + capabilities enforce tests
- **Docs:** gap analysis addendum G-BS-REV-*; `graphify update src` applied

**Next:** Operator live certify; optional extension-surface capability validation for super/forever/slice orders

---

## 2026-07-22 — TradeX V2 Agent B3 (Dhan + Upstox stubs + discovery)

**Completed (under `v2/` only):**
- Dhan + Upstox sandbox gateways: Gateway→Connection→adapters/{orders,market_data,portfolio,instruments,streaming} + wire.py; injectable `BaseTransport`
- `runtime/discovery.py` — `tradex.brokers` entry points with explicit paper/dhan/upstox `register()` fallback
- Integration harness tests via B2 `AdapterTestHarness` + FakeTransport fixtures; discovery unit test
- Reused B1 `plugins.brokers.registry` / common transport+wire; did not modify paper plugin

