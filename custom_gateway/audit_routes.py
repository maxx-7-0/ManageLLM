"""Admin-only audit log read endpoints backed by Prisma LiteLLM_AuditLog."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timezone
import math
from typing import Any, Final

_ADMIN_ROLES: Final[frozenset[str]] = frozenset({"proxy_admin", "proxy_admin_viewer", "admin"})
_ALLOWED_SORT_FIELDS: Final[frozenset[str]] = frozenset({"updated_at", "action", "table_name", "changed_by", "object_id"})


class AuditAccessError(Exception):
    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


def _role_value(user_api_key_dict: object) -> str:
    raw: Final[object] = getattr(user_api_key_dict, "user_role", None)
    if raw is None:
        return ""
    value: Final[object] = getattr(raw, "value", raw)
    return str(value).strip().lower()


def ensure_audit_admin(user_api_key_dict: object) -> None:
    role: Final[str] = _role_value(user_api_key_dict)
    if role not in _ADMIN_ROLES:
        raise AuditAccessError(403, "Only proxy admins may view audit logs.")


def _parse_date(raw: str | None, *, end_of_day: bool = False) -> datetime | None:
    if not raw or not raw.strip():
        return None
    text: Final[str] = raw.strip().replace("Z", "+00:00")
    try:
        parsed: Final[datetime] = datetime.fromisoformat(text)
    except ValueError as exc:
        raise AuditAccessError(400, f"Invalid date format: {raw}") from exc
    if parsed.tzinfo is None:
        parsed_utc = parsed.replace(tzinfo=timezone.utc)
    else:
        parsed_utc = parsed.astimezone(timezone.utc)
    if end_of_day and "T" not in text and " " not in text:
        return parsed_utc.replace(hour=23, minute=59, second=59, microsecond=999999)
    return parsed_utc


def build_audit_where_clause(
    *,
    action: str | None = None,
    table_name: str | None = None,
    actor_id: str | None = None,
    changed_by: str | None = None,
    object_id: str | None = None,
    object_key_hash: str | None = None,
    object_team_id: str | None = None,
    search: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
) -> dict[str, Any]:
    where: dict[str, Any] = {}
    if action:
        where["action"] = action
    if table_name:
        where["table_name"] = table_name
    actor: Final[str | None] = actor_id or changed_by
    if actor:
        where["changed_by"] = actor
    if object_id:
        where["object_id"] = object_id
    elif object_key_hash:
        where["object_id"] = object_key_hash
    elif object_team_id:
        where["object_id"] = object_team_id

    gte: Final[datetime | None] = _parse_date(start_date, end_of_day=False)
    lte: Final[datetime | None] = _parse_date(end_date, end_of_day=True)
    if gte is not None or lte is not None:
        updated_filter: dict[str, datetime] = {}
        if gte is not None:
            updated_filter["gte"] = gte
        if lte is not None:
            updated_filter["lte"] = lte
        where["updated_at"] = updated_filter

    if search and search.strip():
        term: Final[str] = search.strip()
        where["OR"] = [
            {"id": {"contains": term, "mode": "insensitive"}},
            {"object_id": {"contains": term, "mode": "insensitive"}},
            {"changed_by": {"contains": term, "mode": "insensitive"}},
            {"action": {"contains": term, "mode": "insensitive"}},
            {"table_name": {"contains": term, "mode": "insensitive"}},
        ]

    return where


def _serialize_audit_row(row: object) -> dict[str, object]:
    if isinstance(row, Mapping):
        raw: dict[str, object] = dict(row)
    elif hasattr(row, "model_dump"):
        raw = dict(row.model_dump())  # type: ignore[call-arg]
    else:
        raw = {
            "id": getattr(row, "id", ""),
            "updated_at": getattr(row, "updated_at", None),
            "changed_by": getattr(row, "changed_by", ""),
            "changed_by_api_key": getattr(row, "changed_by_api_key", ""),
            "action": getattr(row, "action", ""),
            "table_name": getattr(row, "table_name", ""),
            "object_id": getattr(row, "object_id", ""),
            "before_value": getattr(row, "before_value", None),
            "updated_values": getattr(row, "updated_values", None),
        }
    updated_at: Final[object] = raw.get("updated_at")
    if isinstance(updated_at, datetime):
        raw["updated_at"] = updated_at.isoformat()
    return raw


async def query_audit_logs(
    *,
    prisma_client: Any,
    user_api_key_dict: object,
    page: int = 1,
    page_size: int = 50,
    action: str | None = None,
    table_name: str | None = None,
    actor_id: str | None = None,
    changed_by: str | None = None,
    object_id: str | None = None,
    object_key_hash: str | None = None,
    object_team_id: str | None = None,
    search: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    sort_by: str = "updated_at",
    sort_order: str = "desc",
) -> dict[str, object]:
    ensure_audit_admin(user_api_key_dict)
    if prisma_client is None:
        raise AuditAccessError(500, "Database not connected.")

    safe_page: Final[int] = max(1, page)
    safe_page_size: Final[int] = max(1, min(page_size, 200))
    safe_sort_by: Final[str] = sort_by if sort_by in _ALLOWED_SORT_FIELDS else "updated_at"
    safe_sort_order: Final[str] = "asc" if sort_order.lower() == "asc" else "desc"

    where: Final[dict[str, Any]] = build_audit_where_clause(
        action=action,
        table_name=table_name,
        actor_id=actor_id,
        changed_by=changed_by,
        object_id=object_id,
        object_key_hash=object_key_hash,
        object_team_id=object_team_id,
        search=search,
        start_date=start_date,
        end_date=end_date,
    )

    table: Final[Any] = prisma_client.db.litellm_auditlog
    total: Final[int] = int(await table.count(where=where))
    rows: Final[list[object]] = await table.find_many(
        where=where,
        skip=(safe_page - 1) * safe_page_size,
        take=safe_page_size,
        order={safe_sort_by: safe_sort_order},
    )
    total_pages: Final[int] = max(1, math.ceil(total / safe_page_size)) if total > 0 else 0

    return {
        "audit_logs": [_serialize_audit_row(row) for row in rows],
        "total": total,
        "page": safe_page,
        "page_size": safe_page_size,
        "total_pages": total_pages,
    }


async def fetch_audit_log_by_id(
    *,
    prisma_client: Any,
    user_api_key_dict: object,
    audit_id: str,
) -> dict[str, object]:
    ensure_audit_admin(user_api_key_dict)
    if prisma_client is None:
        raise AuditAccessError(500, "Database not connected.")
    row: Final[object] = await prisma_client.db.litellm_auditlog.find_unique(where={"id": audit_id})
    if row is None:
        raise AuditAccessError(404, f"Audit log '{audit_id}' not found.")
    return _serialize_audit_row(row)


def build_audit_router() -> Any:
    from fastapi import APIRouter, Depends, HTTPException, Query

    from litellm.proxy._types import UserAPIKeyAuth
    from litellm.proxy.auth.user_api_key_auth import user_api_key_auth

    router: Final = APIRouter(tags=["audit"])

    @router.get("/audit")
    async def list_audit_logs_endpoint(
        page: int = Query(default=1, ge=1),
        page_size: int = Query(default=50, ge=1, le=200),
        action: str | None = Query(default=None),
        table_name: str | None = Query(default=None),
        actor_id: str | None = Query(default=None),
        changed_by: str | None = Query(default=None),
        object_id: str | None = Query(default=None),
        object_key_hash: str | None = Query(default=None),
        object_team_id: str | None = Query(default=None),
        search: str | None = Query(default=None),
        start_date: str | None = Query(default=None),
        end_date: str | None = Query(default=None),
        sort_by: str = Query(default="updated_at"),
        sort_order: str = Query(default="desc"),
        user_api_key_dict: UserAPIKeyAuth = Depends(user_api_key_auth),
    ) -> dict[str, object]:
        from litellm.proxy.proxy_server import prisma_client

        try:
            return await query_audit_logs(
                prisma_client=prisma_client,
                user_api_key_dict=user_api_key_dict,
                page=page,
                page_size=page_size,
                action=action,
                table_name=table_name,
                actor_id=actor_id,
                changed_by=changed_by,
                object_id=object_id,
                object_key_hash=object_key_hash,
                object_team_id=object_team_id,
                search=search,
                start_date=start_date,
                end_date=end_date,
                sort_by=sort_by,
                sort_order=sort_order,
            )
        except AuditAccessError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

    @router.get("/audit/{audit_id}")
    async def get_audit_log_endpoint(
        audit_id: str,
        user_api_key_dict: UserAPIKeyAuth = Depends(user_api_key_auth),
    ) -> dict[str, object]:
        from litellm.proxy.proxy_server import prisma_client

        try:
            return await fetch_audit_log_by_id(
                prisma_client=prisma_client,
                user_api_key_dict=user_api_key_dict,
                audit_id=audit_id,
            )
        except AuditAccessError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

    return router
