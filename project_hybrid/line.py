"""Racing lines: where in its lane the car should be, in every part of every section.

The idea of the classic line: wide before the curve, close to the inside in the middle
(the apex), and wide again at the exit. That makes the curve rounder.

IMPORTANT: the car does not report where it is across the lane. So this is steering
without feedback. Lane keeping stays on at full strength and pulls the car back to the
middle. A small, constant steering value works against it, and the car should settle a
bit off the middle. How far is unknown, and has to be tried out on the real car.

Places across the lane go from -1 (left) over 0 (middle) to 1 (right).
"""

from dataclasses import dataclass

from project_hybrid.tiles import TileType
from project_hybrid.trackmap import Section

MAX_LINE_STEER = 60  # of 127; a hard limit, whatever the dashboard asks for
MIN_LINE_STEER = 5
DEFAULT_LINE_STEER = 25

# The steering value changes by at most this much per command (every 45 ms).
MAX_STEER_CHANGE = 10

# On a straight, as shares of its length:
BACK_IN_MIDDLE = 0.3  # after a curve, the car is back in the middle from here on
GO_WIDE_FROM = 0.55  # here it starts to move over for the next curve ...
WIDE_FROM = 0.85  # ... and from here on it is there


@dataclass(frozen=True)
class LineShape:
    """Places around a curve: 1 is the inside, -1 the outside, 0 the middle."""

    entry: float
    apex: float
    exit: float
    apex_from: float  # the part of the curve in which the car stays at the apex
    apex_to: float


LINES: dict[str, LineShape | None] = {
    "centre": None,  # no steering at all
    "racing line": LineShape(entry=-1, apex=1, exit=-1, apex_from=0.35, apex_to=0.6),
    "late apex": LineShape(entry=-1, apex=1, exit=-1, apex_from=0.6, apex_to=0.75),
    "inside": LineShape(entry=0.5, apex=1, exit=0.5, apex_from=0.15, apex_to=0.85),
}
DEFAULT_LINE = "centre"


@dataclass(frozen=True)
class LineChoice:
    name: str = DEFAULT_LINE
    steer: int = DEFAULT_LINE_STEER  # for a place at the edge of the lane

    def __post_init__(self):
        if self.name not in LINES:
            raise ValueError(f"there is no line {self.name!r}")
        if type(self.steer) is not int or not MIN_LINE_STEER <= self.steer <= MAX_LINE_STEER:
            raise ValueError(f"steer must be from {MIN_LINE_STEER} to {MAX_LINE_STEER}")

    @classmethod
    def from_key(cls, key: str) -> "LineChoice":
        """The opposite of key. ValueError if it is not valid."""
        name, _, steer = key.partition(", steering ")
        return cls(name, int(steer) if steer else DEFAULT_LINE_STEER)

    @property
    def key(self) -> str:
        """Speeds and limits are stored for each of these, because they depend on the line."""
        return self.name if LINES[self.name] is None else f"{self.name}, steering {self.steer}"


class LinePlan:
    """One line for one track."""

    def __init__(self, sections: list[Section], tiles: dict[int, TileType], choice: LineChoice):
        self._shape = LINES[choice.name]
        # -1 left curve, 1 right curve, 0 straight or a curve of unknown direction
        self._turns = [tiles[s.tile].turn if s.tile in tiles else 0 for s in sections]

    def place(self, index: int, progress: float) -> float:
        """Where the car should be across the lane. progress: 0 to 1 in this section."""
        turn = self._turns[index]
        start, end = self._border(index - 1), self._border(index)
        if turn:
            shape, amount = self._curve(index)
            inside = turn * shape.apex * amount
            points = [(0, start), (shape.apex_from, inside), (shape.apex_to, inside), (1, end)]
        else:
            points = [(0, start), (BACK_IN_MIDDLE, 0), (GO_WIDE_FROM, 0), (WIDE_FROM, end), (1, end)]
        return _between(points, progress)

    def _curve(self, index: int) -> tuple[LineShape, float]:
        """The line in this curve, and how much of it: 0 is the middle, 1 all of it."""
        return self._shape or LINES["racing line"], 1.0 if self._shape else 0.0

    def _border(self, index: int) -> float:
        """The place where a section ends and the next one begins."""
        after = (index + 1) % len(self._turns)
        turn, following = self._turns[index], self._turns[after]
        if following:
            shape, amount = self._curve(after)
            if turn == following:
                return turn * shape.apex * amount  # one long curve: stay inside
            return following * shape.entry * amount
        if not turn:
            return 0.0
        shape, amount = self._curve(index)
        return turn * shape.exit * amount


def _between(points: list[tuple[float, float]], position: float) -> float:
    """Straight lines from point to point."""
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        if position <= x1:
            return y0 + (y1 - y0) * (position - x0) / (x1 - x0)
    return points[-1][1]


def limit_change(before: int, wanted: int, most: int = MAX_LINE_STEER) -> int:
    """The next steering value: on the way to the wanted one, but not abruptly."""
    wanted = max(-most, min(most, wanted))
    return max(before - MAX_STEER_CHANGE, min(before + MAX_STEER_CHANGE, wanted))
