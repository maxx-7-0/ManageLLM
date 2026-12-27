"""Soft budget alerts, webhook delivery, and branded Resend/SMTP email notifications."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from email.message import EmailMessage
import json
import logging
import math
import os
import smtplib
from typing import Final
import urllib.request

from custom_gateway.branding import GatewayBranding, get_gateway_branding

logger: Final = logging.getLogger("custom_gateway.notifications")

DEFAULT_ALERT_THRESHOLDS: Final[tuple[float, ...]] = (80.0, 100.0)


@dataclass(frozen=True, slots=True)
class SoftBudgetAlertEvent:
    key_id: str
    key_alias: str | None
    spend: float
    max_budget: float
    threshold_pct: float
    budget_reset_window: str
    brand_name: str
    user_email: str | None = None


def parse_alert_thresholds(
    metadata: Mapping[str, object] | None = None,
    env_value: str | None = None,
) -> tuple[float, ...]:
    if isinstance(metadata, Mapping):
        raw_meta: Final[object] = metadata.get("soft_alert_thresholds")
        if isinstance(raw_meta, Sequence) and not isinstance(raw_meta, (str, bytes)):
            parsed_meta: Final[list[float]] = []
            for item in raw_meta:
                if isinstance(item, (int, float)) and not isinstance(item, bool) and math.isfinite(float(item)):
                    val = float(item)
                    if 0.0 < val <= 100.0:
                        parsed_meta.append(val)
            if parsed_meta:
                return tuple(sorted(set(parsed_meta)))

    raw_env: Final[str | None] = env_value if env_value is not None else os.getenv("BUDGET_ALERT_THRESHOLDS")
    if raw_env:
        parsed_env: Final[list[float]] = []
        for token in raw_env.split(","):
            token = token.strip()
            if not token:
                continue
            try:
                val = float(token)
            except ValueError:
                continue
            if math.isfinite(val) and 0.0 < val <= 100.0:
                parsed_env.append(val)
        if parsed_env:
            return tuple(sorted(set(parsed_env)))

    return DEFAULT_ALERT_THRESHOLDS


def _post_json(url: str, payload: Mapping[str, object], headers: Mapping[str, str] | None = None) -> None:
    body: Final[bytes] = json.dumps(payload).encode("utf-8")
    req_headers: dict[str, str] = {"Content-Type": "application/json"}
    if headers:
        req_headers.update(headers)
    req: Final = urllib.request.Request(url, data=body, headers=req_headers, method="POST")
    with urllib.request.urlopen(req, timeout=10) as resp:  # noqa: S310  # operator-configured webhook/Resend URL
        _ = resp.read()


def _send_smtp_email(*, to_email: str, subject: str, html_body: str) -> bool:
    host: Final[str | None] = os.getenv("SMTP_HOST")
    sender: Final[str | None] = os.getenv("SMTP_SENDER_EMAIL")
    if not host or not sender:
        return False
    port: Final[int] = int(os.getenv("SMTP_PORT", "587"))
    username: Final[str | None] = os.getenv("SMTP_USERNAME")
    password: Final[str | None] = os.getenv("SMTP_PASSWORD")

    msg: Final = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = sender
    msg["To"] = to_email
    msg.set_content(f"{subject}\n\nPlease view this email in an HTML-capable client.")
    msg.add_alternative(html_body, subtype="html")

    with smtplib.SMTP(host, port, timeout=10) as server:
        try:
            server.starttls()
        except smtplib.SMTPException:
            pass
        if username and password:
            server.login(username, password)
        server.send_message(msg)
    return True


def _send_resend_email(*, to_email: str, subject: str, html_body: str, branding: GatewayBranding) -> bool:
    api_key: Final[str | None] = os.getenv("RESEND_API_KEY")
    if not api_key:
        return False
    sender: Final[str] = os.getenv("SMTP_SENDER_EMAIL") or f"noreply@{branding.brand_name.lower()}.local"
    _post_json(
        "https://api.resend.com/emails",
        {"from": sender, "to": [to_email], "subject": subject, "html": html_body},
        headers={"Authorization": f"Bearer {api_key}"},
    )
    return True


def render_branded_email(title: str, body_html: str, branding: GatewayBranding | None = None) -> str:
    brand: Final[GatewayBranding] = branding or get_gateway_branding()
    logo_html: Final[str] = (
        f'<img src="{brand.logo_url}" alt="{brand.brand_name}" style="max-height:40px;margin-bottom:12px;" />'
        if brand.logo_url
        else ""
    )
    support_html: Final[str] = (
        f'<p style="color:#666;font-size:12px;">Support: {brand.support_contact}</p>'
        if brand.support_contact
        else ""
    )
    return (
        f'<div style="font-family:Inter,Arial,sans-serif;max-width:600px;margin:0 auto;padding:24px;">'
        f"{logo_html}"
        f'<h2 style="margin:0 0 12px 0;">{brand.brand_name} — {title}</h2>'
        f"{body_html}"
        f"{support_html}"
        f"</div>"
    )


WebhookSender = Callable[[str, Mapping[str, object]], Awaitable[None]]
EmailSender = Callable[[str, str, str], Awaitable[bool]]


async def _default_webhook_sender(url: str, payload: Mapping[str, object]) -> None:
    await asyncio.to_thread(_post_json, url, payload)


async def _default_email_sender(to_email: str, subject: str, html_body: str) -> bool:
    branding: Final[GatewayBranding] = get_gateway_branding()
    if os.getenv("RESEND_API_KEY"):
        return await asyncio.to_thread(_send_resend_email, to_email=to_email, subject=subject, html_body=html_body, branding=branding)
    if os.getenv("SMTP_HOST") and os.getenv("SMTP_SENDER_EMAIL"):
        return await asyncio.to_thread(_send_smtp_email, to_email=to_email, subject=subject, html_body=html_body)
    return False


class SoftBudgetAlertTracker:
    """Tracks and delivers deduplicated soft budget threshold alerts per key and reset window."""

    def __init__(
        self,
        *,
        webhook_url: str | None = None,
        webhook_sender: WebhookSender | None = None,
        email_sender: EmailSender | None = None,
    ) -> None:
        self._webhook_url = webhook_url
        self._webhook_sender: Final[WebhookSender] = webhook_sender or _default_webhook_sender
        self._email_sender: Final[EmailSender] = email_sender or _default_email_sender
        self._sent_keys: Final[set[tuple[str, float, str]]] = set()

    def _effective_webhook_url(self) -> str | None:
        return self._webhook_url if self._webhook_url is not None else os.getenv("BUDGET_ALERT_WEBHOOK_URL")

    async def check_and_notify(
        self,
        *,
        key_id: str,
        spend: float,
        max_budget: float | None,
        budget_reset_window: str = "default",
        key_alias: str | None = None,
        user_email: str | None = None,
        metadata: Mapping[str, object] | None = None,
    ) -> tuple[SoftBudgetAlertEvent, ...]:
        if max_budget is None or not math.isfinite(max_budget) or max_budget <= 0.0:
            return ()
        pct_used: Final[float] = (spend / max_budget) * 100.0
        thresholds: Final[tuple[float, ...]] = parse_alert_thresholds(metadata=metadata)
        branding: Final[GatewayBranding] = get_gateway_branding()
        fired: list[SoftBudgetAlertEvent] = []

        for threshold in thresholds:
            if pct_used < threshold:
                continue
            dedupe_key: Final[tuple[str, float, str]] = (key_id, threshold, budget_reset_window)
            if dedupe_key in self._sent_keys:
                continue
            self._sent_keys.add(dedupe_key)
            event: Final[SoftBudgetAlertEvent] = SoftBudgetAlertEvent(
                key_id=key_id,
                key_alias=key_alias,
                spend=spend,
                max_budget=max_budget,
                threshold_pct=threshold,
                budget_reset_window=budget_reset_window,
                brand_name=branding.brand_name,
                user_email=user_email,
            )
            await self._deliver(event, branding)
            fired.append(event)

        return tuple(fired)

    async def _deliver(self, event: SoftBudgetAlertEvent, branding: GatewayBranding) -> None:
        webhook_url: Final[str | None] = self._effective_webhook_url()
        payload: Final[dict[str, object]] = {
            "event": "budget_threshold_crossed",
            "brand_name": event.brand_name,
            "key_id": event.key_id,
            "key_alias": event.key_alias,
            "spend": round(event.spend, 6),
            "max_budget": event.max_budget,
            "threshold_pct": event.threshold_pct,
            "budget_reset_window": event.budget_reset_window,
        }
        if webhook_url:
            try:
                await self._webhook_sender(webhook_url, payload)
            except Exception as exc:
                logger.warning("Soft budget webhook delivery failed for key=%s: %s", event.key_id, exc)

        if event.user_email:
            subject: Final[str] = (
                f"[{branding.brand_name}] Budget alert ({int(event.threshold_pct)}%) for {event.key_alias or event.key_id}"
            )
            html: Final[str] = render_branded_email(
                title="Virtual Key Budget Alert",
                body_html=(
                    f"<p>Key <strong>{event.key_alias or event.key_id}</strong> reached "
                    f"<strong>{event.threshold_pct:.0f}%</strong> of its budget "
                    f"(${event.spend:.4f} / ${event.max_budget:.4f}).</p>"
                ),
                branding=branding,
            )
            try:
                await self._email_sender(event.user_email, subject, html)
            except Exception as exc:
                logger.warning("Soft budget email delivery failed for key=%s: %s", event.key_id, exc)


_DEFAULT_TRACKER: Final[SoftBudgetAlertTracker] = SoftBudgetAlertTracker()


def get_soft_budget_alert_tracker() -> SoftBudgetAlertTracker:
    return _DEFAULT_TRACKER


class CustomGatewayEmailLogger:
    """Branded email logger compatible with KeyExpiryEmailLogger and user invitation hooks."""

    def __init__(self, email_sender: EmailSender | None = None) -> None:
        self._email_sender: Final[EmailSender] = email_sender or _default_email_sender

    @staticmethod
    def is_configured() -> bool:
        return bool(os.getenv("RESEND_API_KEY") or (os.getenv("SMTP_HOST") and os.getenv("SMTP_SENDER_EMAIL")))

    async def send_key_expiring_email(
        self,
        *,
        user_id: str,
        user_email: str,
        key_display: str,
        expires: datetime,
        days_remaining: int,
    ) -> None:
        branding: Final[GatewayBranding] = get_gateway_branding()
        subject: Final[str] = f"[{branding.brand_name}] API Key expiring in {days_remaining} day(s)"
        html: Final[str] = render_branded_email(
            title="API Key Expiring Soon",
            body_html=(
                f"<p>Hello {user_id},</p>"
                f"<p>Your API key <strong>{key_display}</strong> expires on "
                f"<strong>{expires.isoformat()}</strong> ({days_remaining} day(s) remaining).</p>"
            ),
            branding=branding,
        )
        await self._email_sender(user_email, subject, html)

    async def send_user_invitation_email(self, *, event: object) -> bool:
        user_email: Final[object] = getattr(event, "user_email", None)
        if not isinstance(user_email, str) or not user_email.strip():
            return False
        branding: Final[GatewayBranding] = get_gateway_branding()
        user_id: Final[object] = getattr(event, "user_id", "")
        invite_url: Final[object] = getattr(event, "invitation_link", None) or os.getenv("PROXY_BASE_URL", "")
        subject: Final[str] = f"You have been invited to {branding.brand_name}"
        html: Final[str] = render_branded_email(
            title="Account Invitation",
            body_html=(
                f"<p>Hello {user_id or user_email},</p>"
                f"<p>You have been invited to <strong>{branding.brand_name}</strong>.</p>"
                + (f'<p><a href="{invite_url}">Accept invitation</a></p>' if invite_url else "")
            ),
            branding=branding,
        )
        return await self._email_sender(user_email, subject, html)


async def get_custom_email_settings(_prisma_client: object = None) -> dict[str, bool]:
    """Return email event flags for key expiry alerts when Resend or SMTP is configured."""
    enabled: Final[bool] = CustomGatewayEmailLogger.is_configured()
    return {"virtual_key_expiring": enabled}
