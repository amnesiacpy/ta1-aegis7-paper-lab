# TA-1 AEGIS-7 Public Paper Deployment — Build Report

## Prepared

- FastAPI application based on the supplied paper-mode skeleton.
- Render Blueprint using Docker, paid `starter` plan, and a 1 GB persistent disk mounted at `/data`.
- Public API limited to GET/read-only routes; POST execution and operator-control routes return 403.
- Explicit mode endpoint: `PAPER_SIMULATED` / `simulated=true` / `venue=PAPER_SIMULATED` / `read_only=true`.
- SHA-256 hash-chained append-only audit ledger plus independent verifier.
- Startup chain verification and kill-switch restoration from durable audit events.
- Kraken public Spot data only; no private API, keys, UAT, or live orders.

## Validation performed locally

See the accompanying build output from the current preparation run. Deployment itself has not been performed: no GitHub repository was supplied/created and no Render account connection/deployment was authorized. A public URL is therefore not available yet.

## Known limitations

Paper positions, equity, and rolling price samples are in-memory and reset on restart; the persistent disk preserves the audit chain and kill-switch state only. The strategy is illustrative, not validated alpha. The public API is read-only.
