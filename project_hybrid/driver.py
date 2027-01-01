"""The driver: chooses the throttle while the car is driving.

It gets tile changes and the time, and answers with a throttle value and a steering
value. The car keeps its lane by itself (assist 0x22). Steering only moves it a bit to the
side for the racing line, see line.py.
"""

from collections.abc import Callable
from contextlib import nullcontext

from project_hybrid.hotlap import MOST_STEER, Hotlap, HotlapPlan, start_hotlap
from project_hybrid.line import LineChoice, LinePlan
from project_hybrid.optimiser import Optimiser
from project_hybrid.racer import Racer
from project_hybrid.safety import Problem
from project_hybrid.settings import Settings
from project_hybrid.tiles import TileType, is_straight
from project_hybrid.traffic import Orders
from project_hybrid.trackmap import (
    FIRST_BRAKE_MARGIN,
    HOTLAP,
    LOWEST_BRAKE_MARGIN,
    START_TILE,
    Lap,
    LapRecorder,
    Locator,
    TrackMap,
    TrackStore,
    same_layout,
)

MAX_LEARNING_LAPS = 10
MAX_MISREAD = 2  # so many tiles per lap may not fit the map ...
MAX_MISREAD_SHARE = 0.25  # ... or this share of the sections
MAX_LOCATE_FAILURES = 2
MAX_MISSING_SLOW = 60  # before the race, the car may drive this far without reading a tile (1 piece is 36)
FIRST_RACE_SHARE = 0.2  # the first race lap is this much faster than learning, per curve_step
MAX_RACE_DIFFERENCE = 0.4  # like MAX_DIFFERENCE in trackmap.py, but less exact in a race
MAX_WRONG_LAPS = 2  # race laps in a row that do not fit the map, before learning again

# Cars that don't know their place can't avoid each other.
LEARN_ALONE = (
    "This track is new. Let one car learn it alone first: tick only that one and take the others "
    "off the track. They can use its map afterwards."
)

TRAIN_FIRST = "This is not the track that the car has learned. Choose Training and let it drive some laps first"

# If the car stands still after the start, the throttle rises by 1 every RISE_SECONDS.
ROLL_SHARE = 0.9  # so much of the slowest learned speed, while the car does not know its place yet
RISE_DELAY = 2.0
RISE_SECONDS = 0.4


class Driver:
    """Create one at every start."""

    def __init__(
        self,
        settings: Settings,
        tiles: dict[int, TileType],
        store: TrackStore,
        now: float,
        event: Callable[[str], None],
        slowest: int,
        known_track: TrackMap | None = None,
        may_learn: bool = True,
        line: LineChoice = LineChoice(),
        shown_line: LineChoice | None = None,
        on_grid: bool = False,
        hotlap: bool = False,
    ):
        """
        slowest: no section ever gets less throttle than this.
        known_track: where the car probably is. It races as soon as it has found its place.
        may_learn: False if other cars are on the track.
        shown_line: drive this line, but with the speeds of the other one.
        on_grid: the car starts at start/finish, so two tiles are enough to know where it is.
        hotlap: try out a different line in every curve, see hotlap.py. Needs a known_track.
        """
        self.settings = settings
        self.mode = "finding its place" if known_track else "looking for start/finish"
        self.track: TrackMap | None = None
        self.racer: Racer | None = None  # only in race mode
        self.lap_times: list[float] = []
        self.finished: str | None = None  # set when there is nothing left to do
        self._tiles = tiles
        self._store = store
        self._event = event
        self._slowest = slowest
        self._may_learn = may_learn
        self._line = line
        self._shown_line = shown_line or line
        self._known_track = known_track
        self._locator = Locator(known_track.sections) if known_track else None
        self._on_grid = on_grid
        self._wants_hotlap = hotlap
        self.hotlap: Hotlap | None = None  # as soon as the car races
        self.plan: LinePlan | None = None
        self._first_tiles: list[int] = []
        self._confirmed = True  # False: no complete lap has shown yet that the known track is right
        self._started = now
        self._recorder = LapRecorder()
        self._tile: int | None = None
        self._distance = 0.0  # driven on this tile
        self._distance_seen = 0.0  # the same, when the car last reported a tile
        self._last_speed_time = now
        self._learn_throttle: int | None = None  # fixed once the car moves
        self._laps: list[Lap] = []
        self._wrong_laps = 0
        self._last_misread: set[tuple[int, int]] = set()  # in the lap before
        self._locate_failures = 0
        self._cap_hint_given = False

    def on_speed(self, speed: float, now: float, pieces: int | None = None) -> None:
        """Call for every notification, before on_tile()."""
        self._distance += speed * (now - self._last_speed_time)
        self._last_speed_time = now
        if self.racer:
            self.racer.moved(speed, now, pieces)

    def on_tile(self, tile: int | None, now: float) -> None:
        """Call for every notification."""
        # "No tile" is ignored here. The car may report it between two pieces;
        # the watchdog takes care of it when it lasts.
        if tile is None:
            return
        self._distance_seen = self._distance
        if self.racer:
            self.racer.seen(now)
        if tile == self._tile:
            if self.racer and self.racer.look_again:
                self._race_on(tile, now)
            elif self.racer and self.racer.practise and self.racer.longer_than_map():
                self._recorder.discard()  # a part of this lap was fast, so its times are useless
                self._learn_again("The track has changed, learning it again")
            return
        if self._tile is not None and self._learn_throttle is None:
            self._learn_throttle = self._rising_throttle(now)  # the car moves, so this is enough
        self._tile = tile
        if self.racer:
            self._race_on(tile, now)
        elif self._locator:
            self._locate(tile, now)
        self._distance = self._distance_seen = 0.0

        lap = self._recorder.on_tile(tile, now)
        if self.mode == "looking for start/finish" and self._recorder.lap_started:
            self.mode = "learning"
            self._event("Start/finish found, learning the track")
        if lap:
            self.lap_times.append(lap.time)
            text = f"Lap {len(self.lap_times)}: {lap.time:.2f} s"
            if self.racer and self.racer.misread:
                text += f", tiles that did not fit: {len(self.racer.misread)}"
            self._event(text)
            if self.racer:
                self._race_lap(lap)
            else:
                self._learn(lap, now)

    def _race_on(self, tile: int, now: float) -> None:
        before = self.racer.index
        passed = self.racer.on_tile(tile, now)
        if self.hotlap:
            if passed is not None:
                self.hotlap.passed(passed, self.track.sections[passed].seconds)
            elif self.racer.index != before:
                self.hotlap.missed()
        elif passed is not None:
            self._optimiser.passed(passed)
        if self.racer.lost and not self._confirmed and self.racer.practise:
            self._recorder.discard()  # a part of this lap was fast, so its times are useless
            self._learn_again("This is another track, learning it")

    def throttle(self, now: float, orders: Orders = Orders()) -> int:
        if self.racer:
            return self.racer.throttle(
                now, orders.ceiling, orders.pace, orders.practise, orders.curve_speed
            )
        if orders.roll is not None:
            if orders.roll == 0:
                return 0
            # It can be anywhere, so not faster than what works everywhere.
            sections = self._known_track.sections if self._known_track else []
            slowest = min((s.clean or s.speed for s in sections), default=0) * ROLL_SHARE
            return max(round(min(orders.roll, slowest)), self._rising_throttle(now))
        if self._learn_throttle is not None:
            return self._learn_throttle
        return self._rising_throttle(now)

    def place(self) -> float:
        """Where in its lane the car should be, -1 left to 1 right. 0 if it does not know where it is."""
        if not self.racer or self.racer.lost:
            return 0.0
        return self.plan.place(self.racer.index, self.racer.progress())

    @property
    def line_steer(self) -> int:
        """The steering for a place at the edge of the lane."""
        return MOST_STEER if self.hotlap else self._line.steer

    def running_lap(self, now: float) -> float | None:
        """Seconds since the car last crossed the line."""
        return now - self._recorder.line_crossed_at if self._recorder.lap_started else None

    def save(self) -> None:
        """Speeds change during the lap, so the last ones are not in the file yet."""
        if self.racer:
            self._save()

    def _save(self) -> None:
        with self.hotlap.only_proved() if self.hotlap else nullcontext():
            self._store.save(self.track)

    def reset_speeds(self) -> None:
        """Forget all limits of this track and start again with the first race speeds."""
        for section in self.track.sections:
            section.limit = section.clean = section.too_fast = None
            section.passes = 0
            section.brake_margin, section.brake_minimum = FIRST_BRAKE_MARGIN, LOWEST_BRAKE_MARGIN
            section.length = section.duration * self.track.learn_throttle
            section.seconds = section.duration
        self._set_first_speeds(self.track)
        if self.track.line == HOTLAP:  # the next one begins again with the best line of the training
            self.track.recipes, self.track.best_lap = [], None
        self._store.save(self.track)

    def problem(self, now: float) -> Problem | None:
        """Why the car must stop, as far as the map can tell."""
        # Before the race: only if the car has read a tile since the start. It may not have yet.
        missing = self._tile is not None and self._distance - self._distance_seen > MAX_MISSING_SLOW
        if self.racer.missing(now) if self.racer else missing:
            return Problem("the car reads no track any more, it is probably off", True)
        if self.racer and self.racer.overdue(now):
            return Problem("a section takes much too long, is the car off the track?", True)
        return None

    def last_place(self, throttle: int) -> str:
        """Where the car last read a tile, for the log."""
        where = "at an unknown place"
        if self.racer and not self.racer.lost:
            number, tile = self.racer.index + 1, self.racer.section.tile
            name = self._tiles[tile].name if tile in self._tiles else f"0x{tile:02X}"
            where = f"in section {number} ({name})"
        return f"{where} at throttle {throttle}"

    def left_track(self) -> None:
        """The car stopped because it probably left the track. Be slower there next time."""
        # Before the race starts there is nothing to lower here. The controller does that.
        if not self.racer or self.racer.lost:
            return
        pace = self.racer.warm_up_pace
        if not self.racer.practise:  # a battle does not use the full speed
            pace = min(1.0, self.racer.battle_speed() / self.racer.section.speed)
        index, progress = self.racer.index, self.racer.progress_seen()
        early = len(self.racer.history) < len(self.track.sections) / 2
        undone = self.hotlap is not None and self.hotlap.left_track(index)
        for change in self._optimiser.left_track(index, progress, pace, early, undone):
            self._event(change)
        self._store.save(self.track)

    def sent(self, throttle: int, wanted: int, now: float) -> None:
        """Call with every command: what the car got, and what throttle() had asked for."""
        if self.racer:
            self.racer.sent(throttle, wanted, now)

    def _rising_throttle(self, now: float) -> int:
        steps = max(0, int((now - self._started - RISE_DELAY) / RISE_SECONDS))
        return min(self.settings.learn_throttle + steps, self.settings.learn_throttle_max)

    def _learn(self, lap: Lap, now: float) -> None:
        """Accept the map only when two laps match."""
        known = self._store.find(lap)
        if known:
            self._race(known, now, "This track is already known", warm_up=True)
            return
        for earlier in self._laps:
            if same_layout(earlier, lap):
                track = TrackMap.from_laps(earlier, lap, self._learn_throttle)
                self._set_first_speeds(track)
                self._store.save(track)
                self._race(track, now, "Track learned: two laps match")
                return
        self._laps.append(lap)
        if len(self._laps) >= MAX_LEARNING_LAPS:
            self.finished = f"no two of {MAX_LEARNING_LAPS} laps matched, please check the log"

    def _set_first_speeds(self, track: TrackMap) -> None:
        # Faster training modes begin faster. Our car took its curves cleanly at much more.
        first = track.learn_throttle * (1 + FIRST_RACE_SHARE * self.settings.curve_step)
        for section in track.sections:
            extra = self.settings.race_straight_extra if is_straight(section.tile, self._tiles) else 0
            section.speed = min(round(first) + extra, self.settings.throttle_cap)

    def _locate(self, tile: int, now: float) -> None:
        index = self._locator.on_tile(tile, self._distance)
        self._first_tiles.append(tile)
        sections = self._known_track.sections
        if index is None and self._on_grid and len(sections) > 2 and len(self._first_tiles) == 2:
            # The car stood on start/finish, which it only reports when it drives onto it.
            if self._first_tiles == [sections[1].tile, sections[2].tile]:
                index = 2
        if index is not None:
            self._locator = None
            text = f"Known track, the car is in section {index + 1}"
            self._race(self._known_track, now, text, index, warm_up=True)
            self._confirmed = False
        elif self._locator.failed:
            # One misread tile is enough for this, so try again before giving up.
            self._locate_failures += 1
            if self._locate_failures >= MAX_LOCATE_FAILURES:
                self._learn_again("This is another track, learning it")
            else:
                self._locator = Locator(self._known_track.sections, entered=True)
                self._locator.on_tile(tile)

    def _race(
        self, track: TrackMap, now: float, text: str, index: int = 0, warm_up: bool = False
    ) -> None:
        self._event(f"{text}. Race mode starts")
        self.mode = "racing"
        self.track = track
        if self._wants_hotlap:
            self._event(f"Hotlap: begins {start_hotlap(track)}")
            self.plan = HotlapPlan(track, self._tiles)
        else:
            track.use_line(self._line.key)
            self.plan = LinePlan(track.sections, self._tiles, self._shown_line)
        self.racer = Racer(track, self.settings, now, index, warm_up)
        self.racer.curves = frozenset(
            i
            for i, section in enumerate(track.sections)
            if section.tile != START_TILE and not is_straight(section.tile, self._tiles)
        )
        self._optimiser = Optimiser(track, self.settings, self._tiles, self._slowest)
        if self._wants_hotlap:
            self.hotlap = Hotlap(track, self._tiles, self._optimiser, self._event)
        self._wrong_laps = 0
        self._last_misread = set()
        self._confirmed = True

    def _race_lap(self, lap: Lap) -> None:
        if not self.racer.practise:
            self.track.exits = 0
            self.racer.start_lap()  # a battle does not stop to learn the track again
            return
        allowed = max(MAX_MISREAD, len(self.track.sections) * MAX_MISREAD_SHARE)
        misread = self.racer.misread
        fits = self.racer.lap_fits and len(misread) <= allowed
        if fits and not self._confirmed and not misread:
            fits = self._timing_fits()
        # Misreading happens at random. The same strange tile at the same place in two laps
        # means that the track looks different there.
        if self._last_misread & set(misread):
            fits = False
        self._last_misread = set(misread)
        self.racer.start_lap()
        if fits:
            self._wrong_laps = 0
            self._confirmed = True
            self.track.exits = 0
            if self.track.best_lap is None or lap.time < self.track.best_lap:
                self.track.best_lap = round(lap.time, 3)
            if not self._cap_hint_given and self._optimiser.straights_at_cap():
                self._cap_hint_given = True
                self._event(f"The straights are at the top throttle of {self.settings.throttle_cap}. "
                            "Move the slider up if you want more")
            self._save()
            return
        self._wrong_laps += 1
        self._event("This lap did not fit the map")
        if self._wrong_laps >= MAX_WRONG_LAPS or not self._confirmed:
            self._learn_again("The track has changed, learning it again")

    def _timing_fits(self) -> bool:
        """One more straight in a row of straights does not change the tile order, only the times."""
        expected, measured = self.racer.expected, self.racer.measured
        if self.racer.was_held_up or len(expected) < len(self.track.sections) / 2:
            return True  # can't tell
        same_tiles = (0,) * len(expected)
        # same_layout() expects seconds, so this is the time at the learning throttle.
        a, b = (
            Lap(same_tiles, tuple(length / self.track.learn_throttle for length in lengths))
            for lengths in (measured, expected)
        )
        return same_layout(a, b, MAX_RACE_DIFFERENCE)

    def _learn_again(self, text: str) -> None:
        self._event(text)
        if self._wants_hotlap:
            self.finished = TRAIN_FIRST
        elif not self._may_learn:
            self.finished = LEARN_ALONE
        self.mode = "learning" if self._recorder.lap_started else "looking for start/finish"
        self.track = self.racer = self._locator = self.hotlap = None
        self._laps = []
