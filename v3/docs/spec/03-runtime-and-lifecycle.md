# Runtime and Lifecycle

## 1. Goal

Define the runtime lifecycle for v3 sessions and components.

This lifecycle must match the implementation currently used by the v3 runtime bootstrap sequence in ``v3/src/tradex_v3/runtime/startup.py`` and the broker gateway behavior in the Dhan/Upstox adapters.

## 2. Lifecycle states

```text
NEW
  -> CONFIGURED
  -> INITIALIZED
  -> STARTED
  -> READY
  -> RUNNING
  -> STOPPING
  -> STOPPED
  -> FAILED
```

## 3. Session responsibilities

The session owns:
- configuration
- provider selection
- service composition
- startup and shutdown
- health monitoring
- runtime mode selection (live / paper / replay)

## 4. Boot sequence

The actual runtime sequence already behaves as follows:

```text
load config
resolve provider and mode
bind risk model
ensure broker adapter exists for LIVE mode
connect broker adapter
authenticate (private _authenticate when available, else public authenticate)
load instrument master if available
initialize runtime lifecycle
start runtime components
freeze environment
mark ready
```

This is not just a conceptual sequence; it is the real boot path in ``v3/src/tradex_v3/runtime/startup.py``.

## 5. Startup safety rules

- live mode requires broker adapter and successful auth
- live order execution remains disabled unless explicitly enabled
- critical startup failures must be fatal
- optional warmup tasks may continue with warnings
- the runtime will abort if risk is not bound
- the runtime will abort if environment is already frozen
- instrument loading failures are logged and allowed to continue after auth, because a warmup failure is not treated as a catastrophic startup blocker

This matches the current boot behavior in startup.py and holds the same safety posture for the v3 runtime.

## 6. Ownership rules

- A broker may expose a broker-owned position projection, but the execution engine must not apply the same filled order twice when both layers share one cache.
- If broker and engine use different caches, both projections are intentional separate views and must be reconciled explicitly; the runtime bootstrap uses one shared authoritative cache.
- Provider POST reads that are safe to replay after token rejection must be explicitly marked; order mutations are never inferred safe from cache settings.

## 7. Shutdown rules

- stop event streams before disconnecting the broker
- stop execution loop before teardown
- flush local state if required
- disconnect broker cleanly
- emit lifecycle metrics

## 8. Health model

Runtime health should expose:
- connected status
- authenticated status
- stream status
- rate limit status
- last auth or network errors
- last successful refresh time

## 9. Acceptance criteria

- each runtime component has clear lifecycle transitions
- startup and shutdown are deterministic
- critical failures are not silently ignored
- services can be started and stopped independently in tests
