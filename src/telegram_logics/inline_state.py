import hashlib
import time


_INLINE_INPUTS: dict[str, tuple[str, float]] = {}
_INLINE_INPUT_TTL_SECONDS = 15 * 60


def remember_inline_input(profile_input: str) -> str:
    now = time.time()
    token = hashlib.sha1(f"{profile_input.lower()}:{now}".encode("utf-8")).hexdigest()[:16]
    _INLINE_INPUTS[token] = (profile_input, now + _INLINE_INPUT_TTL_SECONDS)
    _cleanup_inline_inputs(now)
    return token


def pop_inline_input(token: str) -> str:
    now = time.time()
    value = _INLINE_INPUTS.pop(token, None)
    _cleanup_inline_inputs(now)
    if not value:
        return ""

    profile_input, expires_at = value
    if expires_at < now:
        return ""
    return profile_input


def _cleanup_inline_inputs(now: float) -> None:
    expired_tokens = [token for token, (_, expires_at) in _INLINE_INPUTS.items() if expires_at < now]
    for token in expired_tokens:
        _INLINE_INPUTS.pop(token, None)
