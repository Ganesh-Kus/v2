# Flows

## 1. Boot flow

```mermaid
flowchart TD
    A[Load config] --> B[Resolve broker mode]
    B --> C[Build Session]
    C --> D[Instantiate services]
    D --> E[Connect broker adapter]
    E --> F[Authenticate]
    F --> G[Warm instrument registry]
    G --> H[Runtime ready]
```

## 2. Market quote flow

```mermaid
sequenceDiagram
    participant Strategy
    participant MarketService
    participant BrokerAdapter
    participant Provider

    Strategy->>MarketService: quote(instrument)
    MarketService->>BrokerAdapter: fetch quote
    BrokerAdapter->>Provider: REST/WS call
    Provider-->>BrokerAdapter: raw payload
    BrokerAdapter-->>MarketService: Quote domain object
    MarketService-->>Strategy: Quote
```

## 3. Order placement flow

```mermaid
sequenceDiagram
    participant Strategy
    participant TradeService
    participant RiskService
    participant BrokerAdapter
    participant Provider

    Strategy->>TradeService: place_order(request)
    TradeService->>RiskService: validate
    RiskService-->>TradeService: approved
    TradeService->>TradeService: assign correlation id
    TradeService->>BrokerAdapter: place order
    BrokerAdapter->>Provider: broker order call
    Provider-->>BrokerAdapter: order ack
    BrokerAdapter-->>TradeService: OrderReceipt
    TradeService-->>Strategy: OrderReceipt
```

## 4. Streaming data flow

```mermaid
flowchart LR
    A[Provider WS] --> B[Adapter stream handler]
    B --> C[normalize events]
    C --> D[Domain quote/bar/order events]
    D --> E[Event bus]
    E --> F[Strategy / Execution engine]
```

## 5. Scanner flow

```mermaid
sequenceDiagram
    participant User
    participant ScannerService
    participant MarketService
    participant FilterLogic
    participant ResultModel

    User->>ScannerService: run(scanner)
    ScannerService->>MarketService: fetch universe
    MarketService-->>ScannerService: instruments / quotes
    ScannerService->>FilterLogic: evaluate conditions
    FilterLogic-->>ScannerService: candidate list
    ScannerService->>ResultModel: create Ranked results
    ScannerService-->>User: list[ScannerResult]
```

## 6. Replay flow

```mermaid
flowchart TD
    A[Historical data source] --> B[Replay engine]
    B --> C[Domain event stream]
    C --> D[Execution engine]
    D --> E[Strategy logic]
    E --> F[Backtest metrics]
```

## 7. Error and retry flow

```mermaid
flowchart TD
    A[Broker call] --> B{Success?}
    B -- no --> C{Retryable?}
    C -- yes --> D[Retry policy]
    D --> E{Limit reached?}
    E -- yes --> F[Raise domain error]
    E -- no --> A
    C -- no --> F
    B -- yes --> G[Return domain object]
```

## 8. Operational safety flow

```mermaid
flowchart TD
    A[Order request] --> B[Risk check]
    B --> C{Kill switch active?}
    C -- yes --> D[Reject order]
    C -- no --> E[Continue]
    E --> F[Authentication / token valid?]
    F -- no --> G[Refresh token]
    G --> H[Proceed]
    F -- yes --> H
```

## 9. Lifecycle flow

```text
Init
  -> configure
  -> build services
  -> connect broker
  -> authenticate
  -> load instruments
  -> start streaming
  -> start execution loop
  -> ready

Stop
  -> stop streams
  -> stop execution
  -> flush state
  -> disconnect broker
  -> shutdown
```
