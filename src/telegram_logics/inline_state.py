import secrets
import time
from collections import OrderedDict


_INLINE_INPUTS: OrderedDict[str, tuple[str, float]] = OrderedDict()
_INLINE_INPUT_TTL_SECONDS = 15 * 60
_INLINE_INPUT_MAX_ITEMS = 4096


def remember_inline_input(profile_input: str) -> str:
    now = time.monotonic()
    token = secrets.token_urlsafe(12)
    _INLINE_INPUTS[token] = (profile_input, now + _INLINE_INPUT_TTL_SECONDS)
    _INLINE_INPUTS.move_to_end(token)
    _cleanup_inline_inputs(now)
    while len(_INLINE_INPUTS) > _INLINE_INPUT_MAX_ITEMS:
        _INLINE_INPUTS.popitem(last=False)
    return token


def pop_inline_input(token: str) -> str:
    now = time.monotonic()
    value = _INLINE_INPUTS.pop(token, None)
    _cleanup_inline_inputs(now)
    if not value:
        return ""

    profile_input, expires_at = value
    if expires_at <= now:
        return ""
    return profile_input


def _cleanup_inline_inputs(now: float) -> None:
    expired_tokens = [token for token, (_, expires_at) in _INLINE_INPUTS.items() if expires_at <= now]
    for token in expired_tokens:
        _INLINE_INPUTS.pop(token, None)
