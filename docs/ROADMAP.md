# Open Research Roadmap

This roadmap is research and defensive engineering only. It contains no
commitment to ship live trading or private exchange adapters.

## Near term

- Improve public API documentation and runnable offline replay examples.
- Add property-based tests for order lifecycle and risk invariants.
- Add an offline audit verifier demonstration with synthetic tamper cases.
- Documented the pre-live validation gate separately from reproducible public
  evidence; closing the remaining venue/replay/recovery gaps is research work,
  not authorization to trade.
- ~~Pin dependencies with hashes; generate SBOM and release checksums.~~ v0.2.1
  adds packaged-config wheel validation; hash-pinned dependencies, SBOM and
  signed release checksums remain open.
- ~~Add a minimal credential-free CLI~~ — delivered incrementally: v0.2
  `doctor`/`verify-audit`, v0.3 synthetic paper `demo`, v0.4 offline
  recorded-event `replay` with read-only input and exclusive output.

## Research questions

- How robust are paper queue/fill assumptions under varied event orderings?
- Which market-data quality anomalies most affect execution decisions?
- How should calibration rules behave under sparse or adversarial samples?
- What audit/anchor design provides stronger evidence without centralization?
- How can researchers compare strategies without incentivizing return hype?

## Explicit non-goals

- No exchange-private adapters or signing in this repository.
- No credential storage or retrieval.
- No LLM-only trading policy.
- No publication of private strategy weights.
- No live-money operation, profit target marketing, or financial advice.
