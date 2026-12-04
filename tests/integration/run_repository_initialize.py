from __future__ import annotations

import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from src.database_logics.database import SteamUserRepository  # noqa: E402


async def main() -> None:
    repository = SteamUserRepository()
    try:
        initialized = await repository.initialize()
        if not initialized:
            raise RuntimeError("SteamUserRepository.initialize() returned false")
    finally:
        await repository.close()


if __name__ == "__main__":
    asyncio.run(main())
