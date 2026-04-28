import json
from aiogram import Bot, Dispatcher, types
import requests
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.filters.command import Command
from aiogram.types import InlineQueryResultArticle, InputTextMessageContent, InlineQuery
from steamwebapi.api import ISteamUser
from src.config import get_steam_api_key, get_telegram_bot_token

bot = Bot(token=get_telegram_bot_token())
dp = Dispatcher(bot, storage=MemoryStorage())
api = get_steam_api_key()


@dp.message_handler(Command("get"))
async def handle_text(message: types.Message):
    steam_id = message.text[4:]
    response = json.loads(requests.get(f"https://api.steampowered.com/ISteamUser/GetPlayerSummaries/v0002/?key={api}&steamids={steam_id}"))
    avatar_url = response_dict['response']['players'][0]['avatar']
    response_img = requests.get(avatar_url)
