# Research Safety, Audit Semantics, and Non-Claims

## What deterministic tests establish

Tests establish that, for covered inputs and controlled environments:

- risk gates respond to configured limits;
- simulated order/stop lifecycles follow documented contracts;
- paper/replay fills are deterministic for fixed event streams;
- audit verification catches the tampering cases exercised by tests;
- recovery refuses unsafe state combinations in tested scenarios.

They do not establish profitability, real-fill equivalence, exchange
availability, latency under production load, or legal suitability.

## Fail-closed semantics

An ambiguous outcome is a distinct state, not a success or a failure to retry
immediately. Do not wrap this library in code that automatically retries
ambiguous submissions, suppresses data-quality failures, or turns paper fills
into live orders. Those would defeat the core research value.

## Audit chain limits

A continuous SHA-256 chain makes many local edits detectable when the verifier
has a trusted reference. An adversary able to rewrite the entire history and
the reference can forge a self-consistent chain. The public package does not
include private external anchors. Downstream researchers should record hashes
in an independent trusted system if that property matters.

## Calibration ethics

- Do not tune parameters on tiny or overlapping samples.
- Do not use paper results as evidence of future returns.
- Do not weaken risk limits to produce more trades.
- Keep every research parameter update reviewable and dated.

## Prohibited use of this public release

This repository is not designed, licensed, or represented for live trading.
Users must not add credentials or attempt to reconstruct excluded private
exchange functionality from this repository.
