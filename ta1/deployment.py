"""Deployment-stage gating (TA-1 v4 §14)."""
from __future__ import annotations

STAGES = ["static", "historical_replay", "live_shadow", "paper_execution", "min_size_live", "controlled_operation"]
LIVE_STAGES = {"min_size_live", "controlled_operation"}
SHADOW_STAGES = {"live_shadow"}


class DeploymentError(PermissionError):
    pass


def stage_index(stage: str) -> int:
    try:
        return STAGES.index(stage)
    except ValueError as e:
        raise DeploymentError(f"unknown deployment stage: {stage!r}") from e


def validate_stage(config) -> None:
    if config.deployment_stage not in STAGES:
        raise DeploymentError(f"deployment_stage {config.deployment_stage!r} not in {STAGES}")
    if config.deployment_stage not in config.deployment_stage_enum:
        raise DeploymentError("deployment_stage missing from config.deployment_stage_enum")


def require_live_allowed(config) -> None:
    """Execution engines that place real orders MUST call this first."""
    if config.deployment_stage not in LIVE_STAGES:
        raise DeploymentError(
            f"live order placement refused: deployment_stage={config.deployment_stage!r}; "
            f"only {sorted(LIVE_STAGES)} may trade live"
        )


def live_trading_allowed(config) -> bool:
    return config.deployment_stage in LIVE_STAGES


def shadow_mode(config) -> bool:
    """Stage 3: validations/logging only; live venue order calls are refused."""
    return bool(getattr(config, "shadow_mode_from_stage", True) and config.deployment_stage in SHADOW_STAGES)


def require_shadow_no_orders(config) -> None:
    if shadow_mode(config):
        # Mirrors require_live_allowed: _create_order refuses any stage outside LIVE_STAGES,
        # including live_shadow. This helper exists for future session drivers.
        raise DeploymentError("shadow_mode: no POST /orders permitted and no venue credentials should be loaded")
