"""Tests for soft budget alert deduplication and branded notifications."""

from __future__ import annotations

import asyncio
import os
import unittest

from custom_gateway.notifications import SoftBudgetAlertTracker


class TestSoftBudgetAlerts(unittest.TestCase):
    def test_alert_fires_once_at_80_pct_and_deduplicates_within_window(self) -> None:
        webhook_calls: list[tuple[str, dict[str, object]]] = []
        email_calls: list[tuple[str, str, str]] = []

        async def fake_webhook(url, payload):
            webhook_calls.append((url, dict(payload)))

        async def fake_email(to_email, subject, html_body):
            email_calls.append((to_email, subject, html_body))
            return True

        old_brand = os.environ.get("GATEWAY_BRAND_NAME")
        os.environ["GATEWAY_BRAND_NAME"] = "ManageLLM"
        try:
            tracker = SoftBudgetAlertTracker(
                webhook_url="https://hooks.example.test/budget",
                webhook_sender=fake_webhook,
                email_sender=fake_email,
            )

            first = asyncio.run(
                tracker.check_and_notify(
                    key_id="key-123",
                    key_alias="rikin-key",
                    spend=12.5,
                    max_budget=15.0,
                    budget_reset_window="2026-12-01",
                    user_email="dev@example.test",
                )
            )
            self.assertEqual(len(first), 1)
            self.assertEqual(first[0].threshold_pct, 80.0)
            self.assertEqual(len(webhook_calls), 1)
            self.assertEqual(len(email_calls), 1)
            self.assertIn("ManageLLM", email_calls[0][1])

            duplicate = asyncio.run(
                tracker.check_and_notify(
                    key_id="key-123",
                    key_alias="rikin-key",
                    spend=13.0,
                    max_budget=15.0,
                    budget_reset_window="2026-12-01",
                    user_email="dev@example.test",
                )
            )
            self.assertEqual(duplicate, ())
            self.assertEqual(len(webhook_calls), 1)

            next_window = asyncio.run(
                tracker.check_and_notify(
                    key_id="key-123",
                    key_alias="rikin-key",
                    spend=12.5,
                    max_budget=15.0,
                    budget_reset_window="2027-01-01",
                    user_email="dev@example.test",
                )
            )
            self.assertEqual(len(next_window), 1)
            self.assertEqual(len(webhook_calls), 2)
        finally:
            if old_brand is None:
                os.environ.pop("GATEWAY_BRAND_NAME", None)
            else:
                os.environ["GATEWAY_BRAND_NAME"] = old_brand


if __name__ == "__main__":
    unittest.main()
