"""Load the editable list of track tile codes from config/tiles.toml."""

import tomllib
from dataclasses import dataclass
from pathlib import Path

from project_hybrid.protocol import NO_TILE

DEFAULT_PATH = Path(__file__).parent.parent / "config" / "tiles.toml"


@dataclass(frozen=True)
class TileType:
    code: int
    name: str
    kind: str  # "straight" or "curve"
    confirmed: bool  # True only after a check on the real track
    angle: int | None = None  # degrees that one piece turns; None: see layout.py

    @property
    def turn(self) -> int:
        """-1 for a left curve, 1 for a right curve, 0 for anything else. Taken from the name."""
        words = self.name.lower().split()
        if self.kind != "curve" or ("left" in words) == ("right" in words):
            return 0
        return -1 if "left" in words else 1


def load_tiles(path: Path = DEFAULT_PATH) -> dict[int, TileType]:
    """Read the config file. Raises ValueError with a clear message if an entry is wrong."""
    with open(path, "rb") as file:
        entries = tomllib.load(file)

    tiles: dict[int, TileType] = {}
    for key, entry in entries.items():
        try:
            code = int(key, 16)
        except ValueError:
            raise ValueError(f"{path}: [{key}] is not a hex code like [0x01]") from None
        if not 0 <= code < NO_TILE:
            raise ValueError(f"{path}: [{key}] must be between 0x00 and 0xFE")
        if code in tiles:
            raise ValueError(f"{path}: tile 0x{code:02X} is listed twice")
        if not isinstance(entry, dict) or not isinstance(entry.get("name"), str):
            raise ValueError(f'{path}: [{key}] needs a name, like name = "Straight"')
        if entry.get("kind") not in ("straight", "curve"):
            raise ValueError(f'{path}: [{key}] needs kind = "straight" or kind = "curve"')
        if not isinstance(entry.get("confirmed"), bool):
            raise ValueError(f"{path}: [{key}] needs confirmed = true or confirmed = false")
        angle = entry.get("angle")
        if angle is not None and not (type(angle) is int and 0 < angle <= 270):
            raise ValueError(f"{path}: [{key}] needs an angle from 1 to 270, or none at all")
        tiles[code] = TileType(code, entry["name"], entry["kind"], entry["confirmed"], angle)
    return tiles


def is_straight(code: int, tiles: dict[int, TileType]) -> bool:
    return code in tiles and tiles[code].kind == "straight"


def describe_tile(code: int | None, tiles: dict[int, TileType]) -> str:
    """Text for the log and the dashboard. Marks every name that is still a guess."""
    if code is None:
        return "no tile"
    tile = tiles.get(code)
    if tile is None:
        return f"0x{code:02X} unknown"
    return f"0x{code:02X} {tile.name}{'' if tile.confirmed else ' (unconfirmed)'}"
