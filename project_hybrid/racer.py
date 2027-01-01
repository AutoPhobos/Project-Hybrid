"""Race mode: where is the car, and how much throttle does it get there?

The car reports no speed and no position inside a section, and now and then it misreads
a tile. So the racer estimates: the speed follows the throttle with a short delay, and
the speed adds up to a distance. The unit of speed is the throttle that leads to it, so
the unit of distance is "throttle x seconds". How long a section is in this unit gets
measured again on every pass.
"""

import math

from project_hybrid.settings import Settings
from project_hybrid.trackmap import START_TILE, Locator, Section, TrackMap

# A section that seems this much longer than it is means: the car left the track
# but keeps reporting its last tile, or something holds it.
OVERDUE_FACTOR = 3.0
OVERDUE_MINIMUM = 1.5  # s

# Tracking with misread tiles
LOOK_AHEAD = 3  # so many sections can be skipped because their tiles were not read
MAX_STRANGE = 3  # so many tiles in a row that do not fit, and the car is lost
TOLERANCE = 0.5  # how far the distance may be off for a skipped section, as a share of it
MAX_GROWTH = 1.15  # a section gets at most this much longer per pass ...
MAX_SHRINKING = 0.8  # ... and at most this much shorter
SHORTEST = 0.4  # and never shorter than this share of the length in the learning laps
GO_BACK_SECONDS = 0.25  # a tile that fits the section before, this soon: still in that one
REACTION_SECONDS = 0.1  # tiles and commands are only sent about every 0.05 s each
NEXT_FROM = 0.6  # from this share of a section on, a strange tile is taken for the next section


class Racer:
    """Create one at the moment the car enters a section."""

    def __init__(self, track: TrackMap, settings: Settings, now: float, index: int = 0):
        self.track = track
        self.index = index  # the section the car is in
        self.lost = False  # slow, until the order of the tiles shows the place again
        self.last_seen = now  # when the car last reported a tile
        self.misread: list[tuple[int, int]] = []  # what did not fit in this lap: section, tile
        self.lap_fits = True  # False: in this lap, the car was not where the map says
        self.held_up = False  # another car was in the way in this section
        self.was_held_up = False  # ... or in an earlier one
        self._settings = settings
        self._entered = now
        self._distance = 0.0  # estimated, since the car entered the section
        self._distance_seen = 0.0  # the same, at the last reported tile
        self._sure = True  # False: this section was entered with a strange tile
        self._before: tuple[int, float, float] | None = None  # to go back if that was wrong
        self._strange = 0
        self._locator: Locator | None = None
        self._last_command = now
        self._speed = float(track.learn_throttle)  # estimated, as the throttle it belongs to
        self._braking = False
        # Length of each section on the first pass, as expected from the map and as measured.
        self.expected: list[float] = []
        self.measured: list[float] = []

    @property
    def section(self) -> Section:
        return self.track.sections[self.index]

    # ---- Position ----

    def seen(self, now: float) -> None:
        """Call when the car reports any tile, also the same one as before."""
        self.last_seen = now
        self._distance_seen = self._distance

    def on_tile(self, tile: int, now: float) -> int | None:
        """Call when the tile changes. Returns a section that the car has passed cleanly."""
        if self.lost:
            self._find_again(tile, now)
            return None
        target = self._best_match(tile, now)
        if target is None:
            self._strange_tile(tile, now)
            return None
        self._strange = 0
        if target == self.index:
            return None  # only a short misreading
        if self._before and target == self._before[0]:
            self.index, self._entered, before = self._before
            self._distance += before
            self._sure, self._before = True, None
            return None

        count = len(self.track.sections)
        passed = None
        if (self.index + 1) % count == target:
            if self._sure and not self.held_up:
                passed = self.index
                self._measure(now)
        else:
            self.misread.append((self.index, tile))
            if tile == START_TILE and (target - self.index) % count > LOOK_AHEAD:
                self.lap_fits = False
        self._enter(target, now)
        return passed

    def start_lap(self) -> None:
        self.misread = []
        self.lap_fits = True

    def _best_match(self, tile: int, now: float) -> int | None:
        """The section that fits this tile and the distance best, or None."""
        sections = self.track.sections
        count = len(sections)
        if tile == START_TILE:
            return 0  # there is only one, and it is the most reliable tile
        following = (self.index + 1) % count
        matches = []  # (error in distance, section)
        if self._before and sections[self._before[0]].tile == tile and now - self._entered < GO_BACK_SECONDS:
            matches.append((0.0, self._before[0]))
        if self.section.tile == tile:
            matches.append((max(0.0, self._distance - self.section.length), self.index))
        if sections[following].tile == tile:
            # By far the most likely one, so its error counts only half.
            matches.append((abs(self._distance - self.section.length) / 2, following))
        predicted = self.section.length + sections[following].length
        for ahead in range(2, min(LOOK_AHEAD, count - 1) + 1):
            index = (self.index + ahead) % count
            error = abs(self._distance - predicted)
            if sections[index].tile == tile and error < predicted * TOLERANCE:
                matches.append((error, index))
            predicted += sections[index].length
        return min(matches)[1] if matches else None

    def _strange_tile(self, tile: int, now: float) -> None:
        self.misread.append((self.index, tile))
        self._strange += 1
        if self._strange >= MAX_STRANGE:
            self.lost = True
            self.lap_fits = False
            self._locator = Locator(self.track.as_lap().tiles)
            self._locator.on_tile(tile)
        elif self._distance > self.section.length * NEXT_FROM:
            # Most likely the next section, with a wrong code.
            self._before = (self.index, self._entered, self._distance)
            self._enter((self.index + 1) % len(self.track.sections), now, sure=False)

    def _find_again(self, tile: int, now: float) -> None:
        index = self._locator.on_tile(tile)
        if tile == START_TILE:
            index = 0
        if index is not None:
            self.lost = False
            self._strange = 0
            self._enter(index, now)
        elif self._locator.failed:
            self._locator = Locator(self.track.as_lap().tiles)
            self._locator.on_tile(tile)

    def _enter(self, index: int, now: float, sure: bool = True) -> None:
        self.index = index
        self._entered = now
        self._distance = self._distance_seen = 0.0
        self._sure = sure
        if sure:
            self._before = None
        self._braking = False
        self.held_up = False

    def _measure(self, now: float) -> None:
        if len(self.expected) < len(self.track.sections):
            self.expected.append(self.section.length)
            self.measured.append(self._distance)
        # A misread tile can make a section look much longer or shorter than it is.
        old, learned = self.section.length, self.section.duration * self.track.learn_throttle
        shortest = max(old * MAX_SHRINKING, learned * SHORTEST)
        self.section.length = round(max(min(self._distance, old * MAX_GROWTH), shortest), 2)
        self.section.seconds = round(now - self._entered, 3)

    # ---- Throttle ----

    def throttle(self) -> int:
        if self.lost:
            return self.track.learn_throttle
        next_speed = self.track.sections[(self.index + 1) % len(self.track.sections)].speed
        if next_speed >= self.section.speed:
            return self.section.speed
        remaining = self.section.length - self._distance
        if not self._braking and remaining <= self._braking_distance(next_speed) * self.section.brake_margin:
            self._braking = True
        if not self._braking:
            return self.section.speed
        # No throttle at all slows the car down fastest. Once it is slow enough, hold the speed.
        return 0 if self._speed > next_speed else next_speed

    def _braking_distance(self, target: int) -> float:
        """How far the car rolls without throttle until it is as slow as with this throttle."""
        if self._speed <= target:
            return 0.0
        return self._settings.response_seconds * (self._speed - target) + REACTION_SECONDS * self._speed

    def sent(self, throttle: int, wanted: int, now: float) -> None:
        """Call with every command: what the car got, and what throttle() had asked for."""
        passed = now - self._last_command
        self._last_command = now
        # The same formula as for a hot cup that cools down: fast at first, then slower.
        remaining = math.exp(-passed / self._settings.response_seconds)
        self._speed = throttle + (self._speed - throttle) * remaining
        self._distance += self._speed * passed
        if throttle < wanted:
            self.held_up = self.was_held_up = True

    # ---- Estimates ----

    def progress(self) -> float:
        """Estimated position in the section, 0 to 1."""
        return min(1.0, self._distance / self.section.length)

    def progress_seen(self) -> float:
        """The same, at the moment when the car last reported a tile."""
        return min(1.0, self._distance_seen / self.section.length)

    def overdue(self, now: float) -> bool:
        too_far = self._distance > self.section.length * OVERDUE_FACTOR
        return not self.lost and not self.held_up and too_far and now - self._entered > OVERDUE_MINIMUM

    def lap_share(self) -> float:
        """Estimated place on the track, 0 to 1."""
        durations = [section.duration for section in self.track.sections]
        done = sum(durations[: self.index]) + durations[self.index] * self.progress()
        return done / sum(durations) % 1

    def expected_lap_time(self) -> float:
        return sum(section.seconds for section in self.track.sections)
