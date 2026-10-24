from pathlib import Path
import sys
from urllib.request import Request, urlopen


ROOT_DIR = Path(__file__).resolve().parents[1]
LEVELS_DIR = ROOT_DIR / "src" / "resources" / "levels"
USER_AGENT = "steam-bot-level-badge-downloader/1.0"

sys.path.insert(0, str(ROOT_DIR))

from src.resources.levels import links


def iter_level_urls():
    for name in sorted(vars(links), key=_level_sort_key):
        if not name.startswith("lvl_"):
            continue
        url = getattr(links, name)
        if isinstance(url, str) and url.startswith("https://"):
            yield name, url


def _level_sort_key(name: str) -> int:
    try:
        return int(name.split("_", 1)[1])
    except (IndexError, ValueError):
        return 0


def download_file(url: str, path: Path) -> bool:
    request = Request(url, headers={"User-Agent": USER_AGENT})
    last_error = None
    for _ in range(3):
        try:
            with urlopen(request, timeout=40) as response:
                data = response.read()
            break
        except OSError as error:
            last_error = error
    else:
        raise RuntimeError(f"Could not download {url}") from last_error

    if path.exists() and path.read_bytes() == data:
        return False

    path.write_bytes(data)
    return True


def main() -> None:
    LEVELS_DIR.mkdir(parents=True, exist_ok=True)

    downloaded = 0
    skipped = 0

    for name, url in iter_level_urls():
        output_path = LEVELS_DIR / f"{name}.png"
        if output_path.exists() and output_path.stat().st_size > 0:
            skipped += 1
            print(f"cached: {output_path.name}", flush=True)
            continue

        changed = download_file(url, output_path)
        if changed:
            downloaded += 1
            status = "downloaded"
        else:
            skipped += 1
            status = "cached"
        print(f"{status}: {output_path.name}", flush=True)

    print(f"done: downloaded={downloaded}, cached={skipped}")


if __name__ == "__main__":
    main()
