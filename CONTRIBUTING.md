# Contributing to TA-1 AEGIS-7

Thank you for testing the public research release. The most valuable
contributions are reproducible counterexamples, sharper threat models, and tests
that expose misleading assumptions.

## Scope

Accepted in this repository:

- deterministic execution/risk/paper/replay bugs or invariant violations;
- calibration statistical or experimental-design critiques;
- audit-chain, recovery, and fail-closed safety tests;
- market-data quality edge cases using synthetic or redistributable fixtures;
- documentation corrections, especially where a claim exceeds its evidence;
- accessibility and offline CLI improvements that do not add execution capabilities.

Out of scope for the MIT public core:

- exchange-private APIs, request signing, order placement, credential loading;
- LLM-directed trading policy;
- proprietary strategy weights;
- live-money operation or return/earnings claims;
- exploit or credential-collection content.

## Evidence-first reports

Please include:

1. affected version/commit and Python/OS version;
2. expected behavior and the safety property it protects;
3. the smallest synthetic or redistributable reproduction;
4. actual result/traceback;
5. whether you observed it locally, only by code inspection, or not at all.

Never include real API keys, passphrases, exchange/account identifiers, wallet
data, private audit anchors, raw workstation logs, or personal files. Replace
private values with obvious synthetic placeholders.

## Development checks

```bash
python -m pip install -r requirements.txt
python -m pytest -q
python -m ta1 doctor
```

For a change that affects a shipped claim, update tests, `CHANGELOG.md`,
`QC-REPORT.md`, and any affected docs together. Mark unrun or unavailable layers
as `[NOT RUN]`/`[SKIP]`, never `[PASS]`.

## Review posture

Maintainers will try to separate:

- a demonstrated defect;
- a hypothesis supported only by static reasoning;
- a design preference.

Critique of the research method is welcome. Please attack claims and code, not
people. Good-faith reports that show a published claim is overstated are
valuable contributions, not an embarrassment.
