# Publication Gate — TA-1 AEGIS‑7 v0.2.0

**Decision:** APPROVED for public MIT release as a credential-free research
laboratory on 2026-12-25.

## Mandatory conditions

- [x] Owner confirms original authorship and authorizes MIT for the sanitized subset.
- [x] Private exchange/order/signing/live-validation modules excluded.
- [x] Credential-loading and secret templates excluded.
- [x] LLM trading policy excluded.
- [x] Private strategy weights/config excluded; synthetic demo fixture only.
- [x] Raw docs, logs, run artifacts, anchors and workstation identifiers excluded.
- [x] MIT license present with 2026 amnesiacpy copyright.
- [x] Public disclaimer states no live trading, no profit guarantee, no financial advice.
- [x] Sanitized suite passes locally: 178 tests (including 7 offline CLI tests).
- [x] Restored CLI is offline-only: `doctor` and read-only `verify-audit`.
- [ ] Live-money validation — deliberately not planned for this repository.

Any future proposal to add live execution, credentials, signing, proprietary
weights or LLM-directed trading must be a separate approved design and release;
it is not authorized by this gate.
