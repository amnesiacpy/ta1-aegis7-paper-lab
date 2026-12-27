# TA-1 AEGIS‑7 — Open Paper & Replay Laboratory

**Codename:** AEGIS‑7 · **Public version:** 0.5.2 · **License:** MIT · **Initial release:** 2026-12-25 · **Offline CLI:** 2026-12-26  
**Origin:** clean public subset of the private TA-1 v4.1 reference implementation  
**Status:** public research release; **no live trading; no credentials; no profit claim**

> **Risk before signal. Replay before reality. Evidence before adjectives.**

TA-1 AEGIS‑7 is a free, deterministic quantitative research laboratory. It turns
the execution-safety, paper-trading, replay, calibration and audit contracts
from the private TA-1 work into an inspectable public Python package that
requires **no exchange account and no API key**.

## What is included

| Pillar | Modules |
|---|---|
| Deterministic execution and risk | `engine.py`, `gates.py`, `state.py`, `venue.py`, `sizing.py`, `models.py`, `deployment.py` |
| Market data and features | `book.py`, `features.py`, `marketdata.py`, `attribution.py`, `attribution`, `nearmiss.py` |
| Paper trading and replay | `paper.py`, `replay.py`, `stress.py` |
| Calibration research | `calibration.py`, `buckets.py`, `config.py` |
| Bayesian portfolio research | `portfolio.py` — posterior edge, conservative fractional Kelly, covariance shrinkage, constrained allocation |
| Kraken public data boundary | `kraken.py` — read-only Spot ticker and isolated Spot/Futures endpoint registry; `tools/` — public OHLC collector and measurement analytics |
| Tamper-evident audit and recovery | `audit.py`, `recovery.py` |
| Optional evidence plumbing | `operator.py`, `ws_feed.py`, `ratelimit.py` |
| Synthetic demo parameters | `examples/demo_strategy_config.json` |

The public subset is intentionally narrower than the private project. See
[docs/REMOVED-AND-DEFERRED.md](docs/REMOVED-AND-DEFERRED.md).

## What is not included

The following are **not implemented or approved**:

- production order submission/cancel/amend, a live order lifecycle, a Kraken `Venue` adapter, or a KDUS U.S. futures adapter;
- live endpoint validation or tiny-order execution harnesses;
- credential-loading modules or secret files;
- LLM trading policy or provider integrations;
- private strategy weights or the original `strategy_config.json`;
- real run artifacts, audit anchors, raw workstation logs, or identifiers.

Only the synthetic [demo strategy configuration](examples/demo_strategy_config.json)
is public. It exists to exercise the API and is not evidence of an edge.

## Safety and research posture

- **No live money path.** The included execution venues remain deterministic `SimVenue` /
  `PaperVenue`. Kraken Spot private helpers allow reads and `AddOrder(validate=true)` only;
  actual submit/cancel/amend methods are hard-disabled. Kraken Futures private reads are
  restricted to the international demo host. Neither helper is an engine `Venue` adapter.
- **No credentials required.** Installation, tests and offline research need
  no exchange, wallet or LLM keys.
- **Fail closed.** Ambiguous order outcomes are modeled as `UNKNOWN` and block
  resubmission; recovery requires reconciliation.
- **Evidence-aware.** Audit records support hash-chain verification; the docs
  explain what that can and cannot prove.
- **No profitability claim.** Paper results and synthetic stress tests are not
  forecasts. Read [DISCLAIMER.md](DISCLAIMER.md).

## Installation

Requires Python 3.11+ (validated on CPython 3.12.14).

```bash
git clone https://github.com/amnesiacpy/ta1-aegis7-paper-lab.git
cd ta1-aegis7-paper-lab
python -m venv .venv
# Windows: .venv\Scripts\activate    POSIX: source .venv/bin/activate
python -m pip install -r requirements.txt
python -m pytest -q
```

The suite covers offline research and deterministic venues. Kraken network calls
are not made by tests; the public ticker client is opt-in and read-only.

## Offline-only CLI

```bash
python -m ta1 --version
python -m ta1 doctor
python -m ta1 demo --output-dir aegis7-demo-run
python -m ta1 replay examples/offline-events.jsonl --output new-summary.json
python -m ta1 verify-audit path/to/private-audit.jsonl
```

`doctor` checks the bundled static-stage, leverage-1.0, derivatives-disabled posture and
refuses live-stage configs and designated live-order modules. The package may contain
isolated read-only exchange helpers that are not wired into the execution engine.
`verify-audit` reads a
hash-chained JSONL file without modifying it; optional `--anchor` accepts a
trusted 64-hex previous chain head. Exit codes are `0` valid, `1` invalid, `2`
usage/missing-file error. The CLI has no exchange credential or order-placement commands. The optional
`KrakenPublicClient` reads unauthenticated Spot ticker data only.

## Public Kraken measurement dataset (opt-in, read-only)

On a network-connected machine, collect BTC, ETH and SOL Spot candles without
an account or API key:

```bash
python tools/collect_kraken_public.py --pairs XBTUSD,ETHUSD,SOLUSD --intervals 60,1440 --out data/kraken_public
python tools/analyze_kraken_public.py --data data/kraken_public
```

The collector uses only Kraken public `Ticker` and `OHLC` GET endpoints,
excludes the still-forming candle, records UTC coverage and SHA-256 hashes,
and writes normalized CSV plus a manifest. The analysis reports log returns,
realized volatility, return quantiles, historical tail loss, drawdown,
intrabar range, volume and daily cross-asset correlations. No credentials,
private endpoints, account data or orders are involved. See
[`data/kraken_public/README.md`](data/kraken_public/README.md) for scope and
limitations. This runtime could not reach Kraken's API host, so no market rows
are bundled or fabricated; the dataset is generated by running the collector
from a network-connected environment.

`demo` runs the bundled deterministic simulated venue with an in-memory paper
entry and stop exit, then writes `audit.jsonl` and `report.json` to a new
directory. It refuses an existing path. Artifacts are explicitly labeled
**synthetic/offline**, are not live fills, and are not evidence of profitability.
Verify the produced chain with `verify-audit`.

`replay` deterministically processes a recorded or synthetic JSONL/JSON-array
event file through the offline `PaperVenue` harness and writes a new summary
JSON. The input is read-only; an existing output path is refused. `--strict`
selects strict malformed-event handling. Replay output is research
infrastructure and never a live-fill or profitability claim.

The bundled [offline-events.jsonl](examples/offline-events.jsonl) fixture is
hand-written synthetic data for a reproducible first run; see
[examples/OFFLINE-FIXTURE.md](examples/OFFLINE-FIXTURE.md).

The wheel includes its default demo `risk_config.json`; CI installs the built
wheel into a clean environment and runs `doctor` outside the source checkout.

## Research map

| Concern | Where to start |
|---|---|
| Execution lifecycle, partial fills, stops, emergency handling | `ta1/engine.py`, `ta1/venue.py`, `tests/test_engine.py` |
| Risk gates and state accounting | `ta1/gates.py`, `ta1/state.py`, `tests/test_gates.py` |
| Queue-aware paper fills, fees, IOC, replay | `ta1/paper.py`, `ta1/replay.py`, `tests/test_paper_replay.py` |
| Calibration rules and stress tests | `ta1/calibration.py`, `ta1/stress.py`, `tests/test_calibration.py` |
| Market-data quality and public-feed handling | `ta1/marketdata.py`, `ta1/ws_feed.py`, `tests/test_ws_feed.py` |
| Near-miss and markout research | `ta1/nearmiss.py`, `tests/test_ws_feed.py` |
| Audit hash chain and recovery | `ta1/audit.py`, `ta1/recovery.py`, `tests/test_recovery.py` |
| Configuration guardrails | `risk_config.json`, `ta1/config.py`, `tests/conftest.py` |

## Public documentation

- [Documentation index](docs/README.md) — current source of truth and document precedence
- [Current readiness status](docs/LIVE-READINESS-STATUS.md) — implementation, tests and deployment checks
- [Kraken Derivatives US API/UAT gate](docs/AEGIS-7-KRAKEN-US-FUTURES-READINESS-GATE-v1.0.md) — current product-specific blockers
- [Architecture](docs/ARCHITECTURE.md) — components and evidence flow
- [Research safety and audit limits](docs/RESEARCH-SAFETY.md)
- [Removed and deferred capabilities](docs/REMOVED-AND-DEFERRED.md)
- [Known limitations](docs/KNOWN-LIMITS.md)
- [Pre-live validation gate](docs/PRE-LIVE-VALIDATION.md) — sandbox evidence,
  open gaps and why green tests do not approve live capital
- [Direct dependency inventory](docs/DEPENDENCIES.md)
- [Roadmap](docs/ROADMAP.md) — open research/engineering only
- [QC report](QC-REPORT.md) and [publication gate](PUBLICATION_GATE.md)
- [Security policy](SECURITY.md) and [disclaimer](DISCLAIMER.md)
- [Contributing and evidence-first reports](CONTRIBUTING.md) — reproducible
  counterexamples and challenges to published claims are welcome

## Provenance and license

This public release was prepared by amnesiacpy from the original TA-1 v4.1
work. The author confirms ownership and authorization to release the sanitized
subset under the [MIT License](LICENSE). Dependencies retain their own licenses;
review them before redistribution. No third-party paid/proprietary code is
included.

**Research software only. No live trading. No financial advice. No guarantee of
profit or fitness for any trading purpose.**


## v0.5.2 live-readiness hardening (still NO-GO)

This release adds Kraken Spot authenticated **read-only** account/order/fill queries and
an AddOrder `validate=true` path, plus Kraken Futures **demo-only** authenticated
account/open-order/open-position reads. It does not expose live order submit,
cancel, amend, withdrawal, or production Futures operations.

The risk research layer now includes exact-timestamp covariance alignment,
moving-block bootstrap confidence intervals, CVaR/drawdown summaries, deterministic
portfolio shock scenarios, and an evidence-gated allocation decision. The gate
defaults to NO-GO and does not submit orders.

The existing execution engine remains configured for Coinbase Advanced only;
the Kraken adapter is not wired into its `Venue` interface. Therefore this is
not a live Kraken bot and must not be described as live-ready. See
`docs/LIVE-READINESS-STATUS.md`.

The current requested product target is Kraken Derivatives US Bitnomial-listed
crypto perpetual futures. Product-specific US Perps API and UAT specifications are
published, but selected-contract UAT availability, account entitlement, onboarding
credentials/CompIDs, FCM arrangement, and production-engine cutover are not verified.
The existing international Futures demo client is not a U.S. adapter.
The public services are simulated/read-only and have no exchange credentials.

## Public Render paper-demo adapter

This source package also includes a separate WSGI viewer for Render. It reads
the unauthenticated Kraken Spot ticker and exposes mode, state, descriptive
tail-risk measurements, and the v0.5.2 audit-chain tail. The hosted process does
not run this research engine's strategy or paper simulator. See
[`DEPLOY-RENDER.md`](DEPLOY-RENDER.md) for routes, storage, deployment, and
verification details.
