# Publication Gate — TA-1 AEGIS‑7 v0.4.1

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
- [x] Sanitized suite passes locally: 184 tests (including replay determinism, immutability, malformed-event and refusal paths).
- [x] Restored CLI is offline-only: `doctor` and read-only `verify-audit`.
- [x] Packaged default risk config included for wheel installs.
- [x] Synthetic demo is offline-only, refuses overwrite, and is labeled not live/profit evidence.
- [x] Replay CLI is offline, read-only on input, exclusive-create on output, no order/network capability.
- [ ] Live-money validation — deliberately not planned for this repository.

Any future proposal to add live execution, credentials, signing, proprietary
weights or LLM-directed trading must be a separate approved design and release;
it is not authorized by this gate.
