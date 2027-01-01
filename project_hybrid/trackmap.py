"""The track map: laps as the car reports them, and the learned layout as a JSON file.

A lap goes from start/finish to start/finish. It is a list of sections: a section
is a stretch where the tile code stays the same. Identical pieces in a row are one
section, because the car may not report them separately.
"""

import json
import math
from collections.abc import Iterator
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from statistics import median

START_TILE = 0x01

# How different the timing of a section may be for two laps to count as the same track.
MAX_DIFFERENCE = 0.25  # as a share of the section
MAX_DIFFERENCE_SECONDS = 0.25  # short sections are measured less exactly

# A car that uses the map of another one starts with this share of its speeds. Two cars of the same
# kind can hold very different speeds in curves, and flying off takes longer than a few more laps.
OTHER_CAR_SHARE = 0.6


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
    """Finds out where on a known track the car is, from the order and length of the sections.

    So the car does not need a slow lap after every start. Every section the car could be in has
    a number of mistakes: how many tiles were misread or missed if the car really is there. The
    place is clear when all others need more mistakes.
    """

    def __init__(self, sections: "list[Section]", entered: bool = False):
        """entered: the first tile comes from driving onto it, not from standing somewhere on it."""
        self._sections = sections
        self._complete = entered  # the car drives through the current section from its beginning
        self._mistakes: dict[int, float] | None = None  # by section the car could be in
        self._tiles_read = 0

    def on_tile(self, tile: int, distance: float | None = None) -> int | None:
        """Call when the tile changes. Returns the section as soon as the place is clear.

        distance: how far the car has driven on the tile before.
        """
        count = len(self._sections)
        self._tiles_read += 1
        if self._mistakes is None:
            # The first tile. This is not enough yet: we need to know when it entered a section.
            # The car may also still report the tile that it read before somebody moved it.
            self._mistakes = {i: self._strange(i, tile) for i in range(count)}
            return None
        if tile == START_TILE:
            return 0  # there is only one, and it is the most reliable tile
        before, self._mistakes = self._mistakes, {}
        for index, mistakes in before.items():
            length = self._sections[index].length
            for skipped in (0, 1):  # 1: the tile of one section was not read at all
                target = (index + 1 + skipped) % count
                total = mistakes + skipped + self._strange(target, tile)
                if distance is not None and not self._fits(length, distance):
                    total += 1
                self._mistakes[target] = min(total, self._mistakes.get(target, total))
                length += self._sections[target].length
        self._complete = True
        best, second = sorted(self._mistakes, key=self._mistakes.get)[:2]
        clear = self._mistakes[best] + 1 <= self._mistakes[second]
        # A place where the last tile does not fit is never clear.
        return best if clear and self._sections[best].tile == tile else None

    def _strange(self, index: int, tile: int) -> int:
        return 0 if self._sections[index].tile == tile else 1

    def _fits(self, length: float, distance: float) -> bool:
        if distance > length * (1 + LOCATE_TOLERANCE):
            return False
        return not self._complete or distance > length * (1 - LOCATE_TOLERANCE)

    @property
    def failed(self) -> bool:
        """This is not the known track."""
        if self._mistakes is None:
            return False
        return min(self._mistakes.values()) > MAX_MISTAKES or self._tiles_read > 2 * len(self._sections)


LOCATE_TOLERANCE = 0.35
MAX_MISTAKES = 3
FIRST_BRAKE_MARGIN = 1.3  # careful, until the car has shown that it can brake later
LOWEST_BRAKE_MARGIN = 1.0
VERSION = 3


@dataclass
class Section:
    tile: int
    duration: float  # seconds at learn_throttle
    pieces: int  # ESTIMATE of how many identical pieces this is, from the timing
    speed: int  # throttle for this section in race mode
    length: float  # speed x seconds, measured on the last pass, see racer.py
    seconds: float  # how long the last pass took
    limit: int | None = None  # the car left the track here: never faster than this again
    clean: int | None = None  # the highest speed that it was passed with cleanly
    passes: int = 0  # clean passes at the current limit
    too_fast: int | None = None  # the throttle with which the car left the track here
    # The car brakes this many times more gently, and so earlier, than braking in settings.toml.
    brake_margin: float = FIRST_BRAKE_MARGIN
    brake_minimum: float = LOWEST_BRAKE_MARGIN  # lower than this was too late


# What belongs to one racing line, see line.py
LINE_FIELDS = ("speed", "limit", "clean", "too_fast", "passes", "brake_margin", "brake_minimum")
HOTLAP = "hotlap"  # the name of the line that is different in every curve, see hotlap.py
NEW_LINE_SHARE = 0.8  # a line that was never driven starts with this share of the speeds


@dataclass
class TrackMap:
    sections: list[Section]
    learn_throttle: int
    file_name: str
    best_lap: float | None = None  # seconds
    version: int = VERSION
    line: str = "centre"  # the speeds and limits in the sections were found with this line
    other_lines: dict[str, dict] = field(default_factory=dict)  # the same for the other lines
    angles: dict[int, int] = field(default_factory=dict)  # measured degrees by tile code, see layout.py
    exits: int = 0  # so often in a row the car left this track without a complete lap in between
    recipes: list[dict] = field(default_factory=list)  # the line in every section for hotlaps, see hotlap.py
    hotlap_from: float | None = None  # the best lap of the training when these lines were begun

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
                length=round(duration * learn_throttle, 2),
                seconds=round(duration, 3),
            )
            for tile, duration in zip(a.tiles, durations)
        ]
        return cls(sections, learn_throttle, f"track_{datetime.now():%Y-%m-%d_%H-%M-%S}.json")

    def use_line(self, line: str) -> None:
        """Change to the speeds and limits of another racing line, and keep the ones of this."""
        if line == self.line:
            return
        self.other_lines[self.line] = {
            "best_lap": self.best_lap,
            "sections": [{name: getattr(s, name) for name in LINE_FIELDS} for s in self.sections],
        }
        self.line = line
        saved = self.other_lines.pop(line, None)
        self.best_lap = saved["best_lap"] if saved else None
        for index, section in enumerate(self.sections):
            if saved:
                for name in LINE_FIELDS:
                    setattr(section, name, saved["sections"][index][name])
            else:
                slower = round((section.clean or section.speed) * NEW_LINE_SHARE)
                section.speed = max(self.learn_throttle, min(slower, section.speed))
                section.limit = section.clean = section.too_fast = None
                section.passes = 0

    def copy_line(self, line: str) -> None:
        """Begin another line with the speeds and limits of this one, and keep both."""
        for section in self.sections:
            section.speed = min(section.clean or section.speed, section.speed)  # nothing untested
        now = self.line
        self.other_lines.pop(line, None)
        self.other_lines[now] = {
            "best_lap": self.best_lap,
            "sections": [{name: getattr(s, name) for name in LINE_FIELDS} for s in self.sections],
        }
        self.line, self.best_lap = line, None

    def best_laps(self) -> dict[str, float]:
        """Seconds per racing line."""
        laps = {line: saved["best_lap"] for line, saved in self.other_lines.items()}
        return {line: lap for line, lap in {**laps, self.line: self.best_lap}.items() if lap is not None}

    def as_lap(self) -> Lap:
        return Lap(
            tuple(section.tile for section in self.sections),
            tuple(section.duration for section in self.sections),
        )


class TrackStore:
    """The learned tracks of one car, one JSON file each.

    Every car has its own folder, because every car has its own limits. Layouts that
    another car has learned can be used too, with more careful speeds.
    """

    def __init__(self, folder: Path, car_id: str, slowest: int):
        """slowest: no section gets less throttle than this."""
        self._all_cars = folder
        self.folder = folder / car_id
        self._slowest = slowest

    def save(self, track: TrackMap) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        path = self.folder / track.file_name
        # Write a second file first: a crash while writing must not destroy the old one.
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(asdict(track), indent=2), encoding="utf-8")
        temporary.replace(path)

    def find(self, lap: Lap) -> TrackMap | None:
        """The saved track with the layout of this lap."""
        for own, tracks in ((True, self._own_tracks()), (False, self._other_tracks())):
            for _, track in tracks:
                if same_layout(lap, track.as_lap()):
                    return track if own else self._careful_copy(track)
        return None

    def last_used(self) -> TrackMap | None:
        """The track that this car, or another one, drove on most recently."""
        own = next(self._own_tracks(), None)
        other = next(self._other_tracks(), None)
        if other and (own is None or other[0] > own[0]):
            return self.find(other[1].as_lap())
        return own[1] if own else None

    def _own_tracks(self) -> Iterator[tuple[int, TrackMap]]:
        # Before there was support for several cars, the files were one folder higher.
        return self._read([*self.folder.glob("track_*.json"), *self._all_cars.glob("track_*.json")])

    def _other_tracks(self) -> Iterator[tuple[int, TrackMap]]:
        paths = self._all_cars.glob("*/track_*.json")
        return self._read([path for path in paths if path.parent != self.folder])

    def _read(self, paths: list[Path]) -> Iterator[tuple[int, TrackMap]]:
        """Time of the last change, and track. The newest comes first."""
        dated = sorted(((path.stat().st_mtime_ns, path) for path in paths), reverse=True)
        for changed, path in dated:
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if data.get("version", 1) < VERSION:
                    _upgrade(data)
                sections = [Section(**section) for section in data["sections"]]
                track = TrackMap(
                    sections,
                    data["learn_throttle"],
                    path.name,
                    data["best_lap"],
                    VERSION,
                    data.get("line", "centre"),
                    data.get("other_lines", {}),
                    {int(code): angle for code, angle in data.get("angles", {}).items()},
                    data.get("exits", 0),
                    data.get("recipes", []),
                    data.get("hotlap_from"),
                )
                if track.recipes and len(track.recipes) != len(sections):
                    raise ValueError("the hotlap lines do not fit the track")
            except (ValueError, TypeError, KeyError):
                continue  # damaged, or from another version: the track gets learned again
            yield changed, track

    def _careful_copy(self, track: TrackMap) -> TrackMap:
        for section in track.sections:
            speed = round((section.clean or section.speed) * OTHER_CAR_SHARE)
            section.speed = max(speed, self._slowest)
            # The limits of another car say nothing about this one.
            section.limit = section.clean = section.too_fast = None
            section.passes = 0
        track.best_lap = None
        track.exits = 0
        track.other_lines = {}
        track.recipes, track.hotlap_from = [], None
        if track.line == HOTLAP:
            track.line = "centre"
        return track


def _upgrade(data: dict) -> None:
    """Make a file from an older version usable.

    Its limits can't be trusted: the car left the track because the throttle jumped and the
    wheels spun, but the curves got the blame. The lengths were estimated without the
    measured speed.
    """
    for section in data["sections"]:
        for name in ("measured_duration", "measured_throttle", "exits", "brake_margin", "brake_minimum"):
            section.pop(name, None)
        section["length"] = round(section["duration"] * data["learn_throttle"], 2)
        section.setdefault("seconds", section["duration"])
        section["limit"] = section["clean"] = section["too_fast"] = None
        section["passes"] = 0
    data["other_lines"] = {}
