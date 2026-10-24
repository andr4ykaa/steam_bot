from typing import Final


_SAFE_EXACT_METHODS: Final[frozenset[str]] = frozenset(
    {
        "DeleteMessage",
        "DeleteMessages",
    }
)
_SAFE_METHOD_PREFIXES: Final[tuple[str, ...]] = (
    "Get",
    "EditMessage",
)


def is_ambiguous_failure_retry_safe(method_name: str) -> bool:
    """Return whether repeating a method cannot create a duplicate Telegram item."""
    return method_name in _SAFE_EXACT_METHODS or method_name.startswith(_SAFE_METHOD_PREFIXES)
