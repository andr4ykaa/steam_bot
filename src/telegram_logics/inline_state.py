import secrets
import time
from collections import OrderedDict


_INLINE_INPUTS: OrderedDict[str, tuple[str, float]] = OrderedDict()
_INLINE_GENERATION_CLAIMS: OrderedDict[str, float] = OrderedDict()
_LATEST_INLINE_QUERIES: OrderedDict[int, tuple[str, float]] = OrderedDict()
_INLINE_INPUT_TTL_SECONDS = 15 * 60
_INLINE_GENERATION_CLAIM_TTL_SECONDS = 2 * 60
_INLINE_INPUT_MAX_ITEMS = 4096
_INLINE_QUERY_TTL_SECONDS = 60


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


def get_inline_input(token: str) -> str:
    now = time.monotonic()
    value = _INLINE_INPUTS.get(token)
    _cleanup_inline_inputs(now)
    if not value:
        return ""

    profile_input, expires_at = value
    if expires_at <= now:
        _INLINE_INPUTS.pop(token, None)
        return ""
    return profile_input


def claim_inline_generation(token: str) -> bool:
    """Claim one inline result across chosen-result and callback paths."""
    if not token:
        return True

    now = time.monotonic()
    _cleanup_inline_claims(now)
    if token in _INLINE_GENERATION_CLAIMS:
        return False

    _INLINE_GENERATION_CLAIMS[token] = now + _INLINE_GENERATION_CLAIM_TTL_SECONDS
    _INLINE_GENERATION_CLAIMS.move_to_end(token)
    while len(_INLINE_GENERATION_CLAIMS) > _INLINE_INPUT_MAX_ITEMS:
        _INLINE_GENERATION_CLAIMS.popitem(last=False)
    return True


def mark_latest_inline_query(telegram_user_id: int, query_id: str) -> None:
    now = time.monotonic()
    _cleanup_inline_queries(now)
    _LATEST_INLINE_QUERIES[telegram_user_id] = (
        query_id,
        now + _INLINE_QUERY_TTL_SECONDS,
    )
    _LATEST_INLINE_QUERIES.move_to_end(telegram_user_id)
    while len(_LATEST_INLINE_QUERIES) > _INLINE_INPUT_MAX_ITEMS:
        _LATEST_INLINE_QUERIES.popitem(last=False)


def is_latest_inline_query(telegram_user_id: int, query_id: str) -> bool:
    now = time.monotonic()
    _cleanup_inline_queries(now)
    value = _LATEST_INLINE_QUERIES.get(telegram_user_id)
    return bool(value and value[0] == query_id)


def _cleanup_inline_inputs(now: float) -> None:
    expired_tokens = [token for token, (_, expires_at) in _INLINE_INPUTS.items() if expires_at <= now]
    for token in expired_tokens:
        _INLINE_INPUTS.pop(token, None)


def _cleanup_inline_claims(now: float) -> None:
    expired_tokens = [
        token
        for token, expires_at in _INLINE_GENERATION_CLAIMS.items()
        if expires_at <= now
    ]
    for token in expired_tokens:
        _INLINE_GENERATION_CLAIMS.pop(token, None)


def _cleanup_inline_queries(now: float) -> None:
    expired_users = [
        user_id
        for user_id, (_, expires_at) in _LATEST_INLINE_QUERIES.items()
        if expires_at <= now
    ]
    for user_id in expired_users:
        _LATEST_INLINE_QUERIES.pop(user_id, None)
