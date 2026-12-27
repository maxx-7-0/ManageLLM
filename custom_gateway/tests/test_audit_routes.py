"""Tests for admin-only GET /audit and GET /audit/{id} logic."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace
import unittest

from custom_gateway.audit_routes import AuditAccessError, fetch_audit_log_by_id, query_audit_logs


class _FakeAuditTable:
    def __init__(self, rows: list[dict[str, object]]) -> None:
        self._rows = rows
        self.last_where: dict[str, object] | None = None

    def _matches(self, row: dict[str, object], where: dict[str, object]) -> bool:
        for key, expected in where.items():
            if key == "updated_at" and isinstance(expected, dict):
                ts = row["updated_at"]
                assert isinstance(ts, datetime)
                if "gte" in expected and ts < expected["gte"]:
                    return False
                if "lte" in expected and ts > expected["lte"]:
                    return False
                continue
            if row.get(key) != expected:
                return False
        return True

    async def count(self, *, where: dict[str, object]) -> int:
        self.last_where = where
        return sum(1 for row in self._rows if self._matches(row, where))

    async def find_many(self, *, where: dict[str, object], skip: int, take: int, order: dict[str, str]):
        self.last_where = where
        matched = [row for row in self._rows if self._matches(row, where)]
        return matched[skip : skip + take]

    async def find_unique(self, *, where: dict[str, object]):
        for row in self._rows:
            if row["id"] == where["id"]:
                return row
        return None


class TestAuditRoutes(unittest.TestCase):
    def setUp(self) -> None:
        self.rows = [
            {
                "id": "aud-1",
                "updated_at": datetime(2026, 12, 20, 10, 0, tzinfo=timezone.utc),
                "changed_by": "admin-1",
                "changed_by_api_key": "hash-1",
                "action": "created",
                "table_name": "LiteLLM_VerificationToken",
                "object_id": "key-a",
                "before_value": None,
                "updated_values": {"key_alias": "a"},
            },
            {
                "id": "aud-2",
                "updated_at": datetime(2026, 12, 25, 10, 0, tzinfo=timezone.utc),
                "changed_by": "admin-2",
                "changed_by_api_key": "hash-2",
                "action": "deleted",
                "table_name": "LiteLLM_TeamTable",
                "object_id": "team-b",
                "before_value": {"team_alias": "b"},
                "updated_values": None,
            },
        ]
        self.table = _FakeAuditTable(self.rows)
        self.prisma = SimpleNamespace(db=SimpleNamespace(litellm_auditlog=self.table))

    def test_non_admin_is_rejected_with_403(self) -> None:
        non_admin = SimpleNamespace(user_role="internal_user")
        with self.assertRaises(AuditAccessError) as ctx:
            asyncio.run(query_audit_logs(prisma_client=self.prisma, user_api_key_dict=non_admin))
        self.assertEqual(ctx.exception.status_code, 403)

    def test_admin_can_filter_by_action_table_actor_and_date_range(self) -> None:
        admin = SimpleNamespace(user_role="proxy_admin")
        result = asyncio.run(
            query_audit_logs(
                prisma_client=self.prisma,
                user_api_key_dict=admin,
                action="deleted",
                table_name="LiteLLM_TeamTable",
                actor_id="admin-2",
                start_date="2026-12-24",
                end_date="2026-12-26",
            )
        )
        self.assertEqual(result["total"], 1)
        logs = result["audit_logs"]
        assert isinstance(logs, list)
        self.assertEqual(len(logs), 1)
        self.assertEqual(logs[0]["id"], "aud-2")

    def test_get_audit_by_id_returns_row_and_404_when_missing(self) -> None:
        admin = SimpleNamespace(user_role="proxy_admin")
        row = asyncio.run(fetch_audit_log_by_id(prisma_client=self.prisma, user_api_key_dict=admin, audit_id="aud-1"))
        self.assertEqual(row["object_id"], "key-a")

        with self.assertRaises(AuditAccessError) as ctx:
            asyncio.run(fetch_audit_log_by_id(prisma_client=self.prisma, user_api_key_dict=admin, audit_id="missing"))
        self.assertEqual(ctx.exception.status_code, 404)


if __name__ == "__main__":
    unittest.main()
