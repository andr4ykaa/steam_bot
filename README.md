# SteamPicBot

Telegram-бот, который собирает компактную PNG-карточку Steam-профиля.

Бот принимает SteamID, ник или ссылку на профиль, подтягивает данные из Steam Web API и HTML-страницы профиля, рендерит карточку и отправляет ее в Telegram. Поддерживаются личные сообщения, команды в группах и inline-режим.

## Использование

- Откройте бота в Telegram и отправьте `/start`
- Пришлите Steam ник, SteamID или ссылку на профиль
- Используйте команду `/profile andr4yka1` в личке или группе
- Используйте inline-режим: `@SteamPicBot andr4yka1`
- Кнопка `Обновить` пересобирает карточку заново
- Кнопка `Последние 5` показывает недавние профили пользователя

## Функциональность

- Генерация Steam-карточки профиля в PNG
- Поддержка SteamID, vanity nickname и ссылок на профиль
- Аватар, имя, реальное имя, регион и флаг
- Steam level с локальными level badge ассетами
- Featured badge
- VAC, Game, Community и Trade ban status
- Количество игр
- Последний онлайн
- Недавно сыгранные игры
- Фон профиля из Steam HTML с fallback-фоном
- Кэш Steam-данных с разными TTL
- Кэш ассетов по URL
- Очередь генерации, single-flight и лимиты параллелизма
- SQLite-хранилище для Steam-профилей, Telegram-истории, пользователей и групп
- Служебные Telegram-логи: старт, новые пользователи, новые группы, успешные генерации и ошибки

## Поднятие своего инстанса и разработка

Следующие шаги нужны, если вы хотите запустить своего бота или редактировать код.

### Зависимости

- Python 3.11+
- Pip
- Git
- Telegram bot token от [BotFather](https://t.me/BotFather)
- Steam Web API key

### Первоначальная настройка

- Склонируйте репозиторий
- Откройте директорию проекта в терминале
- Создайте виртуальное окружение

Для Linux/macOS:

```shell
python3 -m venv .venv
source .venv/bin/activate
```

Для Windows:

```shell
py -3 -m venv .venv
.venv\Scripts\activate
```

- Установите зависимости

```shell
python -m pip install -r requirements.txt
```

- Создайте `.env` на основе `.env.example`

```env
STEAM_API_KEY=your_steam_api_key_here
TELEGRAM_BOT_TOKEN=your_telegram_bot_token_here
TELEGRAM_SERVICE_CHAT_ID=
DATABASE_PATH=src/database_logics/steam_bot.sqlite3
```

`TELEGRAM_SERVICE_CHAT_ID` необязателен. Если указать ID служебной группы, бот будет отправлять туда технические события.

### Запуск

```shell
python main.py
```

На Windows также можно запускать так:

```shell
py -3 main.py
```

### Inline-режим

Для inline-режима включите его в BotFather:

- `/setinline`
- выберите бота
- включите Inline Mode
- задайте placeholder, например `Steam profile...`

После этого бот будет доступен в любом чате через `@SteamPicBot <steam profile>`.

### Служебная группа

Чтобы получать служебные логи:

- Добавьте бота в группу
- Узнайте `chat_id` группы
- Запишите его в `.env`

```env
TELEGRAM_SERVICE_CHAT_ID=-1001234567890
```

События:

- `#BOTSTART` - запуск бота
- `#NEWUSER` - новый Telegram-пользователь
- `#NEWGROUP` - бот добавлен в новую группу
- `#NEWPROFILE` - Steam-профиль впервые добавлен в БД
- `#PROFILEGEN` - повторная генерация профиля
- `#PROFILEERROR` - ошибка генерации

## Структура проекта

```text
src/
  database_logics/   SQLite-репозиторий и таблицы
  resources/         шрифты, флаги, emoticons, level badges
  steam_logics/      Steam API, HTML fallback, async pipeline, renderer
  telegram_logics/   aiogram routers, handlers, inline, callbacks, middleware
main.py              точка входа Telegram-бота
```

## Разработка

Основная runtime-логика лежит в `src/`. Локальные debug-скрипты, сгенерированные PNG, SQLite-файлы и виртуальные окружения исключены через `.gitignore`.
