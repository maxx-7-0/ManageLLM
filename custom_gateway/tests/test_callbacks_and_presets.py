"""Tests for dynamic callback disabling and key creation presets."""

from __future__ import annotations

from types import SimpleNamespace
import unittest

from custom_gateway.audit_routes import AuditAccessError
from custom_gateway.callbacks import CustomCallbackControls
from custom_gateway.presets import get_key_presets, list_key_presets_payload


class _DummyLangfuseLogger:
    name = "langfuse"


class TestCallbacksAndPresets(unittest.TestCase):
    def test_dynamic_callback_disable_from_key_metadata_and_header(self) -> None:
        params = {
            "metadata": {
                "litellm_disabled_callbacks": ["langfuse"],
                "headers": {"x-litellm-disable-callbacks": "datadog"},
            }
        }
        disabled = CustomCallbackControls.get_disabled_callbacks(params)
        self.assertEqual(disabled, ["datadog", "langfuse"])
        self.assertTrue(CustomCallbackControls.is_callback_disabled_dynamically(_DummyLangfuseLogger(), params))
        self.assertTrue(CustomCallbackControls.is_callback_disabled_dynamically("datadog", params))
        self.assertFalse(CustomCallbackControls.is_callback_disabled_dynamically("prometheus", params))

    def test_rikin_standard_preset_and_admin_guard(self) -> None:
        presets = {p.id: p for p in get_key_presets()}
        self.assertIn("rikin_standard", presets)
        rikin = presets["rikin_standard"]
        self.assertEqual(rikin.max_budget, 15.0)
        self.assertEqual(rikin.budget_duration, "30d")
        self.assertEqual(rikin.rpm_limit, 60)

        payload = list_key_presets_payload(SimpleNamespace(user_role="proxy_admin"))
        self.assertGreaterEqual(len(payload["presets"]), 1)

        with self.assertRaises(AuditAccessError) as ctx:
            list_key_presets_payload(SimpleNamespace(user_role="internal_user"))
        self.assertEqual(ctx.exception.status_code, 403)


if __name__ == "__main__":
    unittest.main()
