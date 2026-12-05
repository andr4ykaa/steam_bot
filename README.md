<div align="center">

# SteamPicBot

**Steam profiles → shareable Telegram cards.**

A self-hosted Telegram bot that turns public Steam profile data into a PNG card — with game activity, profile details and visual assets.

[![Tests](https://github.com/andr4ykaa/steam_bot/actions/workflows/tests.yml/badge.svg)](https://github.com/andr4ykaa/steam_bot/actions/workflows/tests.yml)
![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-asyncpg-4169E1?logo=postgresql&logoColor=white)
![aiogram](https://img.shields.io/badge/Telegram-aiogram%203-26A5E4?logo=telegram&logoColor=white)

**English** · [Русский](docs/README.ru.md)

</div>

## What it does

Give the bot a **SteamID64**, **custom profile URL/name**, or **Steam Community link**. It resolves the profile, requests available public data from Steam, composes the image, and sends it back to Telegram.

| For Telegram users | Under the hood |
| :-- | :-- |
| Profile cards as PNG images | Asynchronous Steam Web API client and HTML fallbacks |
| Private chats, group commands, inline queries | Bounded render queue, configurable concurrency and timeouts |
| Refresh button and recently viewed profiles | Single-flight deduplication and TTL caches |
| Profile level, badges, ban status and recent games when available | Pillow renderer with cached fonts and image assets |
| Per-user history | PostgreSQL storage using an `asyncpg` connection pool |

### Try it in Telegram

| Action | Example |
| :-- | :-- |
| Start a conversation | `/start` |
| Generate by SteamID or URL | Send a Steam profile URL as a message |
| Generate with a command | `/profile andr4yka1` |
| Generate in another chat | `@YourBotUsername andr4yka1` |
| Render again | Tap **Обновить** (Refresh) |
| View recent profiles | Tap **Последние 5** (Last 5) |
| Review stored data | `/privacy` |
| Delete account data | `/delete_me` |

> **Inline mode** needs to be enabled separately in [@BotFather](https://t.me/BotFather) using `/setinline`. The bot prepares the card before returning the inline result, so `/setinlinefeedback` is not required for generation. Replace `@YourBotUsername` with your bot's actual username.

## Architecture

![SteamPicBot architecture: request pipeline and data storage](docs/images/architecture.svg)

The bot has **five PostgreSQL tables**: `steam_users`, `telegram_users`, `telegram_chats`, `telegram_profile_history`, and `telegram_context_profile_history`. Tables are created on first startup. Identifiers are used by the application to associate profile history with users; the current schema does not declare foreign-key constraints.

<details>
<summary><b>Repository layout</b></summary>

```text
steam_bot/
├── main.py                    # startup and lifecycle
├── src/
│   ├── steam_logics/          # API, scraping, caching, queue, renderer
│   ├── telegram_logics/       # routers, handlers, callbacks, middleware
│   ├── database_logics/       # PostgreSQL repository
│   ├── resources/             # redistributable Noto font assets
│   └── config.py              # environment configuration
├── scripts/                   # one-time SQLite migration
├── tests/                     # unit and integration tests
├── docs/images/               # project-owned architecture diagrams
├── compose.yaml               # optional PostgreSQL container
└── .github/workflows/tests.yml
```

</details>

## Run your own instance

**Requirements:** Python 3.11+, PostgreSQL, a [Telegram bot token](https://t.me/BotFather), and a [Steam Web API key](https://steamcommunity.com/dev/apikey).

**1. Clone and install**

```bash
git clone https://github.com/andr4ykaa/steam_bot.git
cd steam_bot
python -m venv .venv
```

Activate the environment (`source .venv/bin/activate` on Linux/macOS, or `.venv\Scripts\Activate.ps1` in PowerShell), then:

```bash
python -m pip install --require-hashes -r requirements.lock
```

**2. Configure**

Copy `.env.example` to `.env` (`cp .env.example .env` on Linux/macOS or `Copy-Item .env.example .env` in PowerShell) and edit the values:

```dotenv
STEAM_API_KEY=your_steam_key
TELEGRAM_BOT_TOKEN=your_telegram_token
TELEGRAM_SERVICE_CHAT_ID=

POSTGRES_ADMIN_PASSWORD=change_this_admin_password
POSTGRES_APP_PASSWORD=change_this_app_password
DATABASE_URL=postgresql://steam_bot_app:change_this_app_password@127.0.0.1:5432/steam_bot
POSTGRES_POOL_MAX_SIZE=10
PRIVACY_CONTACT=@your_operator_username
```

Never commit `.env`. If your database password contains reserved URL characters such as `/`, `@` or `#`, percent-encode the password component of `DATABASE_URL`.

**3. Start PostgreSQL**

Choose **one** option:

- **Docker:** `docker compose up -d postgres` — launches a local database on `127.0.0.1:5432` using the credentials above.
- **Existing PostgreSQL server:** create a `steam_bot` database and a user with permission to create tables, then put the correct username, password, host and **port** in `DATABASE_URL`. You don't need Docker.

The Docker setup keeps `steam_bot` as the bootstrap administrator for backward
compatibility and creates a separate `steam_bot_app` runtime role without
superuser, database-creation or role-creation privileges. The bot must use only
the runtime role.

If the Docker volume was created by an older version, init scripts will not run
again automatically. Rename the old `POSTGRES_PASSWORD` variable to
`POSTGRES_ADMIN_PASSWORD` **without changing its value**, add a new
`POSTGRES_APP_PASSWORD`, and run the role migration once before updating
`DATABASE_URL`:

```bash
docker compose up -d postgres
docker compose exec postgres sh /docker-entrypoint-initdb.d/01-create-app-role.sh
```

The migration transfers ownership of SteamPicBot's existing tables, indexes and
owned sequences to `steam_bot_app`, because repository startup performs
idempotent schema migrations. It does not change unrelated tables in `public`.

> If PostgreSQL is already running on port 5432 (for example, another local PostgreSQL version), use that server with the correct URL or change the published port in `compose.yaml`. Don't run both on the same host port.

**4. Start the bot**

```bash
python main.py
```

The database schema is initialized automatically. Additional runtime settings
(render concurrency, sliding request quotas, retention periods, cache TTLs and
timeouts) are configurable through environment variables in `src/config.py`.
Public operators must review [PRIVACY.md](PRIVACY.md), set `PRIVACY_CONTACT`,
and keep personal data disabled in logs and service notifications unless a
separate disclosure is provided.

Bundled third-party components and their license texts are listed in
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). Steam/community images are
loaded at runtime and are not redistributed in this repository.

SteamPicBot source code is distributed under the [MIT License](LICENSE).

## Tests

```bash
python -m unittest discover -s tests -p "test_*.py" -v
python -m pytest
```

Database integration tests require **`PG_TEST_DATABASE_URL` pointing to a dedicated test database**. Without it, those tests are skipped. Do **not** set it to your production `DATABASE_URL`.

GitHub Actions runs the suite on **Python 3.11 and 3.13**, with a disposable PostgreSQL service.
CI installs the hash-locked `requirements.lock` file and audits it with
`pip-audit`. Edit direct dependency ranges in `requirements.txt`, then regenerate
the lock with `pip-compile --generate-hashes --output-file=requirements.lock requirements.txt`.

The workflow also runs a real-Pillow resident-memory gate with deterministic
in-memory images and no network access. Run the same gate locally with:

```bash
python tests/manual/run_pillow_rss_test.py --iterations 80 --cache-mb 64
```

## Migrating from SQLite

The live bot uses PostgreSQL only. SQLite is used solely by the optional one-time migration script for older installations.

1. Stop the old bot and back up its `.sqlite3` file.
2. Configure the new PostgreSQL database in `.env`.
3. Run:

```bash
python scripts/migrate_sqlite_to_postgres.py --sqlite /path/to/steam_bot.sqlite3
```

The importer handles all five tables and preserves stored timestamps and counters. Existing target rows are not overwritten. Run it against the intended database and keep a backup of the source.

## Notes & limitations

- This is a **self-hosted pet project**, not an official Steam product or a hosted service.
- Private profiles and Steam API restrictions can limit which fields are available; HTML fallback does not bypass privacy settings.
- The application stores Telegram identifiers, recent profile history, and selected Steam profile metadata in PostgreSQL under the retention policy described in [PRIVACY.md](PRIVACY.md).
- Source code is licensed under MIT. Bundled Noto fonts remain under OFL-1.1; runtime Steam/community content remains subject to its owners' terms.

<p align="center"><sub>Unofficial project. Not affiliated with or endorsed by Valve or Telegram.</sub></p>
