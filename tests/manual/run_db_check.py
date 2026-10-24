import asyncio
from pathlib import Path
import sys


PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.config import get_database_url
from src.database_logics.database import steam_user_repository


async def main():
    rows = await steam_user_repository.fetch_recent_users(limit=20)
    await steam_user_repository.close()

    print("database: PostgreSQL")
    if not rows:
        print("steam_users: empty")
        return

    print("steam_users:")
    for row in rows:
        print(
            f"- steam_id={row['steam_id']} "
            f"name={row['last_known_personaname']} "
            f"level={row['last_known_level']} "
            f"games={row['last_known_games_count']} "
            f"steam_created_at={row['steam_created_at']} "
            f"first_seen_at={row['first_seen_at']} "
            f"last_seen_at={row['last_seen_at']} "
            f"profile_update={row['last_profile_update_at']} "
            f"last_render={row['last_successful_render_at']} "
            f"render_ms={row['last_render_elapsed_ms']}"
        )


if __name__ == "__main__":
    asyncio.run(main())
