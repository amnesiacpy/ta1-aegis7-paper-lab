# TA-1 AEGIS-7 — Architecture Review + Kraken Outreach

Adversarial read of the design you sketched, plus the exact questions to send
Kraken's API team. Written for a red-team reviewer: I'm looking for the place
where the "independently verifiable demo execution" claim would break first.

---

## 1. What holds up

- **Separate environment labeling.** You already distinguished "Kraken Futures
  demo is a different environment from live." Good — that distinction is
  the whole integrity of the claim. Make it structurally impossible to blur:
  the mode string belongs on every response, every audit record, and every
  fill, and the UI banner is derived from it, never hand-set.
- **Public Spot data for market measurement.** Cleanly sourced, no keys, no
  ambiguity about provenance. This is the correct base layer.
- **Audit ledger as a first-class component.** Yes. But see §3.

---

## 2. Where it breaks — ranked

### 2.1 Mode conflation (highest risk)
The likely failure is a *simulated* fill being rendered in the UI next to
*real* market prices with only a small label differentiating them. A viewer
screenshots it and it reads as "the bot traded." Fixes:
- Every fill carries `simulated: true|false` and `venue: "PAPER_SIMULATED" | "KRAKEN_UAT" | "KRAKEN_LIVE"`.
- The dashboard header renders the mode as a full-width, high-contrast banner, derived from the API — not text you can edit in the template.
- The API refuses to emit a `KRAKEN_UAT` or `KRAKEN_LIVE` label unless those credentials are configured AND a startup probe confirms the endpoint answers. If credentials are absent, the mode is `PAPER_SIMULATED` and any attempt to set the other is a 409.

### 2.2 Kill-switch durability
An in-memory boolean dies on restart — and a crash-restart will silently
resume. Fixes:
- Persist kill state to the audit ledger (`kill_switch` event) and reload it on
  startup; a kill survives restart until an explicit `resume` event is recorded.
- Halt on the ambiguity cases: audit-write failure, market-data staleness
  (no tick for N× the poll interval), and equity below day-start threshold.
- "Resume" should require a reason string and be its own audit record.

### 2.3 Reconciliation soundness
"Reconciliation" only means something if it compares two independent sources.
Inside a paper account there is only one source (the simulator), so
"reconcile" is circular. Fixes:
- In PAPER mode, call it *internal consistency*: sum of fills vs. computed
  position vs. equity curve. That's a real check (balances must close).
- Real reconciliation arrives only with KRAKEN_UAT: exchange fills vs. local
  fills, by order id. Design the schema now so the UAT adapter slots in:
  `{order_id, venue_fill_id, ts, symbol, side, qty, price}`.

### 2.4 Public exposure of a live demo
A public URL with an `/api/exec` endpoint that places orders is a liability —
even simulated ones. Fixes:
- On the public deployment, `/api/exec` should be *off* by default (feature
  flag), and the public view is read-only: state, CVaR, audit tail, health.
- Rate-limit everything. Kraken public ticker has a rate limit — a public
  demo that fans out per-request will get throttled. One background poller,
  shared, as in the skeleton.
- Persist audit to durable storage (Render disk or object store) — the
  free-tier ephemeral disk loses your ledger on redeploy.

### 2.5 Strategy/risk claims vs. reality
An illustrative momentum crossover is fine, but label it as such in the UI.
Don't let "strategy engine" imply validated alpha. Show the params
(`fast=5, slow=20`) next to the result.

### 2.6 Secrets
If you later add UAT, the demo would hold credentials. On a public host:
secrets in environment/secret store, never in the repo; the public dashboard
must never expose account ids, balances from a real account, or keys.
Keep UAT in a *separate process* with the same code, different env.

---

## 3. Audit ledger — what actually makes it verifiable

For the ledger to be worth something:
- **Append-only**, one JSON object per line, monotonic `seq`.
- **Hash chain**: each record includes `prev_hash`, `hash = sha256(prev_hash + canonical(record))`. Tampering breaks the chain. This is cheap and makes the ledger self-verifying to any reader who has the file.
- **Exported alongside**, so a third party can check: feed them `audit.jsonl` and a one-line verifier.
- **Clock**: record both wall time and monotonic counter; note that wall time can be set by the operator, so "verifiable ordering" rests on the `seq`, not the timestamp.

---

## 4. Kraken outreach — questions to the API team

Send from the email you'd use for the UAT application. Keep it short; they
answer concrete questions faster.

1. Status of the old Futures demo environment: is it fully decommissioned, and
   is there any read-only sandbox still open to the public?
2. What is the process to provision a UAT/demo Futures account: application
   form, KYC, or account-manager contact? Anything required from the
   organization (legal entity, jurisdiction)?
3. Unified WebSocket: is UAT reachable over Unified WS at launch, or only
   legacy Futures WS until you migrate? Confirm the deprecation date for legacy
   Futures WS and whether it applies to UAT endpoints too.
4. Are UAT keys isolated from production credentials (separate key store,
   separate rates)? Can a UAT key ever hit production endpoints?
5. Rate limits for UAT vs. production, specifically for ticker/order endpoints
   used by a read-mostly dashboard.
6. Is there a published statement of what a UAT account can and cannot do
   (order types, leverage, funding, settlement) — i.e. where a simulated result
   diverges from production?
7. For a public demo that displays "connected to Kraken UAT" — any policy on
   how the connection should be labeled?

---

## 5. Suggested build order

1. Local paper demo (done — see the skeleton). Verify it runs; confirm audit
   chain and kill-switch persistence.
2. Hash-chained ledger + verifier script.
3. Public read-only deployment (state, CVaR, audit tail, health) — no exec
   endpoint exposed.
4. Only after Kraken answers: a separate UAT adapter in its own process, mode
   gated, with real reconciliation.
