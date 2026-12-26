# Research Disclaimer

**TA-1 AEGIS-7 is a free, MIT-licensed research laboratory. It is not
financial, investment, legal, or tax advice. It does not trade real money.**

## No profit claim

- The original project documentation made **no validated-edge or profit
  guarantee** and explicitly did not treat any monetary target as evidence.
- Paper fills, replay marks, calibration summaries, and synthetic stress
  results are model outputs. They can be wrong, incomplete, or unrealistically
  optimistic.
- Passing tests proves only that tested contracts behaved as asserted in that
  environment. It does not prove future market performance.

## Not a live execution system

Version 0.1 excludes:

- Coinbase and Kraken private order adapters and signing;
- API-key or secret loading modules;
- live endpoint validation and tiny-order harnesses;
- LLM-directed trading policy;
- private audit anchors, real run artifacts, logs, and strategy weights.

These capabilities are **not included and are not promised for a future
release**. Any future live adapter would require a separate repository or
explicitly reviewed optional distribution, new threat modeling, legal review,
operator sign-off, and strong risk controls.

## User responsibility

Do not use this package to place real orders. Do not add credentials. If you
adapt research code for real markets, you are responsible for understanding
applicable law, exchange terms, tax obligations, data licensing, model risk,
and potential loss of capital. Nothing here is a solicitation or offer.
