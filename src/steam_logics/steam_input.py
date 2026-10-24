import re
import urllib.parse
from dataclasses import dataclass
from typing import Literal


STEAM_ID_RE = re.compile(r"\b7656119\d{10}\b")


@dataclass(frozen=True)
class ParsedSteamInput:
    kind: Literal["steam_id", "vanity"]
    value: str

    @property
    def is_steam_id(self) -> bool:
        return self.kind == "steam_id"


def parse_steam_input(value: str) -> ParsedSteamInput:
    value = (value or "").strip()
    if not value:
        raise ValueError("Steam ID or nickname is empty")

    steam_id_match = STEAM_ID_RE.search(value)
    if steam_id_match:
        return ParsedSteamInput("steam_id", steam_id_match.group(0))

    parsed = urllib.parse.urlparse(value)
    if parsed.netloc:
        path_parts = [urllib.parse.unquote(part) for part in parsed.path.split("/") if part]
        lowered = [part.lower() for part in path_parts]

        for marker in ("id", "profiles"):
            if marker not in lowered:
                continue
            marker_index = lowered.index(marker)
            if marker_index + 1 >= len(path_parts):
                continue
            candidate = path_parts[marker_index + 1].strip()
            if not candidate:
                continue
            if marker == "profiles":
                steam_id_match = STEAM_ID_RE.search(candidate)
                if steam_id_match:
                    return ParsedSteamInput("steam_id", steam_id_match.group(0))
            return ParsedSteamInput("vanity", candidate)

        vanity = path_parts[-1].strip() if path_parts else ""
    else:
        vanity = value.rstrip("/").split("/")[-1].strip()

    vanity = vanity.lstrip("@").strip()
    if not vanity:
        raise ValueError(f"Could not resolve Steam nickname from: {value}")

    return ParsedSteamInput("vanity", vanity)
