"""Branding configuration for the ManageLLM gateway extension."""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Final

DEFAULT_BRAND_NAME: Final[str] = "ManageLLM"


@dataclass(frozen=True, slots=True)
class GatewayBranding:
    brand_name: str
    logo_url: str | None
    support_contact: str | None


def get_gateway_branding() -> GatewayBranding:
    brand_name: Final[str] = (os.getenv("GATEWAY_BRAND_NAME") or DEFAULT_BRAND_NAME).strip() or DEFAULT_BRAND_NAME
    logo_url_raw: Final[str | None] = os.getenv("GATEWAY_LOGO_URL") or os.getenv("EMAIL_LOGO_URL")
    support_raw: Final[str | None] = os.getenv("GATEWAY_SUPPORT_CONTACT") or os.getenv("EMAIL_SUPPORT_CONTACT")
    return GatewayBranding(
        brand_name=brand_name,
        logo_url=logo_url_raw.strip() if logo_url_raw and logo_url_raw.strip() else None,
        support_contact=support_raw.strip() if support_raw and support_raw.strip() else None,
    )
