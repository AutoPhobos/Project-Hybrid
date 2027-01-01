"""Several cars on the same track: where they are, and how they keep apart.

The cars can't see each other. But each one knows its place on the map, so the one
behind can slow down in time. The places are estimates, so this avoids most
collisions, not all.
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass

from project_hybrid.protocol import ASSIST_HIGH

PIECE = 36.0  # length of one piece of track in the unit of racer.py, about 1 cm
CAR = 15.0  # a car is a bit shorter than this

# A car that follows gets at least this share of the learning throttle, so it keeps moving.
SLOWEST_SHARE = 0.7
# At the side of the track, a car holds much less speed in curves than in the middle: on the real
# track it went wrong at 56 to 70, where 90 was fine in the middle. All 35 passes at 45 to 55 went well.
SIDE_SPEED = 50

GENTLE = 0.4  # slowing down behind another car: this share of braking in settings.toml


@dataclass(frozen=True)
class Position:
    number: int  # of the car
    tiles: tuple[int, ...]  # the layout it drives on
    place: float  # pieces of track since start/finish
    lap: int  # pieces of track in one lap
    speed: float
    learned: float = 1.0  # the average speed in a lap that this car has learned
    standing: bool = False  # it reports no tiles any more, so it probably lies there


@dataclass(frozen=True)
class Orders:
    """What a car has to do because of the others. The default is: drive as if alone."""

    ceiling: float | None = None  # not faster than this
    pace: float = 1.0  # this share of the speeds the car has learned
    curve_speed: float | None = None  # not faster than this in curves
    practise: bool = True  # False: only use speeds that have worked, and learn nothing
    strength: int | None = None  # steering for a place at the side. None: see LineChoice.steer
    place: float | None = None  # where in the lane, -1 left to 1 right. None: on the racing line
    assist: int = ASSIST_HIGH
    roll: int | None = None  # throttle until the car knows its place. None: the learning throttle
    stop: str | None = None  # the reason, if it is over


def ceiling(
    me: Position | None,
    others: Sequence[Position | None],
    min_gap: float,
    learn_throttle: int,
    braking: float,
) -> float | None:
    """The highest speed this car may have because of the others. None = no restriction.

    A position of None means that the car does not know its place yet.
    """
    if me is None:
        return None  # it drives slowly anyway
    if None in others:
        return learn_throttle  # an unknown slow car is somewhere on the track
    allowed = None
    for other in others:
        if other.tiles != me.tiles:
            continue  # on another track
        if other.place == me.place and me.number < other.number:
            continue  # side by side: one of them has to go first
        gap = (other.place - me.place) % me.lap * PIECE
        if other.standing:
            speed = follow(gap, CAR * 3, 0, braking)
        else:
            keep = CAR + min_gap * other.speed
            speed = max(follow(gap, keep, other.speed, braking), learn_throttle * SLOWEST_SHARE)
        allowed = speed if allowed is None else min(allowed, speed)
    return allowed


def follow(gap: float, keep: float, speed_ahead: float, braking: float) -> float:
    """The speed from which a car gets down to speed_ahead gently, until only the gap `keep` is left.

    There is no step in it: a car that comes closer gets slower little by little.
    """
    if gap < keep:
        return speed_ahead * max(0.5, gap / keep)
    return math.sqrt(speed_ahead**2 + 2 * braking * GENTLE * (gap - keep))
