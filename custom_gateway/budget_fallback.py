"""Automatic budget fallback routing, temporary budget increases, and response header middleware."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping, MutableMapping
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timezone
import math
from typing import Final, Literal

BUDGET_FALLBACK_HEADER: Final[str] = "X-Gateway-Budget-Fallback"
BUDGET_FALLBACK_METADATA_KEY: Final[str] = "budget_fallback_model"
TEMP_BUDGET_INCREASE_METADATA_KEY: Final[str] = "temp_budget_increase"
SOFT_ALERT_THRESHOLDS_METADATA_KEY: Final[str] = "soft_alert_thresholds"

_FALLBACK_MODEL_CTX: Final[ContextVar[str | None]] = ContextVar("custom_gateway_budget_fallback_model", default=None)


@dataclass(frozen=True, slots=True)
class TempBudgetIncrease:
    amount: float
    expires_at: datetime


@dataclass(frozen=True, slots=True)
class BudgetFallbackDecision:
    action: Literal["allow", "fallback", "reject"]
    target_model: str | None
    fallback_triggered: bool
    reason: str | None = None
    status_code: int = 200


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _parse_iso_datetime(value: object) -> datetime | None:
    if isinstance(value, datetime):
        return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)
    if not isinstance(value, str) or not value.strip():
        return None
    normalized: Final[str] = value.strip().replace("Z", "+00:00")
    try:
        parsed: Final[datetime] = datetime.fromisoformat(normalized)
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=timezone.utc)


def parse_temp_budget_increase(metadata: Mapping[str, object] | None) -> TempBudgetIncrease | None:
    if not isinstance(metadata, Mapping):
        return None
    raw: Final[object] = metadata.get(TEMP_BUDGET_INCREASE_METADATA_KEY)
    if not isinstance(raw, Mapping):
        return None
    raw_amount: Final[object] = raw.get("amount")
    if not isinstance(raw_amount, (int, float)) or isinstance(raw_amount, bool):
        return None
    amount: Final[float] = float(raw_amount)
    if not math.isfinite(amount) or amount <= 0.0:
        return None
    expires_at: Final[datetime | None] = _parse_iso_datetime(raw.get("expires_at"))
    if expires_at is None:
        return None
    return TempBudgetIncrease(amount=amount, expires_at=expires_at)


def get_budget_fallback_model(metadata: Mapping[str, object] | None) -> str | None:
    if not isinstance(metadata, Mapping):
        return None
    raw: Final[object] = metadata.get(BUDGET_FALLBACK_METADATA_KEY)
    if isinstance(raw, str) and raw.strip():
        return raw.strip()
    return None


def effective_max_budget(
    base_max_budget: float | None,
    metadata: Mapping[str, object] | None,
    now: datetime | None = None,
) -> float | None:
    if base_max_budget is None or not math.isfinite(base_max_budget):
        return base_max_budget
    increase: Final[TempBudgetIncrease | None] = parse_temp_budget_increase(metadata)
    if increase is None:
        return base_max_budget
    current_time: Final[datetime] = now if now is not None else _utc_now()
    if current_time < increase.expires_at:
        return base_max_budget + increase.amount
    return base_max_budget


def _extract_model_cap(model_max_budget: Mapping[str, object] | None, model: str | None) -> float | None:
    if not model or not isinstance(model_max_budget, Mapping):
        return None
    entry: Final[object] = model_max_budget.get(model)
    if isinstance(entry, (int, float)) and not isinstance(entry, bool):
        return float(entry)
    if isinstance(entry, Mapping):
        limit: Final[object] = entry.get("budget_limit")
        if isinstance(limit, (int, float)) and not isinstance(limit, bool):
            return float(limit)
    return None


def evaluate_budget_fallback(
    *,
    requested_model: str | None,
    spend: float,
    max_budget: float | None,
    metadata: Mapping[str, object] | None,
    model_spend: float | None = None,
    model_max_budget: Mapping[str, object] | None = None,
    now: datetime | None = None,
) -> BudgetFallbackDecision:
    eff_max: Final[float | None] = effective_max_budget(max_budget, metadata, now=now)
    overall_exceeded: Final[bool] = eff_max is not None and math.isfinite(eff_max) and spend >= eff_max

    per_model_cap: Final[float | None] = _extract_model_cap(model_max_budget, requested_model)
    per_model_exceeded: Final[bool] = (
        per_model_cap is not None
        and model_spend is not None
        and math.isfinite(per_model_cap)
        and model_spend >= per_model_cap
    )

    if not overall_exceeded and not per_model_exceeded:
        return BudgetFallbackDecision(action="allow", target_model=requested_model, fallback_triggered=False)

    reason: Final[str] = (
        f"Virtual key exceeded max_budget ({spend:.4f} >= {eff_max:.4f})"
        if overall_exceeded and eff_max is not None
        else f"Virtual key exceeded model_max_budget for {requested_model} ({model_spend} >= {per_model_cap})"
    )

    fallback_model: Final[str | None] = get_budget_fallback_model(metadata)
    if fallback_model is not None:
        return BudgetFallbackDecision(
            action="fallback",
            target_model=fallback_model,
            fallback_triggered=True,
            reason=reason,
            status_code=200,
        )

    return BudgetFallbackDecision(
        action="reject",
        target_model=None,
        fallback_triggered=False,
        reason=reason,
        status_code=400,
    )


def mark_budget_fallback_model(fallback_model: str) -> None:
    _FALLBACK_MODEL_CTX.set(fallback_model)


def get_active_budget_fallback_model() -> str | None:
    return _FALLBACK_MODEL_CTX.get()


def clear_budget_fallback_model() -> None:
    _FALLBACK_MODEL_CTX.set(None)


def apply_budget_fallback_to_request(data: MutableMapping[str, object]) -> bool:
    fallback_model: Final[str | None] = get_active_budget_fallback_model()
    if fallback_model is None:
        return False
    original_model: Final[object] = data.get("model")
    if original_model != fallback_model:
        data["model"] = fallback_model
        metadata: Final[object] = data.get("metadata")
        if isinstance(metadata, dict):
            metadata["budget_fallback_triggered"] = True
            metadata["budget_fallback_original_model"] = original_model
            metadata["budget_fallback_model"] = fallback_model
    return True


ASGIApp = Callable[[Mapping[str, object], Callable[[], Awaitable[Mapping[str, object]]], Callable[[Mapping[str, object]], Awaitable[None]]], Awaitable[None]]


class BudgetFallbackHeaderMiddleware:
    """ASGI middleware that stamps X-Gateway-Budget-Fallback: true when a call was rerouted."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(
        self,
        scope: Mapping[str, object],
        receive: Callable[[], Awaitable[Mapping[str, object]]],
        send: Callable[[Mapping[str, object]], Awaitable[None]],
    ) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        token: Final = _FALLBACK_MODEL_CTX.set(None)

        async def send_with_fallback_header(message: Mapping[str, object]) -> None:
            if message.get("type") == "http.response.start" and _FALLBACK_MODEL_CTX.get() is not None:
                raw_headers: Final[list[tuple[bytes, bytes]]] = list(message.get("headers") or ())  # type: ignore[arg-type]
                has_header: Final[bool] = any(
                    name.lower() == BUDGET_FALLBACK_HEADER.lower().encode("latin-1") for name, _ in raw_headers
                )
                if not has_header:
                    raw_headers.append((BUDGET_FALLBACK_HEADER.encode("latin-1"), b"true"))
                updated: Final[dict[str, object]] = dict(message)
                updated["headers"] = raw_headers
                await send(updated)
                return
            await send(message)

        try:
            await self.app(scope, receive, send_with_fallback_header)
        finally:
            _FALLBACK_MODEL_CTX.reset(token)
