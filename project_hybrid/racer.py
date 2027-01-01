"""Race mode: follow the map, be fast where it is allowed, slow down in time.

The car reports no speed and no position inside a section. So the racer estimates
where it is from the time: it knows how long the section took the last time, and
with which throttle.
"""

from project_hybrid.settings import Settings
from project_hybrid.trackmap import START_TILE, Section, TrackMap

# A section that takes this much longer than expected means: the car left the track
# but keeps reporting its last tile, or something holds it.
OVERDUE_FACTOR = 3.0
OVERDUE_MINIMUM = 1.5  # s


class Racer:
    """Create one at the moment the car enters a section."""

    def __init__(self, track: TrackMap, settings: Settings, now: float, index: int = 0):
        self.track = track
        self.index = index  # the section the car is in
        self.lost = False  # the tiles do not fit the map: slow until the next start/finish
        self.last_seen = now  # when the car last reported a tile
        self.held_up = False  # another car was in the way in this section
        self.was_held_up = False  # ... or in an earlier one
        self._last_slowed = now
        self._settings = settings
        self._entered = now
        # Seconds in each section on the first pass, as expected from the map and as measured.
        self.expected: list[float] = []
        self.measured: list[float] = []

    @property
    def section(self) -> Section:
        return self.track.sections[self.index]

    def on_tile(self, tile: int, now: float) -> None:
        """Call when the tile changes."""
        sections = self.track.sections
        following = (self.index + 1) % len(sections)
        if not self.lost and sections[following].tile == tile:
            if len(self.expected) < len(sections):
                self.expected.append(self._expected_duration())
                self.measured.append(now - self._entered)
            if not self.held_up:  # otherwise the time says nothing about this throttle
                self.section.measured_duration = round(now - self._entered, 3)
                self.section.measured_throttle = self.section.speed
            self.index = following
        elif tile == START_TILE:
            self.index = 0  # the line is the one place we always recognise
            self.lost = False
        else:
            self.lost = True
        self._entered = now
        self.held_up = False

    def sent(self, throttle: int, wanted: int, now: float) -> None:
        """Call with every command: what the car got, and what throttle() had asked for."""
        if throttle < wanted:
            self.held_up = self.was_held_up = True
            # With half the throttle, time counts only half for the estimated place.
            self._entered += (now - self._last_slowed) * (1 - throttle / wanted)
        self._last_slowed = now

    def throttle(self, now: float) -> int:
        if self.lost:
            return self.track.learn_throttle
        next_speed = self.track.sections[(self.index + 1) % len(self.track.sections)].speed
        brake_after = self._expected_duration() * (1 - self._settings.brake_share)
        if next_speed < self.section.speed and now - self._entered > brake_after:
            return next_speed
        return self.section.speed

    def progress(self, now: float) -> float:
        """Estimated position in the section, 0 to 1."""
        return min(1.0, (now - self._entered) / self._expected_duration())

    def overdue(self, now: float) -> bool:
        limit = max(OVERDUE_MINIMUM, self._expected_duration() * OVERDUE_FACTOR)
        return not self.lost and not self.held_up and now - self._entered > limit

    def lap_share(self, now: float) -> float:
        """Estimated place on the track, 0 to 1."""
        durations = [section.duration for section in self.track.sections]
        done = sum(durations[: self.index]) + durations[self.index] * self.progress(now)
        return done / sum(durations) % 1

    def expected_lap_time(self) -> float:
        return sum(s.measured_duration * s.measured_throttle / s.speed for s in self.track.sections)

    def _expected_duration(self) -> float:
        """Assumes that twice the throttle means twice the speed.

        That is not exact, but speeds only change in small steps, and the last
        measurement corrects it every lap.
        """
        section = self.section
        return section.measured_duration * section.measured_throttle / section.speed
