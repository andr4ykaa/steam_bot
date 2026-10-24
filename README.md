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
- PostgreSQL-хранилище для Steam-профилей, Telegram-истории, пользователей и групп
- Служебные Telegram-логи: старт, новые пользователи, новые группы, успешные генерации и ошибки

## Поднятие своего инстанса и разработка

Следующие шаги нужны, если вы хотите запустить своего бота или редактировать код.

### Зависимости

- Python 3.11+
- Pip
- Git
- PostgreSQL 14+ (или Docker Compose для локального запуска)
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
DATABASE_URL=postgresql://steam_bot:change_this_password@127.0.0.1:5432/steam_bot
POSTGRES_PASSWORD=change_this_password
POSTGRES_POOL_MAX_SIZE=10
```

`DATABASE_URL` обязателен. `POSTGRES_PASSWORD` используется Docker Compose;
он должен совпадать с паролем пользователя в `DATABASE_URL`. Если меняете пароль
после первого запуска контейнера с volume, нужно изменить его также в самой БД
(`ALTER USER`) — переменная окружения не меняет пароль существующей БД.

Для локальной PostgreSQL (нужен установленный Docker Desktop или Docker Engine):

```shell
docker compose up -d postgres
```

PostgreSQL создаст пустую БД `steam_bot`, а бот создаст нужные таблицы при первом запуске.
Можно использовать и внешнюю PostgreSQL: создайте БД и пользователя с правами
на создание таблиц, замените `DATABASE_URL` на свои параметры; Docker не требуется.
Для удалённой БД используйте защищённое соединение и настройки SSL провайдера.

**Миграция старой SQLite базы, если хотите сохранить историю:**

1. Остановите прежнего бота и сохраните копию `src/database_logics/steam_bot.sqlite3` из исходного проекта.
2. Запустите новую PostgreSQL и заполните `.env`.
3. Выполните:

```shell
python scripts/migrate_sqlite_to_postgres.py --sqlite /path/to/steam_bot.sqlite3
```

В Windows укажите путь, например `--sqlite "C:\path\steam_bot.sqlite3"`.
Импорт охватывает все пять таблиц и сохраняет временные метки и счётчики.
Существующие строки PostgreSQL не перезаписываются, повторный запуск
не создаёт дубликаты. При ошибке импорт целиком откатывается.
Миграция использует `sqlite3` только для чтения старой базы: работающий бот
обращается **исключительно** к PostgreSQL.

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
  database_logics/   PostgreSQL-репозиторий, asyncpg pool, таблицы
  resources/         шрифты, флаги, emoticons, level badges
  steam_logics/      Steam API, HTML fallback, async pipeline, renderer
  telegram_logics/   aiogram routers, handlers, inline, callbacks, middleware
main.py              точка входа Telegram-бота
```

## Разработка

Основная runtime-логика лежит в `src/`. Локальные debug-скрипты, сгенерированные PNG, локальные файлы данных и виртуальные окружения исключены через `.gitignore`.

### Проверка PostgreSQL

```shell
python tests/manual/run_db_init.py
python tests/manual/run_db_check.py
```

Для выполнения интеграционных тестов (используйте **только тестовую БД**):

```shell
# Создайте отдельную пустую PostgreSQL-базу steam_bot_test
# Установите переменную PG_TEST_DATABASE_URL с ее адресом.
python -m unittest discover -s tests -p "test_*.py" -v
```

Бот не запускается без доступной PostgreSQL. `.env` и данные БД не добавляйте в Git.
