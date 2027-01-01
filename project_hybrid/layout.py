"""The real shape of the track, drawn from the pieces that the car drives over.

The car reports the code of every piece and counts them. A curve (0x03, 0x04) turns by 60
degrees: with that, the pieces from the log of our own track close to a loop without any gap.
For other curves the app measures how far the car turns: its sideways acceleration divided
by its speed is the speed of turning.

Coordinates are in cm: x to the right, y down, as on a screen. Angles are in degrees, and
positive ones turn right.
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass

from project_hybrid.protocol import Telemetry
from project_hybrid.tiles import TileType, is_straight
from project_hybrid.trackmap import START_TILE

PIECE_LENGTH = 36.0  # cm, in the middle of the track
NORMAL_ANGLE = 60  # of one curve piece
NORMAL_CODES = (0x03, 0x04)
STEP = 6.0  # cm between two points of the drawing

# Measuring the angle of unknown curves
SLOWEST = 35  # the acceleration is too small to measure below this speed
ENOUGH = 3  # passes
ROUND_TO = 15  # degrees
GRAVITY = 9.81

MAX_TRAIL = 80  # pieces; longer than any track, and then start/finish was not read


@dataclass(frozen=True)
class Shape:
    """One part of the track: a piece or a section."""

    angle: float
    length: float


def piece_angle(tile: int, tiles: dict[int, TileType], measured: dict[int, int]) -> float:
    """How far one piece turns. The side comes from the name in tiles.toml."""
    if tile == START_TILE or is_straight(tile, tiles):
        return 0
    known = tiles.get(tile)
    turn = known.turn if known else 0
    if known and known.angle is not None:
        return known.angle * turn
    if tile not in NORMAL_CODES and tile in measured:
        return measured[tile]
    return NORMAL_ANGLE * turn


def draw(shapes: Sequence[Shape], closed: bool) -> tuple[list[list[tuple[float, float]]], float]:
    """The middle of the track as a list of points for every shape, and the gap at the end in cm.

    closed: this is a whole lap. Small mistakes are spread over the lap, so that the ends meet.
    """
    bend = 1.0
    turned = sum(shape.angle for shape in shapes)
    if closed and turned:
        # A loop turns by 360 degrees, or by 0 if it is an 8.
        bend = round(turned / 360) * 360 / turned or 1.0
    paths, x, y, heading = [], 0.0, 0.0, 0.0
    for shape in shapes:
        steps = max(2, math.ceil(shape.length / STEP))
        path = [(x, y)]
        for _ in range(steps):
            turn = math.radians(shape.angle * bend) / steps
            # The straight way between two points of a circle is a bit shorter than the circle.
            way = shape.length / steps * (math.sin(turn / 2) / (turn / 2) if turn else 1)
            x += way * math.cos(heading + turn / 2)
            y += way * math.sin(heading + turn / 2)
            heading += turn
            path.append((x, y))
        paths.append(path)
    gap = math.hypot(x, y) if closed else 0.0
    if gap:
        total = sum(len(path) - 1 for path in paths)
        done = 0
        for path in paths:
            for step, (px, py) in enumerate(path):
                share = (done + step) / total
                path[step] = (px - x * share, py - y * share)
            done += len(path) - 1
    return [[(round(px, 1), round(py, 1)) for px, py in path] for path in paths], round(gap, 1)


class LiveMap:
    """Collects the pieces while the car drives, before the app knows the track."""

    def __init__(self, tiles: dict[int, TileType]):
        self.angles: dict[int, int] = {}  # measured, by tile code
        self._tiles = tiles
        self._sums: dict[int, tuple[float, int]] = {}  # angle and number of passes, by tile code
        self.restart()

    def restart(self) -> None:
        """The car may stand somewhere else now."""
        self.lap: list[int] | None = None  # the codes from start/finish to start/finish
        self._trail: list[int] = []  # the codes since the start, or since start/finish
        self._before: list[int] = []  # the codes before the car first came to start/finish
        self._first = True  # the car stood on this piece, and may still report an older one
        self._counter: int | None = None
        self._tile: int | None = None
        self._distance = self._angle = 0.0  # on this piece
        self._slow = False
        self._last: tuple[float, float] | None = None  # time and speed

    def on_data(self, telemetry: Telemetry, now: float) -> None:
        """Call for every notification."""
        if telemetry.speed is None or telemetry.pieces is None:
            return
        if self._last:
            seconds = min(now - self._last[0], 0.2)
            speed = (self._last[1] + telemetry.speed) / 2
            self._distance += speed * seconds
            if speed < SLOWEST:
                self._slow = True
            else:  # the unit of speed is 0.01 m/s, the one of acceleration 0.01 g
                self._angle -= math.degrees(telemetry.sideways * GRAVITY / speed * seconds)
        self._last = (now, telemetry.speed)
        if telemetry.tile is None:
            return
        if self._tile is None:
            self._tile, self._counter = telemetry.tile, telemetry.pieces
        elif telemetry.pieces != self._counter or telemetry.tile != self._tile:
            self._counter = telemetry.pieces
            self._next_piece(telemetry.tile)

    def _next_piece(self, tile: int) -> None:
        if not self._first:
            self._measure()
        self._first = False
        if tile == START_TILE:
            if self._trail and self._trail[0] == START_TILE:
                self.lap = self._trail
            else:
                self._before = self._trail
            self._trail = []
        self._trail.append(tile)
        del self._trail[:-MAX_TRAIL]
        if self.lap and self.lap[: len(self._trail)] != self._trail:
            # This lap is different, so show only what was really driven.
            self.lap, self._before = None, []
        self._tile = tile
        self._distance = self._angle = 0.0
        self._slow = False

    def _measure(self) -> None:
        if self._slow or not 0.7 < self._distance / PIECE_LENGTH < 1.7:
            return
        angle, passes = self._sums.get(self._tile, (0.0, 0))
        self._sums[self._tile] = angle, passes = angle + self._angle, passes + 1
        if passes >= ENOUGH:
            self.angles[self._tile] = round(angle / passes / ROUND_TO) * ROUND_TO

    def pieces(self) -> list[int]:
        return self.lap or self._before + self._trail

    def place(self) -> tuple[int, float] | None:
        """The piece the car is on, and how far along, 0 to 1."""
        if not self._trail:
            return None
        before = 0 if self.lap else len(self._before)
        return before + len(self._trail) - 1, min(1.0, self._distance / PIECE_LENGTH)
