# Architecture

## Design goal

TA-1 AEGIS‑7 is a deterministic, credential-free research core for studying
market-making style execution under explicit risk and data-quality rules. The
public package is derived from the private TA-1 v4.1 codebase; exchange-private
components and proprietary weights are intentionally absent.

## Component flow

```text
public market events / synthetic fixtures
        │
        ▼
order book + market-data quality + features
        │
        ▼
deterministic signal/policy logic (outside public core)
        │
        ▼
risk gates + sizing ──► ExecutionEngine ──► Venue (SimVenue / PaperVenue)
        │                     │
        │                     ├── order lifecycle, stops, emergency close
        │                     ├── checkpoint / recovery contracts
        │                     └── hash-chained audit events
        ▼
research results + replay summaries (not profit guarantees)
```

## Core invariants

1. **Risk and data quality precede execution.**
2. **Submitted intents and observed outcomes are distinct.** An ambiguous
   submission is neither treated as canceled nor silently retried.
3. **Simulation is deterministic.** Paper/replay behavior uses controlled
   clocks and event fixtures.
4. **Calibration cannot mutate risk caps.** It adjusts research parameters
   only, through explicit dry-run/commit stages.
5. **Recovery reconciles venue state.** Unresolved `UNKNOWN` orders block
   resumption rather than guessing.
6. **Audit evidence is structured.** The chain detects many local edits; it is
   not advertised as tamper-proof against complete-history rewriting.

## Module responsibilities

- `book.py`, `marketdata.py`, `features.py`: order-book state, data quality,
  toxicity/volatility/flow features.
- `gates.py`, `state.py`, `sizing.py`: risk decisions and portfolio/exposure
  state.
- `engine.py`, `venue.py`, `models.py`: state machine, stop handling,
  simulated venue contract.
- `paper.py`, `replay.py`, `nearmiss.py`, `stress.py`: research simulators.
- `calibration.py`, `buckets.py`, `config.py`: bounded research calibration.
- `audit.py`, `recovery.py`: evidence chain and restart reconciliation.
- `ws_feed.py`, `ratelimit.py`, `operator.py`: optional plumbing inherited from
  the research core. Public QC does not perform live network calls.

## Trust boundary

The public package trusts the local operator to run it in a research
environment. It does not protect against a malicious local user, compromised
Python interpreter, modified installed dependencies, or falsified input data.
It does not interact with exchanges or hold funds.
