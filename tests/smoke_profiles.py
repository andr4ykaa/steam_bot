import argparse
import json
from pathlib import Path

from PIL import Image, ImageDraw

from src.config import get_steam_api_key
from src.steam_logics.api import resolve_steam_id
from src.steam_logics.http_client import SteamRequestError, get_json
from src.steam_logics.profile_service import generate_profile_png_bytes


DEFAULT_PROFILES = (
    "https://steamcommunity.com/id/domdyn/",
    "https://steamcommunity.com/id/andr4yka1/",
)


def fetch_friend_ids(api_key: str, steam_id: str) -> list[str]:
    try:
        data = get_json(
            "https://api.steampowered.com/ISteamUser/GetFriendList/v1/",
            {"key": api_key, "steamid": steam_id, "relationship": "friend"},
            raise_errors=True,
        )
    except SteamRequestError:
        return []
    friends = data.get("friendslist", {}).get("friends", [])
    return sorted({str(friend.get("steamid", "")) for friend in friends if friend.get("steamid")})


def build_contact_sheet(images: list[tuple[str, Path]], destination: Path) -> None:
    if not images:
        return
    opened = [(label, Image.open(path).convert("RGB")) for label, path in images]
    width = max(image.width for _, image in opened)
    label_height = 34
    height = sum(image.height + label_height for _, image in opened)
    sheet = Image.new("RGB", (width, height), "#111827")
    draw = ImageDraw.Draw(sheet)
    y = 0
    for label, image in opened:
        draw.text((12, y + 8), label, fill="white")
        y += label_height
        sheet.paste(image, (0, y))
        y += image.height
    destination.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(destination, format="PNG", optimize=True)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--friends-per-profile", type=int, default=2)
    parser.add_argument("profiles", nargs="*", default=DEFAULT_PROFILES)
    args = parser.parse_args()

    api_key = get_steam_api_key()
    args.output.mkdir(parents=True, exist_ok=True)
    candidates: list[tuple[str, str]] = []
    for profile in args.profiles:
        steam_id = resolve_steam_id(api_key, profile)
        candidates.append((f"root:{profile}", steam_id))
        friend_ids = fetch_friend_ids(api_key, steam_id)
        for friend_id in friend_ids[: max(args.friends_per_profile * 5, args.friends_per_profile)]:
            candidates.append((f"friend-of:{steam_id}", friend_id))

    rendered: list[tuple[str, Path]] = []
    failures: list[dict[str, str]] = []
    friend_successes: dict[str, int] = {}
    seen: set[str] = set()
    for relation, profile_input in candidates:
        if profile_input in seen:
            continue
        if relation.startswith("friend-of:"):
            root_id = relation.split(":", 1)[1]
            if friend_successes.get(root_id, 0) >= args.friends_per_profile:
                continue
        try:
            steam_id, steam_api, png_bytes = generate_profile_png_bytes(profile_input, api_key)
            destination = args.output / f"{len(rendered) + 1:02d}_{steam_id}.png"
            destination.write_bytes(png_bytes)
            label = f"{relation} | {steam_api.get_personaname()} | {steam_id}"
            rendered.append((label, destination))
            seen.add(steam_id)
            if relation.startswith("friend-of:"):
                root_id = relation.split(":", 1)[1]
                friend_successes[root_id] = friend_successes.get(root_id, 0) + 1
        except Exception as error:
            failures.append(
                {"relation": relation, "input": profile_input, "error": f"{type(error).__name__}: {error}"}
            )

    contact_sheet = args.output / "contact_sheet.png"
    build_contact_sheet(rendered, contact_sheet)
    manifest = {
        "rendered": [{"label": label, "path": str(path)} for label, path in rendered],
        "failures": failures,
        "contact_sheet": str(contact_sheet) if rendered else "",
    }
    (args.output / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(manifest, ensure_ascii=True))


if __name__ == "__main__":
    main()
