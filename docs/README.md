# AEGIS-7 Documentation Guide

This branch combines the v0.5.2 research engine and its readiness documentation on one
linear trajectory. Use the following order when assessing current status:

1. [`LIVE-READINESS-STATUS.md`](LIVE-READINESS-STATUS.md) is the current implementation,
   test, deployment, and live-money status record.
2. [`AEGIS-7-KRAKEN-US-FUTURES-READINESS-GATE-v1.0.md`](AEGIS-7-KRAKEN-US-FUTURES-READINESS-GATE-v1.0.md)
   controls the current KDUS Bitnomial crypto-perpetual product and API/UAT gate.
3. [`AEGIS-7-READINESS-PLAN-v1.0.md`](AEGIS-7-READINESS-PLAN-v1.0.md) orders the remaining
   work. [`AEGIS-7-PHASE-0-PREREGISTRATION-v1.0.md`](AEGIS-7-PHASE-0-PREREGISTRATION-v1.0.md)
   defines reproduction and measurement-validity work.
4. [`AEGIS-7-Elite-Intelligence-Research-Specification-v1.2.md`](AEGIS-7-Elite-Intelligence-Research-Specification-v1.2.md)
   is the current proposed technical specification. It does not describe implemented
   capabilities unless the current status file says they are verified. Its earlier
   Spot-only live-pilot draft is superseded for product scope by the KDUS gate.
5. The v1.0 and v1.1 specifications and the cross-review register are retained as versioned
   design history. Their deployment and Spot-only statements are historical, not current
   service or product status.

The repository root `README.md` describes package use. `PUBLICATION_GATE.md` and
`RENDER-DEPLOYMENT-REPORT.md` record publication and deployment boundaries. The
`MEASUREMENT-RUN-REPORT.md` describes one historical, DNS-blocked public-data attempt; a
later collection was reported but its dataset/manifest is not present in this repository.

Every document is subordinate to the source code and named evidence artifacts for the
commit being evaluated. A paper/demo endpoint, passing test suite, or UAT result does not
establish a profitable edge or authorize real-money trading.
