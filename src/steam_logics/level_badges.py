"""Canonical Steam Community level badge sprite locations."""

_LEVEL_ASSET_ROOT = (
    "https://community.akamai.steamstatic.com/"
    "public/shared/images/community"
)

_EARLY_LEVEL_SPRITES = {
    100: "levels_hexagons.png",
    200: "levels_shields.png",
    300: "levels_books.png",
    400: "levels_chevrons.png",
    500: "levels_circle2.png",
    600: "levels_angle.png",
    700: "levels_flag.png",
    800: "levels_wings.png",
    900: "levels_arrows.png",
    1000: "levels_crystals.png",
    1100: "levels_space.png",
    1200: "levels_waterelement.png",
    1300: "levels_fireelement.png",
    1400: "levels_earthelement.png",
    1500: "levels_airelement_1-2.png",
    1600: "levels_airelement_3-4.png",
    1700: "levels_airelement_5-6.png",
    1800: "levels_airelement_7-8.png",
    1900: "levels_airelement_9-10.png",
}


def level_badge_bucket(level: int) -> int:
    """Return the 100-level Steam sprite bucket for a profile level."""
    if level < 100:
        return 0
    return min((level // 100) * 100, 5200)


def level_badge_url(level: int) -> str:
    """Return the official Steam sprite URL, or an empty string below level 100."""
    bucket = level_badge_bucket(level)
    if not bucket:
        return ""

    filename = _EARLY_LEVEL_SPRITES.get(bucket)
    if filename is None and 2000 <= bucket <= 3900:
        families = ("geo", "mandala", "spiro", "patterns")
        family_index = (bucket - 2000) // 500
        pair_index = ((bucket - 2000) % 500) // 100
        filename = (
            f"levels_{families[family_index]}_"
            f"{pair_index * 2 + 1}-{pair_index * 2 + 2}.png?v=2"
        )
    elif filename is None and 4000 <= bucket <= 4400:
        filename = f"levels_shapes_{(bucket - 4000) // 100 + 1}.png?v=2"
    elif filename is None and 4500 <= bucket <= 4900:
        filename = f"levels_grunge_{(bucket - 4500) // 100 + 1}.png?v=2"
    elif filename is None and 5000 <= bucket <= 5200:
        filename = f"levels_halftone_{(bucket - 5000) // 100 + 1}.png?v=2"

    return f"{_LEVEL_ASSET_ROOT}/{filename}" if filename else ""
