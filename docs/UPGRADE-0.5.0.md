# TA-1 AEGIS-7 integrated upgrade 0.5.0

## Delivered

- Preserved the deterministic execution engine, PaperVenue/SimVenue, replay,
  risk gates, audit chain and recovery state machine.
- Added posterior win-rate estimation, cost-adjusted expected edge, conservative
  fractional Kelly sizing and pairwise covariance shrinkage.
- Added a constrained long-only mean-variance research allocator with per-asset
  Kelly caps, gross exposure cap and volatility caps.
- Added a Kraken Spot public ticker reader and explicit Spot/Futures endpoint
  registry, keeping the Futures REST/history/charts/WebSocket origins separate.
- Added a Kraken order-gateway boundary that refuses every order submission.
- Preserved static stage, spot-only posture, leverage 1.0, no credential loading,
  and no live order path.

## Verification

- 191 tests passed in the current build environment.
- `python -m ta1 doctor`: `ok=true`, `live_trading_allowed=false`,
  `derivatives_enabled=false`, `network_used=false`.
- `python -m ta1 --version`: `0.5.0`.
- Python bytecode compilation passed.
- No Kraken API request was made as part of this verification.

## Not delivered / not claimed

- No private Kraken authentication/signing or authenticated account endpoints.
- No order submit/cancel/replace, order preview, fill reconciliation or live
  venue validation.
- No evidence of natural strategy entries, profitable edge, a $1,500/day
  return, or suitability of any capital amount.
- No proof that Futures derivatives are suitable or enabled.

## Next evidence gates

1. Historical point-in-time data and walk-forward/out-of-sample evaluation.
2. Paper/live-shadow sessions with natural entry candidates and timestamp checks.
3. Independent fees, funding, spread, slippage, queue and market-impact calibration.
4. Kraken Spot sandbox/demo contract verification and order lifecycle reconciliation.
5. Restart recovery, external audit anchoring, alerts, kill-switch and incident drills.
6. Independent security, operational and legal review plus explicit human limits.

The v0.5.0 allocator is a research proposal generator. Its output must be
validated against the existing risk gates and cannot authorize execution.
