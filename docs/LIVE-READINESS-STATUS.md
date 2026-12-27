# v0.5.2 Live-readiness status

**Decision: NO-GO for live trading.** This is an engineering-hardening release, not
a live trading approval.

## Implemented in this release

- Kraken Spot REST HMAC-SHA512 signing and strictly increasing per-process nonce.
- Least-capability private read methods: balances, trade balance, open/closed orders,
  query orders, trade history and trade query.
- Kraken Spot `AddOrder(validate=true)` validation only. This validates request
  parameters without submitting an order.
- Kraken Futures v3 Authent signing and demo-host-only read methods for accounts,
  open orders and open positions.
- Production Futures base URL is rejected by the demo client.
- Time-aligned covariance, moving-block bootstrap mean-return interval, tail risk,
  drawdown and scenario stress calculations.
- Evidence-gated allocation authority that defaults to NO-GO.
- Volatility sizing no longer has a minimum 50% multiplier; missing volatility returns
  zero size.

## Still open / cannot be closed by code-only work

1. **Kraken Spot venue adapter:** the execution engine's `Venue` interface is not
   implemented by a Kraken adapter. Current `RiskConfig` still hard-requires
   `coinbase-advanced`; do not change it to Kraken and assume compatibility.
2. **Actual order lifecycle:** no live `AddOrder`, `CancelOrder`, `AmendOrder`,
   cancel-all, or authenticated WebSocket execution stream is enabled. These need
   demo/UAT contract tests, idempotency and unknown-submission handling.
3. **Futures:** only demo read endpoints and signing are present. No Futures order
   lifecycle, margin/liquidation protection, funding accounting, or derivative
   risk validation is implemented. Keep derivatives disabled.
4. **Strategy evidence:** no verified positive out-of-sample net expectancy,
   positive block-bootstrap lower bound, robust worst-regime expectancy, or
   sufficiently large natural fill sample has been supplied. The prior result
   remains negative OOS expectancy and zero natural fills in the 177-decision
   shadow run.
5. **Risk policy:** thresholds in `EvidencePolicy` are conservative engineering
   defaults, not universal statistical guarantees. They require review and tuning
   against the actual mandate, venue fees and measured return distributions.
6. **Operational drills:** external anchor, kill-switch, alert delivery, restart
   reconciliation and crash-with-open-position scenarios must be exercised on a
   venue demo account.
7. **Independent review:** security, operational, jurisdictional, tax and legal
   review remain human responsibilities.

## Required Kraken key permissions for next test stage

Use separate keys and separate secret scopes. For read-only account monitoring,
enable only Query Funds, Query Open Orders & Trades, and Query Closed Orders &
Trades. For `AddOrder(validate=true)`, Kraken documents that Create & Modify Orders
permission is required; this key must remain isolated and must not be used for
real submission. Do not grant withdrawal permissions.

## Test policy

Unit tests validate local signing calculations and fail-closed boundaries only.
They do not prove that credentials work, that Kraken accepts every endpoint
parameter, or that the venue contract is correct. Before any live consideration,
run against the official Spot UAT/demo environment provisioned by Kraken and the
Futures demo environment, then obtain independent review and a separate explicit
human authorization record.

Official references:
- https://docs.kraken.com/exchange/guides/rest/api-keys
- https://support.kraken.com/articles/360029054811-what-is-the-authentication-algorithm-for-private-endpoints-
- https://docs.kraken.com/exchange/guides/futures/rest
- https://support.kraken.com/ca/articles/360024809011-api-testing-environment-derivatives
- https://docs.kraken.com/exchange/guides/general/order-lifecycle
