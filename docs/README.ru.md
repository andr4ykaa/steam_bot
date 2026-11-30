<div align="center">

# SteamPicBot

**Steam-профиль → готовая PNG-карточка для Telegram.**

Самостоятельно развёртываемый Telegram-бот, который собирает публичные сведения о Steam-профиле и превращает их в изображение для отправки в чат.

[![Tests](https://github.com/andr4ykaa/steam_bot/actions/workflows/tests.yml/badge.svg)](https://github.com/andr4ykaa/steam_bot/actions/workflows/tests.yml)
![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-asyncpg-4169E1?logo=postgresql&logoColor=white)

[English](../README.md) · **Русский**

</div>

<p align="center">
  <img src="images/steam-profile-preview.png" width="850" alt="Пример Steam-карточки, сгенерированной ботом" />
</p>

## Что умеет

Отправь боту **SteamID64**, **ник (vanity URL)** или **ссылку на профиль** — он запросит доступные публичные данные Steam, подготовит PNG и отправит изображение в Telegram.

| Для пользователя | Техническая реализация |
| :-- | :-- |
| Карточки Steam-профилей | Собственный клиент Steam Web API + HTML fallback |
| Личные сообщения, группы и inline-режим | `aiogram 3`, асинхронные обработчики |
| Уровень, значки, блокировки, игры и активность — если доступны | Pillow, загрузка и кэширование ассетов |
| «Обновить» и «Последние 5» | Single-flight, TTL-кэш, ограниченная очередь рендера |
| История просмотренных профилей | PostgreSQL + пул соединений `asyncpg` |

### Примеры команд

| Действие | Команда |
| :-- | :-- |
| Начало работы | `/start` |
| Сгенерировать карточку | `/profile andr4yka1` |
| По ссылке | Просто отправь URL Steam-профиля |
| Inline-режим | `@YourBotUsername andr4yka1` |

Для inline-режима включи `/setinline` в [@BotFather](https://t.me/BotFather). `@YourBotUsername` замени на настоящий username своего бота.

## Архитектура

![Архитектура SteamPicBot: обработка запроса и хранение данных](images/architecture.ru.svg)

В БД пять таблиц: `steam_users`, `telegram_users`, `telegram_chats`, `telegram_profile_history` и `telegram_context_profile_history`. Они создаются при первом запуске. Связи по идентификаторам поддерживаются логикой приложения; ограничений `FOREIGN KEY` в текущей схеме нет.

## Быстрый запуск

**Нужно:** Python 3.11+, PostgreSQL, токен от [BotFather](https://t.me/BotFather), [ключ Steam Web API](https://steamcommunity.com/dev/apikey).

```powershell
git clone https://github.com/andr4ykaa/steam_bot.git
cd steam_bot
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --require-hashes -r requirements.lock
Copy-Item .env.example .env
```

Открой `.env` и укажи действующие значения:

```dotenv
STEAM_API_KEY=your_steam_key
TELEGRAM_BOT_TOKEN=your_telegram_token
TELEGRAM_SERVICE_CHAT_ID=

POSTGRES_ADMIN_PASSWORD=change_this_admin_password
POSTGRES_APP_PASSWORD=change_this_app_password
DATABASE_URL=postgresql://steam_bot_app:change_this_app_password@127.0.0.1:5432/steam_bot
POSTGRES_POOL_MAX_SIZE=10
```

`DATABASE_URL` обязателен. Если пароль содержит `/`, `@`, `#` и подобные символы, закодируй пароль внутри URL (percent-encoding). **Не добавляй `.env` в Git.**

### PostgreSQL

Выбери один вариант:

- **Docker:** `docker compose up -d postgres` — создаст локальный сервер на `127.0.0.1:5432`.
- **Уже установленный PostgreSQL:** создай отдельную БД `steam_bot` и пользователя с правами на создание таблиц, затем укажи параметры подключения и реальный порт в `DATABASE_URL`. Docker не нужен.

Для обратной совместимости Docker сохраняет `steam_bot` как bootstrap-admin и
создаёт отдельную runtime-роль `steam_bot_app` без прав суперпользователя,
создания БД и ролей. Бот должен подключаться только как `steam_bot_app`.

Если Docker volume был создан старой версией, init-скрипт повторно автоматически
не запустится. Переименуй старую переменную `POSTGRES_PASSWORD` в
`POSTGRES_ADMIN_PASSWORD`, **не меняя её значение**, добавь новый
`POSTGRES_APP_PASSWORD` и один раз выполни:

```powershell
docker compose up -d postgres
docker compose exec postgres sh /docker-entrypoint-initdb.d/01-create-app-role.sh
```

После этого замени `DATABASE_URL` на подключение через `steam_bot_app`.
Миграция передаёт `steam_bot_app` ownership существующих таблиц, индексов и
связанных последовательностей SteamPicBot, потому что startup репозитория
выполняет идемпотентные изменения схемы. Посторонние таблицы в `public` скрипт
не изменяет.

Если порт `5432` уже занят, не запускай на нём второй сервер. Используй существующий PostgreSQL или измени проброс порта в `compose.yaml`.

Запусти бота:

```powershell
python main.py
```

### Тестирование

```powershell
python -m unittest discover -s tests -p "test_*.py" -v
```

Для интеграционных тестов необходима переменная `PG_TEST_DATABASE_URL` с адресом **отдельной тестовой базы**, иначе эти тесты пропускаются. Никогда не направляй их на рабочую БД. В GitHub Actions тесты выполняются на Python 3.11 и 3.13 с отдельным PostgreSQL-сервисом.

CI устанавливает зависимости из `requirements.lock` с проверкой SHA-256-хешей и
запускает `pip-audit`. Диапазоны прямых зависимостей редактируются в
`requirements.txt`, после чего lock-файл нужно пересоздать через `pip-compile`.

CI также измеряет RSS реального Pillow-рендеринга на детерминированных
изображениях в памяти, без сетевых запросов. Локальный запуск:

```powershell
python tests/manual/run_pillow_rss_test.py --iterations 80 --cache-mb 64
```

### Импорт старой SQLite-базы

```powershell
python scripts/migrate_sqlite_to_postgres.py --sqlite "C:\path\steam_bot.sqlite3"
```

Перед импортом останови старого бота, сделай резервную копию SQLite и проверь настройки PostgreSQL. Скрипт переносит пять таблиц, временные метки и счётчики. Рабочая версия бота использует только PostgreSQL.

## Структура проекта

```text
main.py                 Запуск и завершение приложения
src/steam_logics/       Steam API, HTML, кэш, очередь и рендерер
src/telegram_logics/    Telegram-обработчики и middleware
src/database_logics/    PostgreSQL-репозиторий
src/resources/          Шрифты, флаги, изображения и значки
scripts/                Миграция SQLite → PostgreSQL
tests/                  Автоматические и ручные тесты
compose.yaml            Опциональный PostgreSQL в Docker
```

## Ограничения и лицензирование

- Проект не связан с Valve или Telegram и не является официальным продуктом Steam.
- Для приватных профилей и при ограничениях Steam API часть сведений может отсутствовать.
- Бот хранит Telegram ID, историю обращений и отдельные метаданные Steam-профилей; учитывай это перед публичным размещением.
- **Перед открытием исходников** проверь права на распространение шрифтов, изображений и других сторонних ресурсов. Лицензию исходного кода нужно определить отдельно: открытость репозитория сама по себе не разрешает повторное использование кода.
