"""One-click virtual key creation presets and branding metadata endpoint."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import os
from typing import Any, Final

from custom_gateway.audit_routes import AuditAccessError, ensure_audit_admin
from custom_gateway.branding import get_gateway_branding


@dataclass(frozen=True, slots=True)
class KeyPreset:
    id: str
    name: str
    description: str
    max_budget: float | None
    budget_duration: str | None
    rpm_limit: int | None
    budget_fallback_model: str | None
    soft_alert_thresholds: tuple[float, ...]


def get_key_presets() -> tuple[KeyPreset, ...]:
    default_fallback: Final[str | None] = (
        os.getenv("CUSTOM_GATEWAY_DEFAULT_FALLBACK_MODEL") or "local-fallback"
    ).strip() or None
    return (
        KeyPreset(
            id="rikin_standard",
            name="Rikin Standard",
            description="$15 / 30d budget, 60 RPM, automatic local fallback on cap.",
            max_budget=15.0,
            budget_duration="30d",
            rpm_limit=60,
            budget_fallback_model=default_fallback,
            soft_alert_thresholds=(80.0, 100.0),
        ),
        KeyPreset(
            id="dev_sandbox",
            name="Dev Sandbox",
            description="$5 / 7d budget, 30 RPM, automatic local fallback on cap.",
            max_budget=5.0,
            budget_duration="7d",
            rpm_limit=30,
            budget_fallback_model=default_fallback,
            soft_alert_thresholds=(80.0, 100.0),
        ),
        KeyPreset(
            id="team_power",
            name="Team Power User",
            description="$100 / 30d budget, 180 RPM, 80% and 100% soft alerts.",
            max_budget=100.0,
            budget_duration="30d",
            rpm_limit=180,
            budget_fallback_model=default_fallback,
            soft_alert_thresholds=(80.0, 100.0),
        ),
    )


def list_key_presets_payload(user_api_key_dict: object) -> dict[str, object]:
    ensure_audit_admin(user_api_key_dict)
    return {
        "presets": [
            {
                **asdict(preset),
                "soft_alert_thresholds": list(preset.soft_alert_thresholds),
            }
            for preset in get_key_presets()
        ]
    }


def build_presets_router() -> Any:
    from fastapi import APIRouter, Depends, HTTPException

    from litellm.proxy._types import UserAPIKeyAuth
    from litellm.proxy.auth.user_api_key_auth import user_api_key_auth

    router: Final = APIRouter(tags=["custom-gateway"])

    @router.get("/custom-gateway/presets")
    async def get_presets_endpoint(
        user_api_key_dict: UserAPIKeyAuth = Depends(user_api_key_auth),
    ) -> dict[str, object]:
        try:
            return list_key_presets_payload(user_api_key_dict)
        except AuditAccessError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

    @router.get("/custom-gateway/branding")
    async def get_branding_endpoint() -> dict[str, object]:
        branding: Final = get_gateway_branding()
        return {
            "brand_name": branding.brand_name,
            "logo_url": branding.logo_url,
            "support_contact": branding.support_contact,
        }

    return router
