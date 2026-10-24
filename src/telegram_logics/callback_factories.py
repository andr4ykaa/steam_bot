from aiogram.filters.callback_data import CallbackData


PROFILE_REFRESH_ACTION = "refresh"
RECENT_OPEN_ACTION = "open"
INLINE_WAIT_ACTION = "wait"
INLINE_GENERATE_ACTION = "generate"
INLINE_WAIT_TOKEN = "wait"


class ProfileCallback(CallbackData, prefix="p"):
    action: str
    steam_id: str


class RecentCallback(CallbackData, prefix="r"):
    action: str


class InlineGenerateCallback(CallbackData, prefix="ig"):
    action: str
    token: str
