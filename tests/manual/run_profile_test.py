from pathlib import Path
import sys
import time


PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.config import get_default_steam_profile
from src.steam_logics.profile_service import cleanup_generated_images, generate_profile_image, save_profile_image


USER_INPUT = sys.argv[1] if len(sys.argv) > 1 else get_default_steam_profile()
OUTPUT_DIR = PROJECT_ROOT / "src" / "generated"


def make_output_path(user_input: str) -> Path:
    safe_name = "".join(char if char.isalnum() else "_" for char in user_input.strip())
    safe_name = safe_name.strip("_") or "steam_profile"
    return OUTPUT_DIR / f"{safe_name}.png"


def main():
    started_at = time.perf_counter()

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    removed = cleanup_generated_images(OUTPUT_DIR, max_age_hours=24, max_total_mb=500)

    steam_id, steam_api, image = generate_profile_image(USER_INPUT)
    output_path = make_output_path(USER_INPUT)

    print(f"input: {USER_INPUT}")
    print(f"steam_id: {steam_id}")
    print(f"profile: {steam_api.get_personaname()}")
    print(f"level: {steam_api.get_level()}")
    print(f"games_count: {steam_api.get_games_count()}")
    print(f"last_online: {steam_api.get_last_online_text()}")
    print(f"profile_background: {'custom' if steam_api.get_profile_background_url() else 'fallback'}")
    featured_badge = steam_api.get_featured_badge()
    print(f"featured_badge: {featured_badge.name if featured_badge else 'none'}")
    ban_status = steam_api.get_ban_status()
    if ban_status is None:
        print("ban_status: unknown")
    else:
        print(
            "ban_status: "
            f"vac={ban_status.vac_bans}, "
            f"game={ban_status.game_bans}, "
            f"trade={ban_status.economy_ban}, "
            f"community={ban_status.community_banned}"
        )
    print(f"recent_count: {len(steam_api.get_recent_games())}")
    print(f"cleanup_removed: {removed}")

    save_profile_image(image, output_path)

    print(f"saved: {output_path.resolve()}")
    print(f"elapsed: {time.perf_counter() - started_at:.2f} sec")


if __name__ == "__main__":
    main()
