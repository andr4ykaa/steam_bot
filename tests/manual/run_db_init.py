import asyncio
from pathlib import Path
import sys


PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.config import get_database_url
from src.database_logics.database import steam_user_repository


async def main():
    initialized = await steam_user_repository.initialize()
    await steam_user_repository.close()

    if initialized:
        print("database: ready")
        print("PostgreSQL: initialized")
        print("table: steam_users")
    else:
        print("database: not initialized")


if __name__ == "__main__":
    asyncio.run(main())
