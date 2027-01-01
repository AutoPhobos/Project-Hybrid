"""The track map: laps as the car reports them, and the learned layout as a JSON file.

A lap goes from start/finish to start/finish. It is a list of sections: a section
is a stretch where the tile code stays the same. Identical pieces in a row are one
section, because the car may not report them separately.
"""

import json
import math
from collections.abc import Iterator
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from statistics import median

START_TILE = 0x01

# How different the timing of a section may be for two laps to count as the same track.
MAX_DIFFERENCE = 0.25  # as a share of the section
MAX_DIFFERENCE_SECONDS = 0.25  # short sections are measured less exactly


@dataclass(frozen=True)
class Lap:
    tiles: tuple[int, ...]
    durations: tuple[float, ...]  # seconds per section

    @property
    def time(self) -> float:
        return sum(self.durations)


class LapRecorder:
    """Turns tile readings into sections and laps."""

    def __init__(self):
        self._tile: int | None = None  # the section the car is in
        self._since = 0.0
        self.line_crossed_at = 0.0
        self._tiles: list[int] = []
        self._durations: list[float] = []
        self.lap_started = False  # False until the car has crossed the line once

    def discard(self) -> None:
        """Forget the running lap, and wait for the line again."""
        self.lap_started = False
        self._tiles, self._durations = [], []

    def on_tile(self, tile: int, now: float) -> Lap | None:
        """Call when the tile changes. Returns the lap if this change finished one."""
        if self.lap_started:
            self._tiles.append(self._tile)
            self._durations.append(now - self._since)
        # Only driving ONTO the start tile counts. Standing on it at the start does not.
        crossed_line = tile == START_TILE and self._tile is not None
        self._tile = tile
        self._since = now
        if not crossed_line:
            return None
        lap = Lap(tuple(self._tiles), tuple(self._durations)) if self.lap_started else None
        self.lap_started = True
        self.line_crossed_at = now
        self._tiles, self._durations = [], []
        return lap


def same_layout(a: Lap, b: Lap, max_difference: float = MAX_DIFFERENCE) -> bool:
    """Same tiles in the same order, and the sections are about equally long."""
    if a.tiles != b.tiles:
        return False
    # One of the laps may have been faster overall. The median ignores a single longer section.
    scale = median(x / y for x, y in zip(a.durations, b.durations))
    return all(
        math.isclose(x, y * scale, rel_tol=max_difference, abs_tol=MAX_DIFFERENCE_SECONDS)
        for x, y in zip(a.durations, b.durations)
    )


class Locator:
    """Finds out where on a known track the car is, from the order of the tiles.

    So the car does not need a slow lap after every start.
    """

    def __init__(self, tiles: tuple[int, ...]):
        self._tiles = tiles
        self._candidates: list[int] | None = None  # sections the car could be in

    def on_tile(self, tile: int) -> int | None:
        """Call when the tile changes. Returns the section as soon as only one is possible."""
        count = len(self._tiles)
        if self._candidates is None:
            # The first tile. The car stands somewhere in that section, so this is not
            # enough yet: we need to know when it entered one.
            self._candidates = [i for i in range(count) if self._tiles[i] == tile]
            return None
        following = [(i + 1) % count for i in self._candidates]
        self._candidates = [i for i in following if self._tiles[i] == tile]
        return self._candidates[0] if len(self._candidates) == 1 else None

    @property
    def failed(self) -> bool:
        """This is not the known track."""
        return self._candidates == []


@dataclass
class Section:
    tile: int
    duration: float  # seconds at learn_throttle
    pieces: int  # ESTIMATE of how many identical pieces this is, from the timing
    speed: int  # throttle for this section in race mode
    measured_duration: float  # seconds it took the last time ...
    measured_throttle: int  # ... and the throttle it was driven with
    limit: int | None = None  # the car left the track here: never faster than this again
    clean: int | None = None  # the highest speed that was part of a clean lap


@dataclass
class TrackMap:
    sections: list[Section]
    learn_throttle: int
    file_name: str
    best_lap: float | None = None  # seconds

    @classmethod
    def from_laps(cls, a: Lap, b: Lap, learn_throttle: int) -> "TrackMap":
        durations = [(x + y) / 2 for x, y in zip(a.durations, b.durations)]
        one_piece = durations[0]  # the start/finish piece is the ruler: there is only one
        sections = [
            Section(
                tile=tile,
                duration=round(duration, 3),
                pieces=max(1, round(duration / one_piece)),
                speed=learn_throttle,
                measured_duration=round(duration, 3),
                measured_throttle=learn_throttle,
            )
            for tile, duration in zip(a.tiles, durations)
        ]
        return cls(sections, learn_throttle, f"track_{datetime.now():%Y-%m-%d_%H-%M-%S}.json")

    def as_lap(self) -> Lap:
        return Lap(
            tuple(section.tile for section in self.sections),
            tuple(section.duration for section in self.sections),
        )


class TrackStore:
    """All learned tracks, one JSON file each."""

    def __init__(self, folder: Path):
        self.folder = folder

    def save(self, track: TrackMap) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        path = self.folder / track.file_name
        # Write a second file first: a crash while writing must not destroy the old one.
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(asdict(track), indent=2), encoding="utf-8")
        temporary.replace(path)

    def find(self, lap: Lap) -> TrackMap | None:
        """The newest saved track with the layout of this lap."""
        return next((track for track in self._tracks() if same_layout(lap, track.as_lap())), None)

    def last_used(self) -> TrackMap | None:
        """The track the car drove on most recently."""
        return next(self._tracks(), None)

    def _tracks(self) -> Iterator[TrackMap]:
        """All readable tracks, the one saved last comes first."""
        paths = self.folder.glob("track_*.json")
        for path in sorted(paths, key=lambda path: path.stat().st_mtime_ns, reverse=True):
            try:
                yield self._load(path)
            except (ValueError, TypeError, KeyError):
                continue  # damaged, or from another version: the track gets learned again

    @staticmethod
    def _load(path: Path) -> TrackMap:
        data = json.loads(path.read_text(encoding="utf-8"))
        sections = [Section(**section) for section in data["sections"]]
        return TrackMap(sections, data["learn_throttle"], path.name, data["best_lap"])
