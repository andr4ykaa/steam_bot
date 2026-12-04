import hashlib
import logging
import time
from contextlib import asynccontextmanager, contextmanager

from src.config import get_log_personal_data

logging.addLevelName(logging.CRITICAL, "FATAL")

SENSITIVE_FIELD_NAMES = {
    "cache_key",
    "chat_id",
    "input",
    "query",
    "result_id",
    "steam_id",
    "telegram_user_id",
    "user_id",
}

logger = logging.getLogger("steam_bot")
logger.setLevel(logging.INFO)
logger.propagate = False

if not logger.handlers:
    handler = logging.StreamHandler()
    handler.setFormatter(
        logging.Formatter("%(asctime)s[%(levelname)s] %(message)s", "%d.%m.%Y %H:%M:%S")
    )
    logger.addHandler(handler)


def _format_fields(fields: dict) -> str:
    cleaned = {
        key: value for key, value in fields.items() if value is not None and value != ""
    }
    if not cleaned:
        return ""
    return " " + " ".join(
        f"{_sanitize_log_value(key)}={_format_field_value(key, value)}"
        for key, value in cleaned.items()
    )


def _format_field_value(key: str, value) -> str:
    if key in SENSITIVE_FIELD_NAMES and not get_log_personal_data():
        digest = hashlib.sha256(str(value).encode("utf-8")).hexdigest()[:12]
        return f"sha256:{digest}"
    return _sanitize_log_value(value)


def _sanitize_log_value(value) -> str:
    return str(value).replace("\r", "\\r").replace("\n", "\\n").replace("\t", "\\t")


def metric_info(event: str, **fields) -> None:
    logger.info(f"{event}{_format_fields(fields)}")


def metric_warning(event: str, **fields) -> None:
    logger.warning(f"{event}{_format_fields(fields)}")


def metric_fatal(event: str, **fields) -> None:
    logger.critical(f"{event}{_format_fields(fields)}")


@contextmanager
def timer(stage: str, **fields):
    started_at = time.perf_counter()
    try:
        yield
    except Exception as error:
        elapsed_ms = int((time.perf_counter() - started_at) * 1000)
        metric_fatal(
            f"{stage}.failed",
            elapsed_ms=elapsed_ms,
            error=type(error).__name__,
            **fields,
        )
        raise
    else:
        elapsed_ms = int((time.perf_counter() - started_at) * 1000)
        metric_info(f"{stage}.done", elapsed_ms=elapsed_ms, **fields)


@asynccontextmanager
async def async_timer(stage: str, **fields):
    started_at = time.perf_counter()
    try:
        yield
    except Exception as error:
        elapsed_ms = int((time.perf_counter() - started_at) * 1000)
        metric_fatal(
            f"{stage}.failed",
            elapsed_ms=elapsed_ms,
            error=type(error).__name__,
            **fields,
        )
        raise
    else:
        elapsed_ms = int((time.perf_counter() - started_at) * 1000)
        metric_info(f"{stage}.done", elapsed_ms=elapsed_ms, **fields)
