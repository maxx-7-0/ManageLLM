"""Dynamic callback disable controls for key-level and request-level logging."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Final

DISABLE_CALLBACKS_HEADER: Final[str] = "x-litellm-disable-callbacks"


def _normalize_names(raw: object) -> frozenset[str]:
    if isinstance(raw, str):
        return frozenset(part.strip().lower() for part in raw.split(",") if part.strip())
    if isinstance(raw, (list, tuple, set, frozenset)):
        return frozenset(str(item).strip().lower() for item in raw if isinstance(item, str) and item.strip())
    return frozenset()


def _extract_header_value(headers: object, header_name: str) -> str | None:
    if not isinstance(headers, Mapping):
        return None
    target: Final[str] = header_name.lower()
    for key, value in headers.items():
        if isinstance(key, str) and key.lower() == target and isinstance(value, str):
            return value
    return None


def _callback_identifiers(callback: object) -> frozenset[str]:
    if isinstance(callback, str):
        return frozenset({callback.strip().lower()})
    names: list[str] = []
    cls_name: Final[str] = type(callback).__name__.lower()
    if cls_name:
        names.append(cls_name)
    for attr in ("name", "callback_name", "integration_name"):
        val: Final[object] = getattr(callback, attr, None)
        if isinstance(val, str) and val.strip():
            names.append(val.strip().lower())
    return frozenset(names)


class CustomCallbackControls:
    """Drop-in replacement for EnterpriseCallbackControls using key metadata and headers."""

    @staticmethod
    def _should_allow_dynamic_callback_disabling() -> bool:
        try:
            import litellm

            return getattr(litellm, "allow_dynamic_callback_disabling", True) is not False
        except Exception:
            return True

    @staticmethod
    def get_disabled_callbacks(
        litellm_params: Mapping[str, object] | None,
        standard_callback_dynamic_params: Mapping[str, object] | None = None,
    ) -> list[str]:
        disabled: set[str] = set()
        if isinstance(litellm_params, Mapping):
            metadata: Final[object] = litellm_params.get("metadata")
            if isinstance(metadata, Mapping):
                disabled.update(_normalize_names(metadata.get("litellm_disabled_callbacks")))
                header_val: Final[str | None] = _extract_header_value(
                    metadata.get("headers"), DISABLE_CALLBACKS_HEADER
                )
                disabled.update(_normalize_names(header_val))
            direct_header: Final[str | None] = _extract_header_value(
                litellm_params.get("headers"), DISABLE_CALLBACKS_HEADER
            )
            disabled.update(_normalize_names(direct_header))

        if isinstance(standard_callback_dynamic_params, Mapping):
            disabled.update(_normalize_names(standard_callback_dynamic_params.get("litellm_disabled_callbacks")))
            disabled.update(_normalize_names(standard_callback_dynamic_params.get(DISABLE_CALLBACKS_HEADER)))

        return sorted(disabled)

    @classmethod
    def is_callback_disabled_dynamically(
        cls,
        callback: object,
        litellm_params: Mapping[str, object] | None,
        standard_callback_dynamic_params: Mapping[str, object] | None = None,
    ) -> bool:
        if not cls._should_allow_dynamic_callback_disabling():
            return False
        disabled: Final[frozenset[str]] = frozenset(
            cls.get_disabled_callbacks(litellm_params, standard_callback_dynamic_params)
        )
        if not disabled:
            return False
        if "*" in disabled or "all" in disabled:
            return True
        identifiers: Final[frozenset[str]] = _callback_identifiers(callback)
        if identifiers & disabled:
            return True
        return any(name in ident for name in disabled for ident in identifiers)
