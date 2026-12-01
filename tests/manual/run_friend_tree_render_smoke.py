from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
import time
from collections import deque
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

from PIL import Image, ImageDraw

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.config import get_steam_api_key
from src.steam_logics.api import resolve_steam_id
from src.steam_logics.http_client import SteamRequestError, get_json
from src.steam_logics.profile_service import generate_profile_png_bytes


@dataclass(frozen=True)
class TreeNode:
    steam_id: str
    parent_id: str | None
    depth: int


def fetch_friend_ids(api_key: str, steam_id: str) -> list[str]:
    data = get_json(
        "https://api.steampowered.com/ISteamUser/GetFriendList/v1/",
        {"key": api_key, "steamid": steam_id, "relationship": "friend"},
        raise_errors=True,
    )
    friends = data.get("friendslist", {}).get("friends", [])
    return sorted(
        {
            str(friend.get("steamid", ""))
            for friend in friends
            if friend.get("steamid")
        }
    )


def stable_sample(values: list[str], count: int, salt: str) -> list[str]:
    """Choose a deterministic, non-prefix-biased subset of Steam IDs."""

    def score(value: str) -> bytes:
        return hashlib.sha256(f"{salt}:{value}".encode()).digest()

    return sorted(values, key=score)[:count]


def discover_tree(
    api_key: str,
    root_id: str,
    *,
    max_depth: int,
    branch_factor: int,
    max_profiles: int,
    request_delay: float,
) -> tuple[list[TreeNode], list[dict[str, str]]]:
    nodes = [TreeNode(root_id, None, 0)]
    queue = deque(nodes)
    seen = {root_id}
    failures: list[dict[str, str]] = []

    while queue and len(nodes) < max_profiles:
        node = queue.popleft()
        if node.depth >= max_depth:
            continue

        try:
            friend_ids = fetch_friend_ids(api_key, node.steam_id)
        except SteamRequestError as error:
            failures.append(
                {
                    "steam_id": node.steam_id,
                    "depth": str(node.depth),
                    "error": f"{type(error).__name__}: {error}",
                }
            )
            time.sleep(request_delay)
            continue

        candidates = [steam_id for steam_id in friend_ids if steam_id not in seen]
        for friend_id in stable_sample(candidates, branch_factor, node.steam_id):
            child = TreeNode(friend_id, node.steam_id, node.depth + 1)
            nodes.append(child)
            queue.append(child)
            seen.add(friend_id)
            if len(nodes) >= max_profiles:
                break
        time.sleep(request_delay)

    return nodes, failures


def build_contact_sheets(
    rendered: list[dict[str, object]], output_dir: Path, *, page_size: int = 12
) -> list[str]:
    sheets: list[str] = []
    tile_width = 480
    image_height = 270
    label_height = 48
    columns = 3

    for page_index in range(math.ceil(len(rendered) / page_size)):
        page = rendered[page_index * page_size : (page_index + 1) * page_size]
        rows = math.ceil(len(page) / columns)
        sheet = Image.new(
            "RGB",
            (tile_width * columns, (image_height + label_height) * rows),
            "#111827",
        )
        draw = ImageDraw.Draw(sheet)

        for index, item in enumerate(page):
            column = index % columns
            row = index // columns
            x = column * tile_width
            y = row * (image_height + label_height)
            raw_label = (
                f"d{item['depth']} | {item['steam_id']} | {item['personaname']}"
            )
            label = raw_label.encode("ascii", errors="replace").decode("ascii")
            draw.text((x + 8, y + 8), label[:68], fill="white")
            with Image.open(str(item["path"])) as source:
                preview = source.convert("RGB")
                preview.thumbnail((tile_width, image_height), Image.Resampling.LANCZOS)
                paste_x = x + (tile_width - preview.width) // 2
                paste_y = y + label_height + (image_height - preview.height) // 2
                sheet.paste(preview, (paste_x, paste_y))

        path = output_dir / f"contact_sheet_{page_index + 1:02d}.jpg"
        sheet.save(path, format="JPEG", quality=88, optimize=True)
        sheet.close()
        sheets.append(str(path.resolve()))

    return sheets


def render_tree(
    api_key: str,
    nodes: list[TreeNode],
    output_dir: Path,
    *,
    request_delay: float,
) -> tuple[list[dict[str, object]], list[dict[str, str]]]:
    rendered: list[dict[str, object]] = []
    failures: list[dict[str, str]] = []

    for index, node in enumerate(nodes, start=1):
        started_at = time.perf_counter()
        try:
            steam_id, steam_api, png_bytes = generate_profile_png_bytes(
                node.steam_id, api_key
            )
            destination = output_dir / f"{index:03d}_d{node.depth}_{steam_id}.png"
            destination.write_bytes(png_bytes)
            with Image.open(destination) as image:
                image.verify()
            with Image.open(destination) as image:
                width, height = image.size

            rendered.append(
                {
                    **asdict(node),
                    "steam_id": steam_id,
                    "personaname": steam_api.get_personaname(),
                    "level": steam_api.get_level(),
                    "games_count": steam_api.get_games_count(),
                    "has_custom_background": bool(
                        steam_api.get_profile_background_url()
                    ),
                    "has_featured_badge": steam_api.get_featured_badge() is not None,
                    "width": width,
                    "height": height,
                    "png_bytes": len(png_bytes),
                    "elapsed_seconds": round(time.perf_counter() - started_at, 3),
                    "path": str(destination.resolve()),
                }
            )
            print(
                f"[{index:02d}/{len(nodes):02d}] OK d{node.depth} "
                f"{steam_id} {rendered[-1]['elapsed_seconds']:.3f}s"
            )
        except Exception as error:  # noqa: BLE001 - keep the sample running
            failure = {
                **{key: str(value) for key, value in asdict(node).items()},
                "error": f"{type(error).__name__}: {error}",
            }
            failures.append(failure)
            print(
                f"[{index:02d}/{len(nodes):02d}] FAIL d{node.depth} "
                f"{node.steam_id}: {failure['error']}"
            )
        time.sleep(request_delay)

    return rendered, failures


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Bounded live Steam friend-tree render smoke test."
    )
    parser.add_argument("root", nargs="?", default="andr4yka1")
    parser.add_argument("--max-depth", type=int, default=3)
    parser.add_argument("--branch-factor", type=int, default=3)
    parser.add_argument("--max-profiles", type=int, default=30)
    parser.add_argument("--request-delay", type=float, default=0.5)
    parser.add_argument(
        "--output",
        type=Path,
        default=PROJECT_ROOT / "artifacts" / "friend_tree_render_smoke",
    )
    args = parser.parse_args()

    if not 1 <= args.max_depth <= 4:
        parser.error("--max-depth must be between 1 and 4")
    if not 1 <= args.branch_factor <= 5:
        parser.error("--branch-factor must be between 1 and 5")
    if not 1 <= args.max_profiles <= 50:
        parser.error("--max-profiles must be between 1 and 50")
    if not 0.25 <= args.request_delay <= 10:
        parser.error("--request-delay must be between 0.25 and 10 seconds")
    return args


def main() -> None:
    args = parse_args()
    api_key = get_steam_api_key()
    root_id = resolve_steam_id(api_key, args.root)
    run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    output_dir = args.output / run_id
    output_dir.mkdir(parents=True, exist_ok=False)

    started_at = time.perf_counter()
    nodes, discovery_failures = discover_tree(
        api_key,
        root_id,
        max_depth=args.max_depth,
        branch_factor=args.branch_factor,
        max_profiles=args.max_profiles,
        request_delay=args.request_delay,
    )
    print(
        f"discovered={len(nodes)} root={root_id} depth={args.max_depth} "
        f"branch={args.branch_factor}"
    )

    rendered, render_failures = render_tree(
        api_key, nodes, output_dir, request_delay=args.request_delay
    )
    contact_sheets = build_contact_sheets(rendered, output_dir)
    elapsed = round(time.perf_counter() - started_at, 3)
    report = {
        "root_input": args.root,
        "root_steam_id": root_id,
        "limits": {
            "max_depth": args.max_depth,
            "branch_factor": args.branch_factor,
            "max_profiles": args.max_profiles,
            "request_delay": args.request_delay,
        },
        "summary": {
            "discovered": len(nodes),
            "rendered": len(rendered),
            "render_failures": len(render_failures),
            "friend_list_failures": len(discovery_failures),
            "elapsed_seconds": elapsed,
        },
        "tree": [asdict(node) for node in nodes],
        "rendered": rendered,
        "render_failures": render_failures,
        "friend_list_failures": discovery_failures,
        "contact_sheets": contact_sheets,
    }
    report_path = output_dir / "report.json"
    report_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(report["summary"], ensure_ascii=False))
    print(f"report={report_path.resolve()}")


if __name__ == "__main__":
    main()
