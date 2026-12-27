"""ManageLLM custom_gateway extension package."""

from __future__ import annotations

from typing import Any, Final

from custom_gateway.branding import GatewayBranding, get_gateway_branding
from custom_gateway.budget_fallback import (
    BUDGET_FALLBACK_HEADER,
    BudgetFallbackDecision,
    BudgetFallbackHeaderMiddleware,
    apply_budget_fallback_to_request,
    clear_budget_fallback_model,
    effective_max_budget,
    evaluate_budget_fallback,
    get_active_budget_fallback_model,
    get_budget_fallback_model,
    mark_budget_fallback_model,
)
from custom_gateway.callbacks import CustomCallbackControls
from custom_gateway.notifications import (
    CustomGatewayEmailLogger,
    SoftBudgetAlertEvent,
    SoftBudgetAlertTracker,
    get_custom_email_settings,
    get_soft_budget_alert_tracker,
)
from custom_gateway.presets import KeyPreset, get_key_presets


def build_custom_gateway_router() -> Any:
    from fastapi import APIRouter

    from custom_gateway.audit_routes import build_audit_router
    from custom_gateway.presets import build_presets_router

    router: Final = APIRouter()
    router.include_router(build_audit_router())
    router.include_router(build_presets_router())
    return router


__all__ = [
    "BUDGET_FALLBACK_HEADER",
    "BudgetFallbackDecision",
    "BudgetFallbackHeaderMiddleware",
    "CustomCallbackControls",
    "CustomGatewayEmailLogger",
    "GatewayBranding",
    "KeyPreset",
    "SoftBudgetAlertEvent",
    "SoftBudgetAlertTracker",
    "apply_budget_fallback_to_request",
    "build_custom_gateway_router",
    "clear_budget_fallback_model",
    "effective_max_budget",
    "evaluate_budget_fallback",
    "get_active_budget_fallback_model",
    "get_budget_fallback_model",
    "get_custom_email_settings",
    "get_gateway_branding",
    "get_key_presets",
    "get_soft_budget_alert_tracker",
    "mark_budget_fallback_model",
]
