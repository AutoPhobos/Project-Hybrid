"""Keeps several cars apart on the same track.

The cars can't see each other. But each one knows its place on the map, so the one
behind can slow down in time. The places are estimates, so this avoids most
collisions, not all.
"""

from collections.abc import Sequence
from dataclasses import dataclass

# A car that follows gets at least this share of the learning throttle, so it keeps moving.
SLOWEST_SHARE = 0.7


@dataclass(frozen=True)
class Position:
    number: int  # of the car
    tiles: tuple[int, ...]  # the layout it drives on
    share: float  # of the lap, 0 to 1
    lap_time: float  # seconds
    throttle: int
    standing: bool = False  # it reports no tiles any more, so it probably lies there


def ceiling(
    me: Position | None, others: Sequence[Position | None], min_gap: float, learn_throttle: int
) -> int | None:
    """The most throttle this car may get because of the others. None = no restriction.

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
        if other.share == me.share and me.number < other.number:
            continue  # side by side: one of them has to go first
        gap = (other.share - me.share) % 1 * me.lap_time
        if gap >= min_gap:
            continue
        if other.standing:
            return 0
        following = other.throttle * max(0.5, gap / min_gap)
        following = round(max(following, learn_throttle * SLOWEST_SHARE))
        allowed = following if allowed is None else min(allowed, following)
    return allowed
