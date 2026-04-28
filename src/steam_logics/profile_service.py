from PIL import Image

from src.steam_logics.api import API_KEY, STEAM_ID, SteamAPI, resolve_steam_id
from src.steam_logics.renderer import ProfileRenderer


def create_steam_api(user_input: str = STEAM_ID, api_key: str = API_KEY) -> SteamAPI:
    steam_id = resolve_steam_id(api_key, user_input)
    return SteamAPI(api_key, steam_id)


def generate_profile_image(user_input: str = STEAM_ID, api_key: str = API_KEY) -> tuple[str, SteamAPI, Image.Image]:
    steam_api = create_steam_api(user_input, api_key)
    image = ProfileRenderer(steam_api).generate_profile()
    return steam_api.steam_id, steam_api, image
