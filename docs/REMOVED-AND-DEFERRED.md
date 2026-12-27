# Removed and Deferred Capabilities

Version 0.1.0 is a deliberately reduced public research core. The following
were removed before publication and are **coming in the future only if
separately reviewed and announced**—not as a promise in this MIT release.

> **Historical scope:** this table records the v0.1.0 release boundary. It is not a current
> inventory of the v0.5.2 package. Current implementation and provider-specific blockers
> are in `LIVE-READINESS-STATUS.md`.

| Removed/deferred area | Public v0.1 treatment |
|---|---|
| Coinbase private client, order placement/cancel/history, JWT signing | Not shipped; excluded from release and tests |
| Kraken private client/signing and demo/live order mapping | Not shipped |
| Coinbase/Kraken live-validation harnesses | Not shipped |
| Credential loaders and `.env` exchange secrets | Not shipped; no exchange credential interface exists |
| LLM trading policy/provider integration | Not shipped |
| Original private strategy weights/config | Withheld; synthetic demo file only |
| Private audit anchors, real shadow runs, real replay logs, workstation paths and raw logs | Not shipped |
| Original prose specifications, prompt templates and private operator runbooks | Not published; replaced by public research documentation |
| Original CLI that exposed live/shadow commands | Not shipped; v0.2 restores only an offline `doctor` and read-only `verify-audit` CLI |

## Why remove rather than merely disable?

A flag that defaults to “off” is weaker than not shipping the capability. The
public research surface is easier to audit when no credential loading, request
signing, live order submission, or model-directed execution exists.

## Future work is not a delivery promise

Any future additions must be opened as separate, reviewed designs with explicit
threat modeling, safety tests, docs, legal/ethical review, and versioned
announcements. Nothing in this file authorizes or promises re-adding live
trading, credentials, private adapters, or proprietary weights.
