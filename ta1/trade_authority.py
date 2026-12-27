"""Evidence-gated allocation authority. Defaults to NO-GO; never submits venue orders."""
from __future__ import annotations
from dataclasses import dataclass, field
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


def evaluate_evidence(e: EvidenceSnapshot, p: EvidencePolicy = EvidencePolicy()) -> AuthorityDecision:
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
