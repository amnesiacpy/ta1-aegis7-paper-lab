# Bundled Synthetic Offline Replay Fixture

`offline-events.jsonl` contains five hand-written synthetic market events:
two books, two trades, and one candle for `BTC-USD`. It is public test data,
not captured market data, not a real trading record, and not evidence of an edge.

From the repository root:

```bash
python -m ta1 replay examples/offline-events.jsonl --output new-replay-summary.json
```

Expected replay facts: five events processed, event types
`{"book": 2, "trade": 2, "candle": 1}`, zero errors, zero fills when no strategy
callback is supplied, and deterministic summary output. Output creation is
exclusive; choose a new filename each run.

The fixture intentionally exercises data handling only. The separate `demo`
command exercises simulated entry/stop handling and writes a hash-chained audit.
