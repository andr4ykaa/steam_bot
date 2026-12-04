from aiogram import Router
from aiogram.enums import ChatType
from aiogram.types import ChatMemberUpdated

from src.database_logics.database import steam_user_repository
from src.telegram_logics.service_notifications import notify_new_group

router = Router()


@router.my_chat_member()
async def handle_bot_chat_member_update(event: ChatMemberUpdated) -> None:
    chat = event.chat
    if chat.type not in {ChatType.GROUP, ChatType.SUPERGROUP}:
        return

    new_status = event.new_chat_member.status
    if new_status in {"left", "kicked"}:
        await steam_user_repository.delete_telegram_chat(chat.id)
        return
    if new_status not in {"member", "administrator"}:
        return

    is_new_chat = await steam_user_repository.upsert_telegram_chat(
        chat_id=chat.id,
        chat_type=chat.type,
        title=chat.title or "",
        username=chat.username or "",
    )
    if is_new_chat:
        await notify_new_group(event.bot, chat)
