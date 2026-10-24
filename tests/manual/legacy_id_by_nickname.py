import json
import urllib.request
from legacy_settings import nickname, api_key

name = nickname
url = f'http://api.steampowered.com/ISteamUser/ResolveVanityURL/v0001/?key={api_key}&vanityurl={name}'

try:
    with urllib.request.urlopen(url) as response:
        json_data = json.load(response)

        # Проверка структуры ответа
        if 'response' in json_data and 'success' in json_data['response']:
            success_code = json_data['response']['success']

            if success_code == 1 and 'steamid' in json_data['response']:
                player_data = json_data['response']['steamid']
                print(player_data)
            else:
                print(f"Ошибка: {json_data['response'].get('message', 'Неизвестная ошибка')}")
        else:
            print("Непредвиденная структура ответа API:")
            print(json.dumps(json_data, indent=4))
except urllib.error.URLError as e:
    print(f"Ошибка при получении данных: {e}")
    exit()
