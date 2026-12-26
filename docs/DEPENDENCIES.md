# Direct Dependency Inventory

**Observed:** 2026-12-26 UTC from installed package metadata in the validation environment.  
**Scope:** direct declarations only; this is an inventory, not a complete transitive SBOM or legal opinion.

| Package | Version | Role | License reported by installed metadata | Notes |
|---|---|---|---|---|
| `websockets` | 17.4 | Runtime dependency | BSD-3-Clause | Required by the optional public WebSocket feed module; no runtime dependencies reported |
| `pytest` | 9.2.0 | Test-only optional dependency | MIT | Test runner; declares colorama, iniconfig, packaging, pluggy, pygments as its own dependencies |

`cryptography` is not a declared dependency of this public subset after removal
of exchange signing code. Standard-library modules are used for hashing, JSONL,
CLI and evidence handling.

## Remaining supply-chain work

- Generate and review a transitive CycloneDX/SPDX SBOM rather than this short inventory.
- Produce hash-pinned lock artifacts for supported platforms and review each hash.
- Pin CI actions by reviewed commit SHA where practical.
- Generate release checksums for wheel artifacts and consider signed provenance after key custody is established.
- Re-run license review when dependencies change.
