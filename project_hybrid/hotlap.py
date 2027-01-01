"""Hotlap: one car alone tries to find the fastest way around the track, curve by curve.

In training, the whole track is driven with one line, and only the speeds change. Here the
speeds are found in the same way, see optimiser.py. But as soon as a curve has its speed, the
car also tries out other lines there, one change after the other: cut the corner more or less,
turn in earlier or later, go in or come out wider or tighter.

How it finds out if a change is good: it measures the time from the beginning of the section
before the curve to the end of the one behind it, because a faster curve is worth nothing if
the car gets slower on the next straight. But at the same speed, a better line takes almost
the same time. What makes it better is that it holds more speed. So a line that is not slower
may stay for now, and has to prove itself with more speed. If the car flies off, it goes back
to the line and the speed that worked before. What is slower is undone at once.

- Two curves whose measured parts overlap never change at the same time. Otherwise nobody
  could tell which change it was.
- The car reports its tile only every 45 ms, so one pass is not exact. What looks faster has
  to prove it in more passes.
- A new line is first tried a bit slower, because it may hold less speed.
"""

import random
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field, replace

from project_hybrid.line import LINES, LineChoice, LinePlan, LineShape
from project_hybrid.optimiser import Optimiser
from project_hybrid.tiles import TileType
from project_hybrid.trackmap import HOTLAP, Section, TrackMap

MOST_STEER = 60  # a place of 1 in the plan means this steering value
STEER_STEP = 15
APEX_STEP = 0.12  # share of the curve
EARLIEST_APEX, LATEST_APEX = 0.3, 0.75
WIDTH_STEP = 0.6  # of the way from the middle to the edge
TIGHTEST = 0.5  # how far inside the car may go in and come out

CAREFUL = 0.92  # a new line gets this share of the speed at first ...
CAREFUL_SLOWER = 1.09  # ... and may take this much longer with it
PASSES = 3  # so many passes with full speed before a line may stay
NOT_WORTH_IT = 0.03  # s; this much slower in one pass, and the line is out at once
STILL_EQUAL = 0.01  # s; slower than this on average, and the line is out, too
MIN_GAIN = 0.02  # s; if the curve is at the top throttle, a new line has to be this much faster
COMPARE = 4  # passes without a change, before the car tries one
PROVED = 4  # so many passes with the higher speed, and a line has proved itself
NEW_SHARE = 0.4  # of the last pass in the usual time of a curve
MORE_SPEED = 0.03  # a new line has to hold this much more speed than the old limit


@dataclass
class Recipe:
    """How the car drives one curve. Places: 1 is the inside, -1 the outside, 0 the middle."""

    steer: int = 0  # how far it goes to the side. 0: it stays in the middle
    entry: float = -1.0
    apex: float = 0.48  # where the car is closest to the inside, as a share of the curve
    exit: float = -1.0
    too_much: list[str] = field(default_factory=list)  # lines with which the car left the track here
    no_help: list[str] = field(default_factory=list)  # lines that were not better than this one

    @classmethod
    def from_line(cls, line: LineChoice) -> "Recipe":
        shape = LINES[line.name]
        if shape is None:
            return cls()
        apex = round((shape.apex_from + shape.apex_to) / 2, 2)
        return cls(min(line.steer, MOST_STEER), shape.entry, apex, shape.exit)

    @property
    def shape(self) -> LineShape:
        return LineShape(self.entry, 1.0, self.exit, self.apex - 0.1, self.apex + 0.1)

    @property
    def line(self) -> str:
        """To remember and compare lines, without what has happened there."""
        return f"{self.steer} {self.entry:g} {self.apex:g} {self.exit:g}"


class HotlapPlan(LinePlan):
    """Like the normal racing lines, but every curve has its own one."""

    def __init__(self, track: TrackMap, tiles: dict[int, TileType]):
        super().__init__(track.sections, tiles, LineChoice())
        self._track = track

    def _curve(self, index: int) -> tuple[LineShape, float]:
        recipe = recipe_of(self._track, index)
        return recipe.shape, recipe.steer / MOST_STEER


def recipe_of(track: TrackMap, index: int) -> Recipe:
    return Recipe(**track.recipes[index % len(track.sections)])


@dataclass
class Trial:
    """One change that the car is trying out in one curve."""

    text: str  # for the log and the dashboard
    before: Recipe
    after: Recipe
    speed: int  # of this curve
    careful: bool = True  # the first pass is a bit slower
    times: list[float] = field(default_factory=list)


@dataclass
class Proof:
    """A line that is not slower, and now has to hold more speed than the one before."""

    text: str
    before: Recipe
    speed: int  # with the line before
    limit: int | None


class Hotlap:
    def __init__(
        self,
        track: TrackMap,
        tiles: dict[int, TileType],
        optimiser: Optimiser,
        event: Callable[[str], None] = lambda text: None,
        choice: random.Random | None = None,
    ):
        """track: with its speeds and recipes for hotlaps, see start_hotlap()."""
        self.track = track
        self.faster = 0  # so many changes stayed
        self.tried = 0
        self._optimiser = optimiser
        self._event = event
        self._random = choice or random.Random()
        self._turns = [tiles[s.tile].turn if s.tile in tiles else 0 for s in track.sections]
        self._curves = [i for i, turn in enumerate(self._turns) if turn]
        self._trials: dict[int, Trial] = {}  # by curve
        self._seconds: dict[int, float] = {}  # the last clean pass of every section
        self._usual: dict[int, tuple[float, int, list]] = {}  # by curve: seconds, passes, speeds
        self._last_trial = dict.fromkeys(self._curves, -99)  # when it ended, in passed sections
        self._passed = 0  # sections
        self._proofs: dict[int, Proof] = {}  # by curve

    # ---- For the driver ----

    def passed(self, index: int, seconds: float) -> None:
        """The car has passed this section, and nothing was strange there."""
        self._passed += 1
        self._seconds[index] = seconds
        for curve in self._curves:
            if self._part(curve)[-1] == index:
                self._curve_done(curve)
        # The speeds change as in training, but not while somebody takes the time there.
        if not any(index in self._part(curve) for curve in self._trials):
            self._optimiser.passed(index)

    def missed(self) -> None:
        """A tile was misread, so the times of the sections here mean nothing."""
        self._passed += 1
        self._seconds.clear()

    def left_track(self, index: int) -> bool:
        """Undo what was too much. True: it is clear what it was, so nothing else has to get slower."""
        found = False
        for curve, change in (self._trials | self._proofs).items():
            speed = self._section(curve).speed
            if index in self._part(curve) and (curve in self._trials or speed > change.speed):
                found = True
                change.before.too_much.append(recipe_of(self.track, curve).line)
                self._event(f"{self._name(curve)}: {change.text} does not hold throttle {speed}, so it goes back")
        self._undo_all()
        self._trials.clear()
        self._proofs.clear()
        self._seconds.clear()
        return found

    @contextmanager
    def only_proved(self):
        """To save the track without the changes that the car is just trying out."""
        now = {curve: (self.track.recipes[curve], replace(self._section(curve))) for curve in self._curves}
        self._undo_all()
        try:
            yield
        finally:
            for curve, (recipe, section) in now.items():
                self.track.recipes[curve] = recipe
                self.track.sections[curve] = section

    def snapshot(self) -> dict:
        trying = [f"{trial.text} in section {curve + 1}" for curve, trial in sorted(self._trials.items())]
        trying += [f"more speed in section {curve + 1}" for curve in sorted(self._proofs)]
        return {"trying": trying, "tried": self.tried, "faster": self.faster}

    # ---- Inside ----

    def _part(self, curve: int) -> list[int]:
        """The sections whose time counts for this curve, in driving order."""
        count = len(self._turns)
        return list(dict.fromkeys([(curve - 1) % count, curve, (curve + 1) % count]))

    def _neighbours(self, curve: int) -> list[int]:
        part = set(self._part(curve))
        return [other for other in self._curves if other != curve and part & set(self._part(other))]

    def _curve_done(self, curve: int) -> None:
        part = self._part(curve)
        if not all(index in self._seconds for index in part):
            return  # not measured completely, so the next lap decides
        seconds = sum(self._seconds[index] for index in part)
        if curve in self._trials:
            self._judge(curve, seconds)
            return
        others = self._neighbours(curve)
        changing = self._trials.keys() | self._proofs.keys()
        if any(other in changing or self._passed - self._last_trial[other] < len(part) for other in others):
            return  # a neighbour has changed something during this pass
        speeds = [(self._section(i).speed, round(self._section(i).brake_margin, 2)) for i in part]
        usual, passes, before = self._usual.get(curve, (seconds, 0, speeds))
        if speeds != before:
            usual, passes = seconds, 0  # it has become faster, so start to compare again
        usual += (seconds - usual) * max(NEW_SHARE, 1 / (passes + 1))
        self._usual[curve] = usual, passes + 1, speeds
        if curve in self._proofs:
            if passes + 1 >= PROVED:
                self._proved(curve)
        elif passes + 1 >= COMPARE and self._optimiser.found_limit(curve):
            # Of two neighbours, the one that has waited longer goes first.
            if all(self._last_trial[curve] <= self._last_trial[other] for other in others):
                self._try_something(curve)

    def _judge(self, curve: int, seconds: float) -> None:
        trial, usual = self._trials[curve], self._usual[curve][0]
        if trial.careful:
            if seconds > usual * CAREFUL_SLOWER:
                self._end(curve, seconds - usual)
            else:
                trial.careful = False
                self._do(curve, trial)  # now with full speed
            return
        trial.times.append(seconds)
        slower = sum(trial.times) / len(trial.times) - usual
        if slower > NOT_WORTH_IT or len(trial.times) >= PASSES:
            self._end(curve, slower)

    def _end(self, curve: int, slower: float) -> None:
        trial = self._trials.pop(curve)
        self._last_trial[curve] = self._passed
        self._usual.pop(curve)
        self.tried += 1
        limit = self._section(curve).limit
        more_speed = self._optimiser.new_limit(curve, MORE_SPEED) if slower <= STILL_EQUAL else False
        if not more_speed and slower > -MIN_GAIN:
            trial.before.no_help.append(trial.after.line)
            self._undo(curve, trial)
            self._event(f"{self._name(curve)}: {trial.text} is not faster, so it goes back")
        elif more_speed:
            self._proofs[curve] = Proof(trial.text, trial.before, trial.speed, limit)
            self._event(f"{self._name(curve)}: {trial.text} works, now with more speed")
        else:
            self.faster += 1
            self._event(f"{self._name(curve)}: {trial.text} is {-slower:.2f} s faster, so it stays")

    def _proved(self, curve: int) -> None:
        proof, speed = self._proofs.pop(curve), self._section(curve).speed
        self.faster += 1
        self._last_trial[curve] = self._passed
        self._event(f"{self._name(curve)}: {proof.text} holds throttle {speed} instead of {proof.speed}")

    def _try_something(self, curve: int) -> None:
        recipe = recipe_of(self.track, curve)
        ideas = {
            text: new
            for text, new in self._ideas(recipe).items()
            if new.line not in (recipe.line, *recipe.too_much, *recipe.no_help)
        }
        if not ideas:
            # Everything was tried. The battery and the tyres change, so later it may look different.
            recipe.no_help.clear()
            self._use(curve, recipe)
            self._last_trial[curve] = self._passed
            return
        text = self._random.choice(list(ideas))
        after = replace(ideas[text], no_help=[])
        self._trials[curve] = trial = Trial(text, recipe, after, self._section(curve).speed)
        self._do(curve, trial)
        self._event(f"{self._name(curve)}: trying {text}")

    @staticmethod
    def _ideas(now: Recipe) -> dict[str, Recipe]:
        def places(name: str, change: float, least: float, most: float) -> Recipe:
            return replace(now, **{name: round(min(most, max(least, getattr(now, name) + change)), 2)})

        ideas = {
            "more corner cutting": replace(now, steer=min(MOST_STEER, now.steer + STEER_STEP)),
            "less corner cutting": replace(now, steer=max(0, now.steer - STEER_STEP)),
        }
        if now.steer:  # in the middle, the rest would change nothing
            ideas |= {
                "an earlier apex": places("apex", -APEX_STEP, EARLIEST_APEX, LATEST_APEX),
                "a later apex": places("apex", APEX_STEP, EARLIEST_APEX, LATEST_APEX),
                "a tighter entry": places("entry", WIDTH_STEP, -1, TIGHTEST),
                "a wider entry": places("entry", -WIDTH_STEP, -1, TIGHTEST),
                "a tighter exit": places("exit", WIDTH_STEP, -1, TIGHTEST),
                "a wider exit": places("exit", -WIDTH_STEP, -1, TIGHTEST),
            }
        return ideas

    def _do(self, curve: int, trial: Trial) -> None:
        self._use(curve, trial.after)
        self._section(curve).speed = round(trial.speed * CAREFUL) if trial.careful else trial.speed

    def _undo_all(self) -> None:
        for curve, trial in self._trials.items():
            self._undo(curve, trial)
        for curve, proof in self._proofs.items():
            self._use(curve, proof.before)
            section = self._section(curve)
            section.speed = section.clean = proof.speed
            section.limit = proof.limit

    def _undo(self, curve: int, trial: Trial) -> None:
        self._use(curve, trial.before)
        self._section(curve).speed = trial.speed

    def _use(self, curve: int, recipe: Recipe) -> None:
        self.track.recipes[curve] = asdict(recipe)

    def _section(self, index: int) -> Section:
        return self.track.sections[index]

    @staticmethod
    def _name(curve: int) -> str:
        return f"Section {curve + 1}"


def start_hotlap(track: TrackMap) -> str:
    """Change the track to its hotlap speeds. Returns where they come from."""
    laps = {line: lap for line, lap in track.best_laps().items() if line != HOTLAP}
    best = min(laps, key=laps.get) if laps else None
    own = track.best_laps().get(HOTLAP)
    # Only begin again if the training has become better since then, and is faster than the hotlaps.
    better = best and track.hotlap_from and laps[best] < track.hotlap_from and (not own or laps[best] < own)
    if track.recipes and not better:
        track.use_line(HOTLAP)
        return "where the last one ended"
    if best:
        track.use_line(best)
    line = LineChoice.from_key(track.line) if track.line != HOTLAP else LineChoice()
    track.copy_line(HOTLAP)
    track.hotlap_from = laps[best] if best else None
    track.recipes = [asdict(Recipe.from_line(line)) for _ in track.sections]
    return f"with the speeds of {line.key}"
