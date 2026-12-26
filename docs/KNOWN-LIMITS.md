# Known Limitations

The private source documentation was explicit about gaps. The public subset
retains that honesty.

- No validated trading edge or profit guarantee. Any target is not evidence.
- No live exchange or private-endpoint validation was performed; those modules
  are excluded from the public release.
- Paper fills are simulated and may not match real queue position, latency,
  fees, adverse selection, or partial fills.
- Replay tests use deterministic fixtures; they are not a substitute for
  out-of-sample market validation.
- Recovery is checkpoint/reconciliation based and has only been tested against
  simulated venues.
- Audit hash chaining is not immutable storage and has no private anchor here.
- LLM policy is excluded and was not evaluated in the public subset.
- Public WebSocket adapter tests are offline; live public-network shadow results
  reported in private docs are not claims of this release.
- Python 3.12.14 on Windows was used for release validation. Other versions
  and operating systems are not claimed as tested.
- The public CLI is intentionally limited to offline `doctor`, read-only
  `verify-audit`, synthetic paper `demo`, and offline `replay`. It is not a
  production trading or operations interface.
- Demo results are synthetic paper simulations, not live fills or profit evidence.
- Replay proves deterministic processing of supplied events, not that data
  provenance is authentic or that any strategy has an edge.

This is research infrastructure. Do not represent it as a live trading system
or as having demonstrated returns.
