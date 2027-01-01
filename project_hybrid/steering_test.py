"""Finds out how much steering moves a car to the side of the lane, and how far.

Two cars only fit next to each other if each one keeps to its side. But the car does not
report where it is across the track, and lane keeping pulls it back to the middle.

The trick: a car on the inside of a curve has a shorter way than one on the outside. In a
curve of 60 degrees, every centimetre to the side changes the way by about one centimetre.
So the car drives one lap steering to the right and one to the left, slowly, and the
difference between the curves shows how far apart the two lines are.
"""

import json
import math
from dataclasses import asdict, dataclass
from pathlib import Path

from project_hybrid.protocol import ASSIST_HIGH, ASSIST_MEDIUM
from project_hybrid.racer import Racer
from project_hybrid.traffic import Orders

RADIUS = 34.0  # cm, of a normal curve in the middle of the track
TEST_SPEED = 45  # a bit slower than in a battle
FIRST_STEER = 30  # some cars may react much more than ours
MAX_TEST_STEER = 120
WANTED = 2.7  # cm to the side. Two cars are then 5.4 cm apart, and each is about 4 cm wide
ENOUGH = 2.4  # cm. More is not much better: with the next step our real car left the track
HOPELESS = 0.8  # cm; if the strongest lane keeping allows no more than this at 100, weaken it
FILE_NAME = "steering.json"


@dataclass(frozen=True)
class SideSteering:
    """What the test has found for one car."""

    steer: int  # the steering value ...
    assist: int  # ... with this level of lane keeping ...
    offset: float  # ... moves the car so many cm to the side


class SteeringTest:
    """Create one at the start, and ask orders() before every command."""

    def __init__(self, turns: list[int], event=lambda text: None):
        """turns: for every section, -1 for a left curve, 1 for a right curve, 0 for others."""
        self.result: SideSteering | None = None
        self._turns = turns
        self._event = event
        self._assist = ASSIST_HIGH
        self._steer = FIRST_STEER
        self._side = 1
        self._best: SideSteering | None = None  # the widest so far
        self._passed = 0  # how much of racer.history belongs to the time before this lap
        self._right: dict[int, float] = {}  # lengths of the curves in the lap on the right

    def orders(self, racer: Racer | None) -> Orders:
        stop = None
        if racer and not racer.lost:
            # The first two sections don't count: the car is still on its way to the side.
            lap = racer.history[self._passed + 2 :]
            if len(lap) >= len(self._turns):
                self._passed = len(racer.history)
                stop = self._lap_done(dict(lap))
        place = float(self._side) if racer else 0.0
        return Orders(
            TEST_SPEED,
            practise=False,
            strength=self._steer,
            place=place,
            assist=self._assist,
            stop=stop,
        )

    def left_track(self) -> str:
        """The car left the track during the test. Returns what that means."""
        if self._best and self._best.offset >= ENOUGH:
            self.result = self._best
            return self._found()
        return f"Left the track with steering {self._steer}. Put the car back and run the test again"

    def _lap_done(self, lengths: dict[int, float]) -> str | None:
        if self._side == 1:
            self._right, self._side = lengths, -1
            return None
        self._side = 1
        offset = self._offset(self._right, lengths)
        self._event(f"Steering {self._steer} moves the car {offset:.1f} cm to the side")
        if self._best is None or offset > self._best.offset:
            self._best = SideSteering(self._steer, self._assist, round(offset, 1))
        if offset >= ENOUGH:
            self.result = self._best
            return self._found()
        if self._steer >= MAX_TEST_STEER or (self._steer >= 100 and offset < HOPELESS):
            if self._assist == ASSIST_HIGH:
                self._event("Lane keeping is too strong, trying the next weaker level")
                self._assist, self._steer = ASSIST_MEDIUM, FIRST_STEER
                return None
            return (f"Steering test: this car only moves {self._best.offset:.1f} cm to the side. "
                    "That is too little to overtake")
        # Go for the wanted distance, but not in one big jump.
        factor = min(1.6, max(1.2, WANTED / max(offset, 0.1)))
        self._steer = min(MAX_TEST_STEER, round(self._steer * factor))
        return None

    def _offset(self, right: dict[int, float], left: dict[int, float]) -> float:
        """cm to the side, on average of both sides."""
        difference = angles = 0.0
        for index in right.keys() & left.keys():
            difference += self._turns[index] * (left[index] - right[index])
            angles += abs(self._turns[index]) * (left[index] + right[index]) / 2 / RADIUS
        return difference / angles / 2 if angles else 0.0

    def _found(self) -> str:
        return f"Steering test done: this car can drive {self.result.offset:.1f} cm to the side"


def save_steering(folder: Path, steering: SideSteering) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / FILE_NAME).write_text(json.dumps(asdict(steering)), encoding="utf-8")


def load_steering(folder: Path) -> SideSteering | None:
    try:
        steering = SideSteering(**json.loads((folder / FILE_NAME).read_text(encoding="utf-8")))
        usable = 0 < steering.steer <= MAX_TEST_STEER and steering.assist in (ASSIST_HIGH, ASSIST_MEDIUM)
        return steering if usable and math.isfinite(steering.offset) else None
    except (OSError, ValueError, TypeError):
        return None
