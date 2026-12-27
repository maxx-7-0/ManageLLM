"""Tests for budget fallback routing, response header middleware, and temporary budget increases."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
import unittest

from custom_gateway.budget_fallback import (
    BUDGET_FALLBACK_HEADER,
    BudgetFallbackHeaderMiddleware,
    apply_budget_fallback_to_request,
    clear_budget_fallback_model,
    evaluate_budget_fallback,
    mark_budget_fallback_model,
)


class TestBudgetFallback(unittest.TestCase):
    def tearDown(self) -> None:
        clear_budget_fallback_model()

    def test_overall_budget_exhaustion_reroutes_to_fallback_and_sets_header(self) -> None:
        decision = evaluate_budget_fallback(
            requested_model="gpt-5",
            spend=15.0,
            max_budget=15.0,
            metadata={"budget_fallback_model": "local-ollama-qwen"},
        )
        self.assertEqual(decision.action, "fallback")
        self.assertEqual(decision.target_model, "local-ollama-qwen")
        self.assertTrue(decision.fallback_triggered)

        captured_headers: list[tuple[bytes, bytes]] = []

        async def inner_app(scope, receive, send):
            mark_budget_fallback_model("local-ollama-qwen")
            payload: dict[str, object] = {"model": "gpt-5", "metadata": {}}
            rewritten = apply_budget_fallback_to_request(payload)
            self.assertTrue(rewritten)
            self.assertEqual(payload["model"], "local-ollama-qwen")
            await send({"type": "http.response.start", "status": 200, "headers": [(b"content-type", b"application/json")]})
            await send({"type": "http.response.body", "body": b"{}"})

        async def run_asgi() -> None:
            middleware = BudgetFallbackHeaderMiddleware(inner_app)

            async def receive():
                return {"type": "http.request", "body": b""}

            async def send(message):
                if message.get("type") == "http.response.start":
                    captured_headers.extend(message.get("headers", []))

            await middleware({"type": "http", "path": "/v1/chat/completions"}, receive, send)

        asyncio.run(run_asgi())
        header_map = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in captured_headers}
        self.assertEqual(header_map.get(BUDGET_FALLBACK_HEADER.lower()), "true")

    def test_per_model_budget_exhaustion_reroutes_to_fallback(self) -> None:
        decision = evaluate_budget_fallback(
            requested_model="claude-sonnet",
            spend=2.0,
            max_budget=50.0,
            model_spend=5.0,
            model_max_budget={"claude-sonnet": {"budget_limit": 5.0, "time_period": "30d"}},
            metadata={"budget_fallback_model": "local-free-model"},
        )
        self.assertEqual(decision.action, "fallback")
        self.assertEqual(decision.target_model, "local-free-model")
        self.assertTrue(decision.fallback_triggered)

    def test_no_fallback_configured_rejects_with_budget_exceeded(self) -> None:
        decision = evaluate_budget_fallback(
            requested_model="gpt-5",
            spend=20.0,
            max_budget=15.0,
            metadata={},
        )
        self.assertEqual(decision.action, "reject")
        self.assertIsNone(decision.target_model)
        self.assertFalse(decision.fallback_triggered)
        self.assertIn(decision.status_code, (400, 429))

    def test_temp_budget_increase_allows_before_expiry_and_blocks_after(self) -> None:
        now = datetime(2026, 12, 27, 12, 0, 0, tzinfo=timezone.utc)
        expires_at = (now + timedelta(hours=2)).isoformat()
        metadata = {"temp_budget_increase": {"amount": 10.0, "expires_at": expires_at}}

        before_expiry = evaluate_budget_fallback(
            requested_model="gpt-5",
            spend=20.0,
            max_budget=15.0,
            metadata=metadata,
            now=now + timedelta(hours=1),
        )
        self.assertEqual(before_expiry.action, "allow")
        self.assertEqual(before_expiry.target_model, "gpt-5")
        self.assertFalse(before_expiry.fallback_triggered)

        after_expiry = evaluate_budget_fallback(
            requested_model="gpt-5",
            spend=20.0,
            max_budget=15.0,
            metadata=metadata,
            now=now + timedelta(hours=3),
        )
        self.assertEqual(after_expiry.action, "reject")
        self.assertFalse(after_expiry.fallback_triggered)


if __name__ == "__main__":
    unittest.main()
