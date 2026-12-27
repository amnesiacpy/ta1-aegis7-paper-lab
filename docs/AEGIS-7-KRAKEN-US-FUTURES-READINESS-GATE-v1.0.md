# Kraken Derivatives US Crypto Perpetuals: API and UAT Gate

| Field | Value |
| --- | --- |
| Version | 1.0 |
| Checked | 2026-12-27 UTC |
| Target | Bitnomial-listed crypto perpetual futures offered through Kraken Derivatives US (KDUS) |
| Decision | US Perps API and UAT specs are public; crypto-contract rollout, account entitlement, onboarding, and production-engine route are unverified; **no live order authority** |

## Scope

This gate is the current product-specific overlay to the general AEGIS-7 research
specification. The current requested market is U.S. crypto perpetual futures. Earlier
Spot-only pilot language in v1.0/v1.2 of the general specification is a historical
proposal and does not define the current target.

Kraken's support page describes 16 Bitnomial-listed U.S. crypto perpetual contracts, USD
collateral, funding payments, and liquidation risk. Kraken Developers now publishes a
US Perps API specification: FIX 4.4 for order entry and execution reports, SBE for market
data, FIX drop copy, and a public REST Instrument Definitions endpoint. The U.S. API is
not the international Futures REST/WebSocket API already present in v0.5.2. Kraken's
eligibility page says KDUS is available only to U.S. clients. User-facing access to US
Perps does not establish FIX/SBE API entitlement, which the technical onboarding guide
describes at the firm/account-manager/FCM level.

## Source boundary

At the v0.5.2 package commit `8c3763a`:

- `ta1/kraken_futures.py` implements authentication and read-only calls against the
  international Kraken Futures REST API/demo host. It is not a KDUS adapter.
- `ta1/kraken_private.py` implements Kraken Spot private reads and `AddOrder(validate=true)`;
  actual submission, cancel, and amend methods are disabled.
- The execution engine has no Kraken `Venue` adapter. `ta1/config.py` requires
  `coinbase-advanced`; changing that value alone would not add a compatible adapter.
- U.S. perpetual contract mapping, futures order lifecycle, margin/funding/liquidation
  controls, authenticated execution events, and provider-state reconciliation are absent.
- No US Perps FIX/SBE client or contract metadata integration is present in this repository.

The local readiness commit `29bb3e1` hardens the evidence gate only. It does not add
exchange connectivity or order capability.

## Provider facts and limits

Kraken's US Perps documentation describes a new matching-engine migration. It says current
production continues on the legacy Bitnomial engine until cutover, while the new engine has
separate UAT and production endpoints. The migration guide says equity perps move first and
crypto perps follow about a month later, but it gives no exact crypto cutover date. The
public connectivity guide lists UAT ports 4010
(FIX order entry), 4011 (FIX drop copy), 4500 (SBE incremental feed), and 4501 (SBE
snapshots) for the supported network routes. It also says entitlement is confirmed with
the account manager and FCM, UAT credentials and CompIDs are issued during onboarding, and
the account manager confirms which endpoints are enabled for a firm. The published docs do
not establish the account's entitlement, assigned route, FCM/clearing arrangement, whether
the selected crypto contracts are available in UAT, or a cutover date for the account.

| US Perps UAT service | Colocation or Beeks | AWS London |
| --- | --- | --- |
| FIX order entry | `colo-london.vip-fix.uat.kraken.com:4010` | `eu-west-2-1.vip-fix.uat.kraken.com:4010` |
| FIX drop copy | `colo-london.vip-fix.uat.kraken.com:4011` | `eu-west-2-1.vip-fix.uat.kraken.com:4011` |
| SBE incremental feed | `colo-london.vip-sbe.uat.kraken.com:4500` | `eu-west-2-1.vip-sbe.uat.kraken.com:4500` |
| SBE snapshots | `colo-london.vip-sbe.uat.kraken.com:4501` | `eu-west-2-1.vip-sbe.uat.kraken.com:4501` |

AWS London requires source-IP allowlisting. Kraken's published guide says the account
manager confirms which endpoint set is enabled and issues UAT credentials and CompIDs only
after onboarding. Production uses the corresponding hostnames without `.uat` after the
provider's cutover and production-readiness steps; this repository must not use those
production hosts as a fallback.

Do not apply `futures.kraken.com`, `demo-futures.kraken.com`, offshore contract symbols, or
their signing assumptions to US Perps. The legacy product API route and the new-engine US
Perps UAT are distinct integration questions. Do not connect to the new production
endpoints until Kraken confirms that the account is entitled and the production cutover is
complete.

## Answers required before adapter implementation

Obtain and record the provider/team, date, and exact written answer for each item:

1. Confirm this account's KDUS product eligibility, API entitlement, FCM and clearing
   arrangement, and whether the selected crypto contracts are live on the legacy engine,
   available in new-engine UAT, and scheduled for production cutover.
2. Confirm the account-specific access path (AWS London, Beeks, or cross-connect), assigned
   endpoint set, source-IP allowlist, FIX API key, Sender/TargetCompIDs, numeric account ID,
   and separate UAT and production credentials. Do not share these values here.
3. Obtain the current FIX 4.4 dictionary and SBE schema from the account manager, and
   confirm the published UAT hosts, ports, session rollover, authentication, and rate
   limits against the provisioned account.
4. Confirm instrument definitions and contract-specific multiplier, minimum quantity,
   tick size, price controls, fee schedule, funding, margin, liquidation, session status,
   and FCM-held conditional-order behavior for the exact selected crypto contracts.
5. Certify new, amend, cancel, mass-cancel, status, reject, partial-fill, disconnect,
   duplicate/unknown-submit, sequence-gap, restart, and drop-copy reconciliation handling
   against provider UAT. Handle at-least-once drop copy by deduplicating on ExecID.
6. Confirm the point at which the account's production route moves from the Bitnomial
   engine to the new Kraken engine, and the no-trading production verification procedure.

Until these answers are recorded, the provider adapter target is `UNVERIFIED`. No missing
host, contract symbol, or account mode may fall back to a production URL.

## Promotion gates

| Gate | Evidence required | Current state |
|---|---|---|
| U0 Product/API identity | Public US Perps API specs exist; account entitlement, target crypto-contract rollout, assigned route, current production engine, and FCM arrangement are account-specific | **PARTIAL**; account confirmation required |
| U1 UAT isolation | Public UAT endpoints are documented; target crypto-contract availability plus account-specific credentials, CompIDs, route, and allowlist must be provisioned | **BLOCKED** |
| U2 Offline adapter contract | Fake-transport tests for allowed requests and malformed, rejected, timeout, and ambiguous responses | Not started |
| U3 Provider UAT lifecycle | Submit/ack/reject/partial fill/cancel/replace/reconnect/restart/reconciliation/kill-switch tests | **BLOCKED on U1** |
| U4 Product risk model | Independent review of multiplier, fees, funding, margin, liquidation, and stress calculations | Not started |
| U5 Research evidence | Sealed, reproducible, cost-inclusive OOS edge and sufficient natural paper evidence | **NO-GO**; no demonstrated edge, historical shadow had 0 entries/0 fills |
| U6 Security and operations | Secret custody, least privilege, recovery, alert/restore drills, external audit strategy, independent review | Not started |
| U7 Human release decision | Signed approval naming exact commit, config, absolute cap, expiry, and revocation | **Not authorized** |

Passing one gate does not advance another automatically. A successful international
Futures demo run is not UAT evidence for US Perps. US Perps UAT certification does not
prove profitability or authorize real money.

## Credential rule

Never place credentials in Git, this document, chat, logs, screenshots, or the public
Render viewer. Do not send keys to an AI collaborator. If UAT is provisioned, create a
test-only key in the provider account and store it in a private secret manager or protected
local environment, with withdrawals disabled. Create a production key only after the
separate live authorization gate passes.

## Official references

- [U.S. perpetual futures on Kraken Pro](https://support.kraken.com/articles/us-perpetual-futures)
- [Kraken Derivatives eligibility requirements](https://support.kraken.com/articles/360023786632-kraken-derivatives-eligibility)
- [International Kraken Derivatives API introduction (not the US Perps protocol)](https://docs.kraken.com/exchange/guides/futures/introduction)
- [US Perps overview](https://docs.kraken.com/exchange/guides/us-perps/overview)
- [US Perps API specifications](https://docs.kraken.com/exchange/guides/us-perps/api)
- [US Perps connectivity and UAT endpoints](https://docs.kraken.com/exchange/guides/us-perps/connectivity)
- [US Perps FIX order-entry reference](https://docs.kraken.com/exchange/api-reference/unified-fix-v2)
- [US Perps SBE market-data reference](https://docs.kraken.com/exchange/api-reference/sbe)
- [US Perps instrument definitions](https://docs.kraken.com/exchange/api-reference/instrument-definitions)
- [US Perps matching-engine migration and certification guide](https://docs.kraken.com/exchange/api-reference/us-perps/doc-consolidated.pdf)
- [International Kraken Derivatives REST API (not the US Perps protocol)](https://docs.kraken.com/exchange/api-reference/futures-rest)
- [International Kraken Futures API testing environment (not the US Perps UAT guide)](https://support.kraken.com/articles/360024809011-api-testing-environment-derivatives)

**Current outcome:** continue offline/paper research and obtain account-specific US Perps
entitlement and UAT provisioning. Live-money status remains **NO-GO**.
