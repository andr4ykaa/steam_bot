"""Build a source release from a clean tracked Git tree.

The builder refuses dirty worktrees and tracked runtime/private artifacts. It
never copies untracked workspace files into the release.
"""

from __future__ import annotations

import argparse
import subprocess
from pathlib import Path, PurePosixPath


PROJECT_ROOT = Path(__file__).resolve().parents[1]
FORBIDDEN_SUFFIXES = {".db", ".exe", ".sqlite", ".sqlite3"}
FORBIDDEN_NAMES = {".env"}
FORBIDDEN_PARTS = {".cache", "__pycache__", "generated"}


def forbidden_reason(path: str) -> str | None:
    normalized = PurePosixPath(path.replace("\\", "/"))
    lowered_parts = {part.lower() for part in normalized.parts}
    if normalized.name.lower() in FORBIDDEN_NAMES:
        return "environment/secrets file"
    if normalized.suffix.lower() in FORBIDDEN_SUFFIXES:
        return f"forbidden {normalized.suffix.lower()} artifact"
    if lowered_parts & FORBIDDEN_PARTS:
        return "runtime/generated directory"
    return None


def _git(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=PROJECT_ROOT,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


def tracked_files() -> list[str]:
    return [line for line in _git("ls-files").stdout.splitlines() if line]


def validate_tracked_tree(paths: list[str]) -> None:
    forbidden = [
        (path, forbidden_reason(path)) for path in paths if forbidden_reason(path)
    ]
    if forbidden:
        details = "\n".join(f"- {path}: {reason}" for path, reason in forbidden)
        raise SystemExit(f"Release blocked: forbidden tracked artifacts:\n{details}")


def require_clean_worktree() -> None:
    status = _git("status", "--porcelain").stdout
    if status:
        raise SystemExit(
            "Release blocked: worktree is not clean. Review and commit the intended source state first."
        )


def build_release(output: Path) -> None:
    paths = tracked_files()
    validate_tracked_tree(paths)
    require_clean_worktree()

    resolved_output = output.resolve()
    if resolved_output.exists():
        raise SystemExit(f"Release blocked: output already exists: {resolved_output}")
    resolved_output.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["git", "archive", "--format=zip", f"--output={resolved_output}", "HEAD"],
        cwd=PROJECT_ROOT,
        check=True,
    )
    print(f"Created {resolved_output} from {len(paths)} tracked files")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        type=Path,
        default=PROJECT_ROOT / "dist" / "steam_bot-source.zip",
    )
    parser.add_argument(
        "--check-only",
        action="store_true",
        help="Validate tracked paths without creating an archive or requiring a clean worktree.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    paths = tracked_files()
    validate_tracked_tree(paths)
    if args.check_only:
        print(f"Release path check passed for {len(paths)} tracked files")
        return
    build_release(args.output)


if __name__ == "__main__":
    main()
