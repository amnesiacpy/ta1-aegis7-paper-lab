# Security Policy

## Supported version

0.1.x is the initial public research line.

## Report a vulnerability

Use GitHub private vulnerability reporting:
<https://github.com/amnesiacpy/ta1-aegis7-paper-lab/security/advisories/new>

Never attach real API keys, account statements, private strategy weights,
audit anchors, runtime recordings containing account information, or raw logs.
Provide a minimal synthetic reproduction.

## Security posture

- This is **research software**. It is not a live trading product.
- Public v0.1 intentionally omits exchange-private clients, request signing,
  credential loading, live-order validation, and LLM trading policy.
- No API key, passphrase, or exchange secret is accepted or required by the
  included code. Never create credential files for this public subset.
- Default risk configuration is static-stage, spot-only, leverage 1.0,
  derivatives disabled. These flags are guardrails, not a security boundary.
- An `UNKNOWN` order state must block new submissions until resolved or
  explicitly recovered. Do not patch around fail-closed behavior.
- Audit hash chains detect many local edits but are not immutable against an
  adversary who can rewrite the whole chain. External anchoring is documented
  as a limitation, not claimed as immutable storage.

## Private material that must never enter Git

Real exchange keys/private PEMs, wallet seed phrases, account identifiers,
balances, personal paths, host names, private audit anchors, live-shadow runs,
real fills, proprietary strategy weights, or raw logs. `strategy_config.json`
is gitignored; only the synthetic `examples/demo_strategy_config.json` may be
committed.
