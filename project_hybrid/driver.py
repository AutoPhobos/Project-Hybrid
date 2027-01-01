"""The driver: chooses the throttle while the car is driving.

It gets tile changes and the time, and answers with a throttle value. It never
steers: the car keeps its lane by itself (assist 0x22).
"""

from collections.abc import Callable

from project_hybrid.optimiser import Optimiser
from project_hybrid.racer import Racer
from project_hybrid.safety import Problem
from project_hybrid.settings import Settings
from project_hybrid.tiles import TileType, describe_tile, is_straight
from project_hybrid.trackmap import Lap, LapRecorder, TrackMap, TrackStore, same_layout

MAX_LEARNING_LAPS = 10
NEAR_END = 0.75  # from this share of a section on, leaving the track may be due to the next one
MAX_WRONG_LAPS = 2  # race laps in a row that do not fit the map, before learning again

# If the car stands still after the start, the throttle rises by 1 every RISE_SECONDS.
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
    ):
        self.settings = settings
        self.mode = "looking for start/finish"
        self.track: TrackMap | None = None
        self.racer: Racer | None = None  # only in race mode
        self.lap_times: list[float] = []
        self.finished: str | None = None  # set when there is nothing left to do
        self._tiles = tiles
        self._store = store
        self._event = event
        self._started = now
        self._recorder = LapRecorder()
        self._tile: int | None = None
        self._learn_throttle: int | None = None  # fixed once the car moves
        self._laps: list[Lap] = []
        self._wrong_laps = 0
        self._improving = True  # False once every section is at its maximum

    def on_tile(self, tile: int | None, now: float) -> None:
        """Call for every notification."""
        # "No tile" is ignored here. The car may report it between two pieces;
        # the watchdog takes care of it when it lasts.
        if tile is None:
            return
        if self.racer:
            self.racer.last_seen = now
        if tile == self._tile:
            return
        if self._tile is not None and self._learn_throttle is None:
            self._learn_throttle = self._rising_throttle(now)  # the car moves, so this is enough
        self._tile = tile
        if self.racer:
            self.racer.on_tile(tile, now)

        lap = self._recorder.on_tile(tile, now)
        if self.mode == "looking for start/finish" and self._recorder.lap_started:
            self.mode = "learning"
            self._event("Start/finish found, learning the track")
        if lap:
            self.lap_times.append(lap.time)
            self._event(f"Lap {len(self.lap_times)}: {lap.time:.2f} s, {len(lap.tiles)} sections")
            if self.racer:
                self._race_lap(lap)
            else:
                self._learn(lap, now)

    def throttle(self, now: float) -> int:
        if self.racer:
            return self.racer.throttle(now)
        if self._learn_throttle is not None:
            return self._learn_throttle
        return self._rising_throttle(now)

    def running_lap(self, now: float) -> float | None:
        """Seconds since the car last crossed the line."""
        return now - self._recorder.line_crossed_at if self._recorder.lap_started else None

    def reset_speeds(self) -> None:
        """Forget all limits of this track and start again with the first race speeds."""
        for section in self.track.sections:
            section.limit = None
            section.measured_duration = section.duration
            section.measured_throttle = self.track.learn_throttle
        self._set_first_speeds(self.track)
        self._store.save(self.track)

    def problem(self, now: float) -> Problem | None:
        """Why the car must stop, as far as the map can tell."""
        if self.racer and self.racer.overdue(now):
            return Problem("a section takes much too long, is the car off the track?", True)
        return None

    def left_track(self) -> None:
        """The car stopped because it probably left the track. Be slower there next time."""
        if not self.racer or self.racer.lost:
            return
        near_end = self.racer.progress(self.racer.last_seen) > NEAR_END
        for number in self._optimiser.left_track(self.racer.index, near_end):
            section = self.track.sections[number]
            self._event(f"Section {number + 1} ({describe_tile(section.tile, self._tiles)}) "
                        f"gets throttle {section.limit} at most from now on")
        self._store.save(self.track)

    def _rising_throttle(self, now: float) -> int:
        steps = max(0, int((now - self._started - RISE_DELAY) / RISE_SECONDS))
        return min(self.settings.learn_throttle + steps, self.settings.learn_throttle_max)

    def _learn(self, lap: Lap, now: float) -> None:
        """Accept the map only when two laps match."""
        known = self._store.find(lap)
        if known:
            self._race(known, now, "This track is already known")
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
        for section in track.sections:
            extra = self.settings.race_straight_extra if is_straight(section.tile, self._tiles) else 0
            section.speed = min(track.learn_throttle + extra, self.settings.throttle_cap)

    def _race(self, track: TrackMap, now: float, text: str) -> None:
        self._event(f"{text}. Race mode starts")
        self.mode = "racing"
        self.track = track
        self.racer = Racer(track, self.settings, now)
        self._optimiser = Optimiser(track, self.settings, self._tiles)
        self._wrong_laps = 0

    def _race_lap(self, lap: Lap) -> None:
        if lap.tiles == self.track.as_lap().tiles:
            self._wrong_laps = 0
            if self.track.best_lap is None or lap.time < self.track.best_lap:
                self.track.best_lap = round(lap.time, 3)
            raised = self._optimiser.clean_lap()
            if self._improving and not raised:
                self._event("All sections are at their maximum")
            self._improving = raised
            self._store.save(self.track)
            return
        self._wrong_laps += 1
        self._event("This lap did not fit the map")
        if self._wrong_laps >= MAX_WRONG_LAPS:
            self._event("The track has changed, learning it again")
            self.mode = "learning"
            self.track = self.racer = None
            self._laps = []
