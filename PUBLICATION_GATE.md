# Publication Gate — TA-1 AEGIS-7 v0.5.2

| Field | Value |
| --- | --- |
| Checked | 2026-12-27 UTC |
| Source release | v0.5.2, public `render-v0.5.2` branch at `8c3763a` |
| Readiness work | `readiness/linear-production-path`, evidence-gate hardening commit `29bb3e1` |
| Decision | Public research/paper scope only; **live-money NO-GO** |

The earlier v0.4.3 publication approval was specific to that release. This file records the
current v0.5.2 publication scope and does not authorize exchange order placement, funding,
or production credentials.

## Public scope

- Deterministic local research, paper execution, replay, risk calculations, and the
  `ta1.audit` hash-chain format.
- Kraken Spot authenticated reads and `AddOrder(validate=true)` validation only.
- International Kraken Futures demo-only reads. This is not a KDUS U.S. futures adapter.
- A public Render viewer that reports paper mode and public market data. It has no exchange
  credentials and does not submit orders.
- Synthetic demo configuration and fixtures only; no private strategy weights or user
  account balances.

## Release checks

- The original integrated v0.5.2 bundle passed 211 tests with its declared Python 3.12,
  pytest 9.2.0, and websockets 17.4 pins.
- The current readiness branch passed 238 tests on CPython 3.12.10, pytest 9.2.0, and
  websockets 17.4. The hardening change makes malformed or non-finite evidence fail closed.
- `python -m ta1 doctor`, the offline synthetic demo, standalone audit verification, and
  compilation passed on the readiness branch.
- Current deployment facts are recorded in
  [`docs/LIVE-READINESS-STATUS.md`](docs/LIVE-READINESS-STATUS.md). The deployed services
  are simulated and read-only, on Free with no persistent disk; `render.yaml`'s Starter and
  disk settings are not currently applied.
- The public documentation contains no API secret or private account balance. Credentials
  must never be committed, pasted into chat, or placed on the public viewer.

## Unmet live gates

- No reproducible, cost-inclusive positive out-of-sample edge is established.
- The historical shadow had 177 decisions, zero entries, and zero fills.
- Kraken publishes US Perps FIX/SBE API and UAT specifications, but this account's
  selected crypto-contract UAT availability, entitlement, onboarding credentials/CompIDs,
  FCM arrangement, and production-engine route are unverified. No adapter or UAT
  certification exists.
- No provider-specific order lifecycle, margin/funding/liquidation model, reconciliation,
  kill-switch drill, or independent live-service review is complete.
- No separate human live authorization with a private absolute cap, expiry, and revocation
  conditions exists.

The readiness branch is not a live-trading release. Any future execution release requires
the product-specific provider gate, all research and operational evidence, a separately
reviewed private deployment, and an explicit human release decision. No test result or
model output guarantees financial gains.
