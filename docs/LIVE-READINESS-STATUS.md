# AEGIS-7 Current Readiness Status

| Field | Value |
| --- | --- |
| Checked | 2026-12-27 UTC |
| Source package | v0.5.2 |
| Working trajectory | `readiness/linear-production-path`, based on public `render-v0.5.2` commit `8c3763a`; evidence-gate hardening is commit `29bb3e1` |
| Decision | Research and simulated paper only; **live-money NO-GO** |

This file is the current operational status source. Versioned research specifications
describe proposed designs and historical snapshots; this status file and the
[Kraken U.S. Futures API/UAT gate](AEGIS-7-KRAKEN-US-FUTURES-READINESS-GATE-v1.0.md)
control current implementation and provider status.

## Implemented and verified

- The v0.5.2 package has Kraken Spot private read-only helpers, Spot `AddOrder(validate=true)`
  validation, and an international Kraken Derivatives demo-only read client. No Kraken
  `Venue` order adapter exists. Submit, cancel, amend, and production Futures calls remain
  disabled.
- The public Render viewer uses `PAPER_SIMULATED`, does not run a strategy, and reports
  `orders_enabled=false` and `account_credentials_configured=false`.
- The readiness branch hardens the evidence gate against NaN/infinite values, invalid
  ranges, malformed flags, bad policy values, and unexpected object types. Passing that
  gate means only `ELIGIBLE_FOR_SEPARATE_REVIEW`; it is not an order authorization.
- On the local exact-pin environment (CPython 3.12.10, pytest 9.2.0,
  websockets 17.4), the complete branch suite passed **238 tests**. `doctor`, the offline
  synthetic demo, standalone audit verification, and compilation passed. The original
  integrated v0.5.2 bundle had 211 tests; the 238-test result includes the readiness
  hardening tests.

## Read-only service check

On 2026-12-27, GET checks against `ta1-aegis7-paper-v052.onrender.com` returned:

- `/health`: HTTP 200, `PAPER_SIMULATED`, `strategy_running=false`,
  `orders_enabled=false`, and a valid local audit chain.
- `/api/state`: HTTP 200, strategy and portfolio `not_running`, credentials not configured,
  and public Kraken Spot market data. The response is a viewer snapshot, not execution
  readiness.
- `/api/cvar`: HTTP 200 with `status=unavailable` because no measurement dataset is
  configured in that service.
- `/api/audit/tail`: HTTP 200 with a valid one-record local chain at the time checked.

The v0.7.0 URL first timed out, then returned HTTP 200 on a second GET: `PAPER_SIMULATED`,
`last_poll_error=null`, and `last_tick_age_s` about 1.1 seconds at that instant. Render's
latest deploy records for both services are `live`. Render service details report the
actual plan as Free for both services, with no persistent disk listed. The repository's
`render.yaml` specifies Starter plus a 1 GB disk; that desired Blueprint configuration has
not been applied to these deployed services. Their state and audit data are therefore
ephemeral. A health response is not proof of production readiness or a durable audit trail.

## Current venue target and blocker

The current product target is Kraken Derivatives US's Bitnomial-listed crypto perpetual
futures. Kraken now publishes a US Perps API specification for FIX order entry and drop
copy, SBE market data, and REST instrument definitions. Its connectivity guide documents
separate UAT endpoints and ports. The migration guide says the current production product
remains on the legacy Bitnomial engine until cutover; the new Kraken-engine production route
is not implied to be active for this account. The migration guide says U.S. equity perps
move first and crypto perps follow about a month later, without publishing an exact crypto
cutover date; availability of the selected crypto contracts in new-engine UAT needs
account-specific confirmation.

The public US Perps onboarding flow requires account entitlement and an FCM/clearing
arrangement, then issues UAT credentials and FIX CompIDs. No account-specific confirmation,
provisioned credentials, route/allowlist, or certified UAT session is recorded, and the
repository has no FIX/SBE adapter. Do not use the international Kraken Futures REST API or
`demo-futures.kraken.com` as a substitute. See the linked gate for endpoint details and
remaining checks. Kraken's eligibility page says KDUS is available only to U.S. clients;
user-interface access does not itself prove programmatic API entitlement.

## Remaining promotion gates

1. **Research:** no robust, reproducible, cost-inclusive out-of-sample edge has been
   established. The historical 177-decision shadow had zero entries and zero fills.
2. **Provider/API:** US Perps API and UAT specifications are documented; target crypto
   contract availability, account entitlement, UAT provisioning, FCM/clearing, and the
   account's production-engine route remain unverified.
3. **Engineering:** no provider-specific futures order lifecycle, margin/funding/liquidation
   model, authenticated execution stream, reconciliation, or tested kill switch exists.
4. **Operations/security:** key custody, recovery, monitoring, external audit anchoring, and
   independent security/operations reviews remain incomplete.
5. **Human decision:** no signed live authorization with an absolute loss cap, expiry, and
   revocation criteria exists.

Passing software tests or a provider sandbox does not satisfy the research or human gates.
No performance result can guarantee gains.

## Credential handling

Never put API secrets in chat, Git, logs, reports, screenshots, or a public Render service.
Do not send keys to an AI collaborator. If provider UAT access is approved, create a
test-only least-privilege key in the provider account and inject it through a private
secret manager or local protected environment. Production keys should not be created until
the separate live authorization gate is complete; withdrawals must remain disabled.

## Provider references

- [Kraken U.S. perpetual futures](https://support.kraken.com/articles/us-perpetual-futures)
- [Kraken Derivatives eligibility](https://support.kraken.com/articles/360023786632-kraken-derivatives-eligibility)
- [US Perps API specification](https://docs.kraken.com/exchange/guides/us-perps/api)
- [US Perps connectivity and UAT endpoints](https://docs.kraken.com/exchange/guides/us-perps/connectivity)
- [US Perps matching-engine migration and certification guide](https://docs.kraken.com/exchange/api-reference/us-perps/doc-consolidated.pdf)
- [International Kraken Derivatives API (not the US Perps protocol)](https://docs.kraken.com/exchange/guides/futures/introduction)
- [International Futures API testing environment (not the US Perps UAT guide)](https://support.kraken.com/articles/360024809011-api-testing-environment-derivatives)

**Status remains NO-GO for real-money trading.**
