# AEGIS-7 Kraken U.S. Futures API and UAT Scope Gate v1.0

**Date:** 2026-12-27  
**Status:** Proposed integration scope; no authenticated UAT or live order authority  
**Applies to:** AEGIS-7 v0.5.2 source at `8c3763a` and the v1.2 research/readiness plan

## Decision

The user's current venue request is Kraken Futures for a U.S.-based account. Treat the
intended target as **Kraken Derivatives US**, while confirming the exact product with
Kraken. AEGIS-7 must not treat the existing international Kraken Derivatives API or its
demo host as the U.S. product's API.

The current source is not ready for Kraken U.S. Futures order testing. Continue offline
and simulated work. Do not add an order adapter against guessed endpoints, create or
use account credentials, or enable real order calls until Kraken confirms the exact API,
account eligibility, UAT environment and contract semantics in writing.

## Evidence from the current source

At canonical v0.5.2 commit `8c3763a`:

- `ta1/kraken_futures.py` defines the international Futures REST hosts
  `futures.kraken.com` and `demo-futures.kraken.com`. Its `KrakenFuturesDemoReadClient`
  is read-only and explicitly rejects the production host.
- `ta1/kraken_private.py` supports Spot private reads and `AddOrder(validate=true)`;
  submit, cancel and amend methods raise `LiveTradingDisabled`.
- No Kraken implementation of the engine's `Venue` interface exists.
- `ta1/config.py` requires `venue == "coinbase-advanced"`; changing this to Kraken
  would not create a compatible venue adapter.
- Futures order lifecycle, U.S. product mapping, margin/liquidation handling, funding,
  authenticated execution stream and restart reconciliation are not implemented.

These are boundaries of the source, not completed UAT evidence. Local signing tests do
not prove endpoint compatibility or account access.

## Provider facts to keep distinct

Kraken's current eligibility page describes Kraken Derivatives US as a U.S.-only
product provided by NinjaTrader Clearing, LLC d/b/a Kraken Derivatives US. It requires
a verified Kraken account, with product access subject to eligibility. The U.S. product
is distinct from Kraken Derivatives for non-U.S. clients.

Kraken's U.S. perpetual futures support page identifies Bitnomial-listed crypto
perpetuals, USD collateral, funding payments and liquidation mechanics. It does not
specify an API endpoint or retail API access path. The user's crypto automation goal
suggests U.S. perpetual futures, but that product choice still needs provider
confirmation.

Kraken's Derivatives API introduction documents REST/WebSocket endpoints and says UAT
is available on request. The separate API-testing support article says the former
`demo-futures.kraken.com` environment was decommissioned and qualified-client UAT
requires onboarding, while later paragraphs on that same page still describe a public
demo. This is not enough to map the old host to the user's U.S. product. Obtain a
current, product-specific answer from the specialist before using any test host.

NinjaTrader's public TradeAPI material describes partner-facing brokerage APIs and a
sandbox. That does not establish that a personal Kraken retail account can use that
API. Kraken/NinjaTrader must confirm the actual account/API route.

Official references:

- [Kraken Derivatives eligibility requirements](https://support.kraken.com/articles/360023786632-kraken-derivatives-eligibility)
- [U.S. perpetual futures on Kraken Pro](https://support.kraken.com/articles/us-perpetual-futures)
- [Kraken Derivatives API introduction](https://docs.kraken.com/exchange/guides/futures/introduction)
- [Kraken Futures API testing environment](https://support.kraken.com/articles/360024809011-api-testing-environment-derivatives)
- [NinjaTrader Connect TradeAPI](https://connect.ninjatrader.com/futures-trading-api/)

## Required specialist answers before adapter implementation

Record an answer for each item, with the responding provider/team and date:

1. Exact product: Kraken Derivatives US crypto perpetuals, CME-listed futures, or
   another product; exact contract symbols and account entity.
2. Whether the user's account type and jurisdiction can use programmatic order
   submission for that exact product, and under which terms/approvals.
3. Current API documentation and authoritative base URLs for public data, private
   reads, orders and WebSocket execution events.
4. Isolated UAT/sandbox availability, provisioned test host, credentials/key
   permissions, IP allowlisting, rate limits and supported order lifecycle.
5. Contract multiplier, tick/lot sizes, session/maintenance rules, fees, funding,
   margin, liquidation and negative-balance treatment.
6. Required data subscription and how provider-side account/order/fill state is
   queried after disconnects or an ambiguous submit.

Until these answers are recorded, the adapter target is `UNVERIFIED`; no code may
resolve a missing host or account mode by falling back to a production URL.

## Promotion gates

| Gate | Required evidence | State |
|---|---|---|
| U0 Product/API identity | Written exact product, account type and official API contract | BLOCKED: specialist answer pending |
| U1 UAT isolation | Provider-confirmed sandbox host and test-only credentials/permissions | BLOCKED |
| U2 Offline adapter contract | Fake-transport tests for every request, response, reject and timeout path | Not started |
| U3 Provider UAT lifecycle | Rejections, partial fills, cancel/replace, unknown submit, restart reconcile, stops, limits and kill switch | BLOCKED on U1 |
| U4 Risk model | Product-specific margin, liquidation, funding, fees and stress model independently reviewed | Not started |
| U5 Research evidence | Sealed OOS protocol, realistic costs, reproducible positive evidence and sufficient natural paper fills | NO-GO: edge unestablished; prior shadow had 0 entries and 0 fills |
| U6 Operations/security | Key custody, least privilege, external audit anchor, alert/restore drills and independent reviews | Not started |
| U7 Human decision | Exact commit/config/limits, signed approval, capital cap, expiry and revocation | Not authorized |

Passing one gate never advances the next automatically. A successful international
demo run would not satisfy U3 for Kraken Derivatives US.

## Immediate independent work

While the provider queue is open, continue only venue-independent work: deterministic
offline tests, time/sequence validation, cost and risk modeling, audit recovery, sealed
holdout controls, and paper observation. A local, unmerged v0.5.2 readiness branch now
rejects non-finite or malformed evidence before it can report eligibility. These
activities do not establish a profitable edge.

The existing 50% retain / 50% reinvest preference remains a future accounting policy
only. It must not create transfers, increase the risk cap, or imply a return target.

**Live-money status remains NO-GO.** This gate does not authorize funding, API key
creation, real orders or a deployment that can reach a production order endpoint.
