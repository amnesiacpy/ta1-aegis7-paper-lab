"""Evidence-gated allocation authority. Defaults to NO-GO; never submits venue orders."""
from __future__ import annotations
from dataclasses import dataclass, field
from math import isfinite
from typing import Mapping


@dataclass(frozen=True)
class EvidenceSnapshot:
    oos_trade_count: int = 0
    oos_fold_count: int = 0
    positive_fold_fraction: float = 0.0
    net_expectancy: float = 0.0
    bootstrap_lower_bound: float = 0.0
    worst_regime_expectancy: float = 0.0
    max_drawdown: float = 1.0
    cvar_95: float = 1.0
    natural_fills: int = 0
    venue_contract_tests_passed: bool = False
    restart_reconciliation_passed: bool = False
    kill_switch_drill_passed: bool = False
    external_anchor_verified: bool = False
    security_review_passed: bool = False
    human_approval_recorded: bool = False


@dataclass(frozen=True)
class AuthorityDecision:
    allowed: bool
    reasons: tuple[str, ...]
    status: str


@dataclass(frozen=True)
class EvidencePolicy:
    min_oos_trades: int = 264
    min_oos_folds: int = 12
    min_positive_fold_fraction: float = 0.70
    min_natural_fills: int = 100
    max_drawdown: float = 0.15
    max_cvar_95: float = 0.05


_COUNT_FIELDS = ("oos_trade_count", "oos_fold_count", "natural_fills")
_METRIC_FIELDS = (
    "positive_fold_fraction", "net_expectancy", "bootstrap_lower_bound",
    "worst_regime_expectancy", "max_drawdown", "cvar_95",
)
_FLAG_FIELDS = (
    "venue_contract_tests_passed", "restart_reconciliation_passed",
    "kill_switch_drill_passed", "external_anchor_verified",
    "security_review_passed", "human_approval_recorded",
)


def _finite_number(value: object) -> bool:
    """Reject bools, strings, NaN and infinities in evidence/policy numbers."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return isfinite(value)
    except (OverflowError, TypeError, ValueError):
        return False


def _input_errors(e: EvidenceSnapshot, p: EvidencePolicy) -> list[str]:
    errors = []
    for name in _COUNT_FIELDS:
        value = getattr(e, name)
        if type(value) is not int or value < 0:
            errors.append(f"invalid evidence count: {name}")
    for name in _METRIC_FIELDS:
        if not _finite_number(getattr(e, name)):
            errors.append(f"invalid evidence metric: {name}")
    if _finite_number(e.positive_fold_fraction) and not 0.0 <= e.positive_fold_fraction <= 1.0:
        errors.append("out-of-range evidence metric: positive_fold_fraction")
    for name in ("max_drawdown", "cvar_95"):
        value = getattr(e, name)
        if _finite_number(value) and value < 0.0:
            errors.append(f"out-of-range evidence metric: {name}")
    for name in _FLAG_FIELDS:
        if type(getattr(e, name)) is not bool:
            errors.append(f"invalid evidence flag: {name}")

    for name in ("min_oos_trades", "min_oos_folds", "min_natural_fills"):
        value = getattr(p, name)
        if type(value) is not int or value < 0:
            errors.append(f"invalid evidence policy count: {name}")
    if not _finite_number(p.min_positive_fold_fraction) or not 0.0 <= p.min_positive_fold_fraction <= 1.0:
        errors.append("invalid evidence policy metric: min_positive_fold_fraction")
    for name in ("max_drawdown", "max_cvar_95"):
        value = getattr(p, name)
        if not _finite_number(value) or value < 0.0:
            errors.append(f"invalid evidence policy metric: {name}")
    return errors


def evaluate_evidence(e: EvidenceSnapshot, p: EvidencePolicy = EvidencePolicy()) -> AuthorityDecision:
    if not isinstance(e, EvidenceSnapshot):
        return AuthorityDecision(False, ("invalid evidence snapshot type",), "NO_GO")
    if not isinstance(p, EvidencePolicy):
        return AuthorityDecision(False, ("invalid evidence policy type",), "NO_GO")
    invalid_inputs = _input_errors(e, p)
    if invalid_inputs:
        return AuthorityDecision(False, tuple(invalid_inputs), "NO_GO")

    reasons = []
    if e.oos_trade_count < p.min_oos_trades: reasons.append("insufficient out-of-sample trades")
    if e.oos_fold_count < p.min_oos_folds: reasons.append("insufficient walk-forward folds")
    if e.positive_fold_fraction < p.min_positive_fold_fraction: reasons.append("walk-forward folds lack consistency")
    if e.net_expectancy <= 0: reasons.append("net expectancy is not positive")
    if e.bootstrap_lower_bound <= 0: reasons.append("block-bootstrap lower confidence bound is not positive")
    if e.worst_regime_expectancy <= 0: reasons.append("worst-regime expectancy is not positive")
    if e.max_drawdown > p.max_drawdown: reasons.append("drawdown exceeds policy")
    if e.cvar_95 > p.max_cvar_95: reasons.append("CVaR exceeds policy")
    if e.natural_fills < p.min_natural_fills: reasons.append("insufficient natural fills")
    if not e.venue_contract_tests_passed: reasons.append("venue contract tests not passed")
    if not e.restart_reconciliation_passed: reasons.append("restart/reconciliation drill not passed")
    if not e.kill_switch_drill_passed: reasons.append("kill-switch drill not passed")
    if not e.external_anchor_verified: reasons.append("external audit anchor not verified")
    if not e.security_review_passed: reasons.append("independent security review not passed")
    if not e.human_approval_recorded: reasons.append("human authorization not recorded")
    return AuthorityDecision(not reasons, tuple(reasons), "ELIGIBLE_FOR_SEPARATE_REVIEW" if not reasons else "NO_GO")


def authorize_allocation(evidence: EvidenceSnapshot, proposed_weights: Mapping[str, float],
                         policy: EvidencePolicy = EvidencePolicy()) -> dict[str, float]:
    """Pass-through only after every evidence gate; not a broker/order authority."""
    decision = evaluate_evidence(evidence, policy)
    if not decision.allowed:
        raise PermissionError("allocation authority NO-GO: " + "; ".join(decision.reasons))
    if any(not 0 <= float(w) <= 1 for w in proposed_weights.values()):
        raise ValueError("weights must be in [0,1]")
    if sum(proposed_weights.values()) > 1.0 + 1e-9:
        raise ValueError("gross exposure exceeds 1.0")
    return {k: float(v) for k, v in proposed_weights.items()}
