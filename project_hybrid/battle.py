"""The battle: two cars start side by side, chase each other and overtake.

This is the race director. It knows where both cars are and tells each one how fast it may
be and on which side of the track it has to drive. It works like a scene in a film: both
cars play by the same plan, so an overtaking move is close but clean. If one car has learned
higher speeds than the other, it holds back, except in the last lap.

    chase:    the car in front drives the racing line, a bit slower than it could. The other
              one comes closer, and stays behind it until there is a good place to attack.
    overtake: that is just before a long curve. The attacker goes to the inside, the other
              car keeps to the outside. The inside is the shorter way, so the attacker gets
              past. When it is clear in front, both go back to the racing line.

Distances are in pieces of track (about 36 cm). All numbers are first guesses from the
simulation and the logs, not tested on real cars yet.
"""

import random
from collections.abc import Callable
from dataclasses import dataclass

from project_hybrid.traffic import PIECE, SIDE_SPEED, Orders, Position, follow

LAST_LAP = 1  # in so many laps at the end, nobody waits for the other car any more

# Chase
FOLLOW_GAP = 0.65  # from the middle of one car to the middle of the other
ATTACK_GAP = 1.2  # from here on the car behind may attack
WAITING = 0.05  # the further behind the chaser is, the slower the car in front gets, per piece ...
SLOWEST = 0.5  # ... down to this share
REST_FROM, REST_TO = 3.0, 12.0  # pieces between two attacks, different every time

# Overtake
CURVE_FROM, CURVE_TO = 0.8, 2.4  # an attack starts so many pieces before the curve
SETTLE_SECONDS = 0.7  # both cars need this to get to their sides
CLEAR = 0.9  # so far in front, a car may go back to the racing line. The gap is only an estimate
SIDE_PACE = 0.92  # next to another car, neither of them is on its best line
GIVE_WAY = 0.1  # the car that is overtaken is this much slower ...
GIVE_WAY_MORE = 0.03  # ... and with every piece of track a bit more
MAX_ATTACK = 1.0  # laps; after that the car in front stays in front

FINISH_SECONDS = 12.0  # the other car gets this long to finish, too


@dataclass
class _Racer:
    number: int
    total: float | None = None  # pieces since the line was crossed for the first time
    place: float = 0.0  # on the track, in pieces
    finished: float | None = None  # time


class Battle:
    def __init__(
        self,
        numbers: tuple[int, int],
        turns: list[int],
        laps: int,
        ease: float,
        braking: float,
        learn_throttle: int,
        pace: float = 0.95,
        event: Callable[[str], None] = lambda text: None,
        choice: random.Random | None = None,
    ):
        """
        numbers: of the cars. The first one starts on the left, the second one on the right.
        turns: for every piece of track from start/finish on, -1 left, 1 right, 0 straight.
        ease: how much slower the car in front drives. 0: a race without any waiting.
        pace: share of the learned speeds that the cars use.
        """
        self.laps = laps
        self.overtakes = 0
        self.winner: int | None = None
        self.result: str | None = None  # who won, and why
        self.phase = "start"  # then "overtake", "chase", "finished"
        self._lap = len(turns)  # pieces
        self._turns = turns
        self._ease, self._braking, self._slow, self._pace = ease, braking, learn_throttle, pace
        self._event = event
        self._cars = {number: _Racer(number) for number in numbers}
        self._sides = {numbers[0]: -1, numbers[1]: 1}
        # Who should be in front at the end of this phase. Nobody knows before the start.
        self._random = choice or random.Random()
        self._front = self._random.choice(numbers)
        self._rest = REST_FROM
        self._beside = False  # the cars are on their sides, or were when the race ended
        # Attacks begin before curves of at least two pieces, if the track has any.
        long = any(turn and turn == turns[i - 1] for i, turn in enumerate(turns))
        self._long_curve = 2 if long else 1
        self._since = self._since_place = 0.0  # when and where the phase began
        self._leader: int | None = None  # at the end of the last overtaking move
        self._positions: dict[int, Position | None] = {}

    # ---- For the garage ----

    def orders(self, number: int, positions: dict[int, Position | None], now: float) -> Orders:
        """What this car should do now. positions: of both cars, None if one does not know its place."""
        self._positions = positions
        known = all(positions.get(other) for other in self._cars)
        if known:
            self._move(now)
        if self.phase == "start":
            return Orders(self._slow, place=self._sides[number], practise=False)
        if not known:
            # One car has lost its place. Both go slowly until it has found it again.
            return Orders(self._slow, place=self._place(number), practise=False)
        return self._drive(number, now)

    def left_track(self, number: int) -> None:
        """This car is out, so the other one wins, unless the battle was already decided."""
        if self.winner is None and self.phase != "start":
            self.winner = next(other for other in self._cars if other != number)
            self.phase = "finished"
            self.result = f"Car {number} left the track, so car {self.winner} wins the battle"
            self._event(self.result)

    def standings(self) -> list[dict]:
        """The car in front comes first. Gaps in cm, estimated."""
        cars = sorted(self._cars.values(), key=lambda car: -(car.total or 0))
        front = cars[0].total or 0
        return [
            {
                "number": car.number,
                "lap": max(1, min(self.laps, int((car.total or 0) // self._lap) + 1)),
                "gap": round((front - (car.total or 0)) * PIECE),
            }
            for car in cars
        ]

    # ---- Who is where ----

    def _move(self, now: float) -> None:
        for car in self._cars.values():
            place = self._positions[car.number].place
            if car.total is None:
                # Cars that start behind the line have not begun their first lap yet.
                car.total = self._shortest(place)
            else:
                car.total += self._shortest(place - car.place)
            car.place = place
            if self.winner is None and car.total >= self.laps * self._lap:
                self.winner = car.number
                self.result = f"Car {car.number} wins the battle after {self.laps} laps"
                self._event(self.result)
            if car.finished is None and car.total >= self.laps * self._lap:
                car.finished = now
        front, rear = self._order()
        if self.phase == "start":
            self._event("Go!")
            self._begin("overtake", now)
        elif self.winner is not None:
            self.phase = "finished"
        elif self.phase == "overtake":
            self._overtake(front, rear, now)
        elif self.phase == "chase":
            self._chase(front, rear, now)

    def _shortest(self, pieces: float) -> float:
        """A way on the loop, forwards or backwards."""
        return (pieces + self._lap / 2) % self._lap - self._lap / 2

    def _order(self) -> tuple[_Racer, _Racer]:
        a, b = self._cars.values()
        return (a, b) if (a.total or 0) >= (b.total or 0) else (b, a)

    def _begin(self, phase: str, now: float) -> None:
        self.phase = phase
        self._beside = phase == "overtake"
        self._since = now
        self._since_place = self._order()[0].total

    # ---- The plan ----

    def _chase(self, front: _Racer, rear: _Racer, now: float) -> None:
        gap = front.total - rear.total
        if gap < FOLLOW_GAP / 2:  # much closer than planned: better side by side than into each other
            self._attack(front, rear, self._sides[front.number], now)
            return
        rested = front.total - self._since_place > self._rest
        side = self._side_of_next_curve(rear.place)
        if rested and gap < ATTACK_GAP and side:
            self._attack(rear, front, side, now)
            self._event(f"Car {rear.number} attacks on the {'right' if side > 0 else 'left'}")

    def _attack(self, attacker: _Racer, other: _Racer, side: int, now: float) -> None:
        self._sides = {attacker.number: side, other.number: -side}
        self._front = attacker.number
        self._begin("overtake", now)

    def _side_of_next_curve(self, place: float) -> int:
        """The inside of the next long curve, or 0 if none begins at the right distance."""
        first, last = int(place + CURVE_FROM), int(place + CURVE_TO)
        for piece in range(first, last + 1):
            turns = {self._turns[(piece + i) % self._lap] for i in range(self._long_curve)}
            if len(turns) == 1 and turns != {0}:
                return turns.pop()
        return 0

    def _overtake(self, front: _Racer, rear: _Racer, now: float) -> None:
        if front.total - self._since_place > MAX_ATTACK * self._lap:
            self._front = front.number  # it did not work, so the other one falls back
        if front.number == self._front and front.total - rear.total >= CLEAR:
            if self._leader is not None and self._leader != front.number:
                self.overtakes += 1
                self._event(f"Car {front.number} has overtaken car {rear.number}")
            elif self._leader is None:
                self._event(f"Car {front.number} leads after the start")
            self._leader = front.number
            self._rest = self._random.uniform(REST_FROM, REST_TO)
            self._begin("chase", now)

    def _place(self, number: int) -> float | None:
        front, rear = self._order()
        # The race can end while they are side by side. Then they must not both go to the middle.
        beside = self.phase == "finished" and self._beside and front.total - rear.total < CLEAR
        return self._sides[number] if beside or self.phase in ("start", "overtake") else None

    def _drive(self, number: int, now: float) -> Orders:
        front, rear = self._order()
        gap = front.total - rear.total
        other = self._positions[rear.number if number == front.number else front.number]
        behind = number == rear.number
        ceiling, pace, curve_speed = None, self._pace, None
        # A car that has learned higher speeds would just drive away.
        equal = min(1.0, other.learned / self._positions[number].learned)
        final = front.total >= (self.laps - LAST_LAP) * self._lap

        if self.phase == "overtake":
            pace *= SIDE_PACE
            curve_speed = SIDE_SPEED * self._pace  # a bit less than in the steering test
            if number != self._front:
                driven = max(0.0, front.total - self._since_place)
                give_way = 1 - GIVE_WAY - GIVE_WAY_MORE * driven
                pace *= max(SLOWEST, equal * give_way)
                curve_speed *= max(SLOWEST, give_way)
            settled = now - self._since > SETTLE_SECONDS or self._leader is None
            if behind and not settled:
                ceiling = self._follow(gap, other)
        else:
            if behind:
                ceiling = self._follow(gap, other)
            elif self._ease and not final:
                pace *= max(SLOWEST, equal * (1 - self._ease - WAITING * max(0.0, gap - 1)))
        if self.phase == "finished":
            ceiling = min(ceiling or self._slow, self._slow)
        if behind and other.standing and gap < 3:
            ceiling = 0
        return Orders(
            ceiling, pace, curve_speed, False, place=self._place(number), stop=self._stop(now)
        )

    def _follow(self, gap: float, ahead: Position) -> float:
        return max(follow(gap * PIECE, FOLLOW_GAP * PIECE, ahead.speed, self._braking), self._slow * 0.5)

    def _stop(self, now: float) -> str | None:
        times = [car.finished for car in self._cars.values() if car.finished is not None]
        if len(times) == 2 or (times and now - times[0] > FINISH_SECONDS):
            return self.result
        return None
