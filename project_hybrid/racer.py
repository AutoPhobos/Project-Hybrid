"""Race mode: where is the car, and how much throttle does it get there?

The car reports the speed of its wheels, but not where it is inside a section, and now and
then it misreads a tile. So the racer adds the speed up to a distance. The unit of speed is
the same as for the throttle, so the unit of distance is "throttle x seconds". How long a
section is in this unit gets measured again on every pass. The car also counts the pieces of
track, which corrects the distance inside long sections.

The throttle works like a speed that the car tries to reach at once. A big jump makes the
wheels spin, and the car slides off. So the throttle only changes gradually, and the car
starts braking early enough to be slow when the curve begins.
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
NEW_LENGTH_SHARE = 0.4  # averages out that the tiles only arrive every 0.05 s
SHORTEST = 0.4  # and never shorter than this share of the length in the learning laps
GO_BACK_SECONDS = 0.25  # a tile that fits the section before, this soon: still in that one
REACTION_SECONDS = 0.15  # tiles and commands are only sent about every 0.05 s each
MAX_MISSING = 45  # the car may drive this far without a tile. One piece of track is about 36
MISSING_SECONDS = 0.4
# When the car has to slow down more than planned, for example because a curve comes early:
HARD_BRAKING = 1.7  # times braking in settings.toml
ALMOST_THROUGH = 0.85  # only before this share of a section, the piece count is fully trusted
# After a start, the car drives the first lap gently: it was put on the track by hand, and the
# tyres, the battery or the track may not be like the last time.
WARM_UP_PACE = 0.7  # share of the learned speeds at first, and then more in every section
SIDE_TOLERANCE = 1.15  # the measured speed jumps around a bit
NEXT_FROM = 0.6  # from this share of a section on, a strange tile is taken for the next section


class Racer:
    """Create one at the moment the car enters a section."""

    def __init__(
        self, track: TrackMap, settings: Settings, now: float, index: int = 0, warm_up: bool = False
    ):
        self.track = track
        self.index = index  # the section the car is in
        self.lost = False  # slow, until the order of the tiles shows the place again
        self.last_seen = now  # when the car last reported a tile
        self.misread: list[tuple[int, int]] = []  # what did not fit in this lap: section, tile
        self.lap_fits = True  # False: in this lap, the car was not where the map says
        self._warm_up = len(track.sections) if warm_up else 0  # sections left to drive gently
        self.held_up = False  # another car was in the way in this section
        self.was_held_up = False  # ... or in an earlier one
        self._settings = settings
        self._entered = now
        self.history: list[tuple[int, float]] = []  # passed sections, and how far the car drove in them
        self.curves: frozenset[int] = frozenset()  # the sections that are curves, set by the driver
        self._pace = 1.0
        self._curve_speed: float | None = None  # not faster than this in curves
        self.practise = True  # False in a battle: nothing is learned or tried out
        self._distance = 0.0  # measured, since the car entered the section
        self._shift = 0.0  # correction of the distance, from counting the pieces
        self._counter: int | None = None  # the last piece count of the car
        self._counted: int | None = 0  # new pieces since the car entered the section
        self._other_count: dict[int, int] = {}  # by section: a count that differs from the map
        self._distance_seen = 0.0  # the same, at the last reported tile
        self._sure = True  # False: this section was entered with a strange tile
        self._before: tuple[int, float, float] | None = None  # to go back if that was wrong
        self._strange = 0
        self._odd = False  # the last tile was ignored as misread
        self.look_again = False  # it is still there one piece later, so call on_tile() with it again
        self._locator: Locator | None = None
        self._last_command = self._last_speed_time = now
        self._speed = float(track.learn_throttle)  # measured
        self._ramp = self._wanted = float(track.learn_throttle)  # throttle, before it is rounded
        # Length of each section on the first pass, as expected from the map and as measured.
        self.expected: list[float] = []
        self.measured: list[float] = []

    @property
    def section(self) -> Section:
        return self.track.sections[self.index]

    # ---- Position ----

    def moved(self, speed: float, now: float, pieces: int | None = None) -> None:
        """Call for every notification, before on_tile(), with what the car reports."""
        self._distance += (self._speed + speed) / 2 * (now - self._last_speed_time)
        self._speed = speed
        self._last_speed_time = now
        if pieces is not None and self._counter is not None and pieces != self._counter:
            self.look_again = self._odd
            if self._counted is not None:
                self._counted += (pieces - self._counter) % 256
                if 0 < self._counted < self.section.pieces:
                    self._shift = self.section.length * self._counted / self.section.pieces - self._distance
        self._counter = pieces

    def seen(self, now: float) -> None:
        """Call when the car reports any tile, also the same one as before."""
        self.last_seen = now
        self._distance_seen = self._distance

    def on_tile(self, tile: int, now: float) -> int | None:
        """Call when the tile changes. Returns a section that the car has passed cleanly."""
        self._odd = self.look_again = False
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
            self._shift, self._counted = 0.0, None
            self._sure, self._before = True, None
            return None

        count = len(self.track.sections)
        passed = None
        if (self.index + 1) % count == target:
            if self._sure:
                self.history.append((self.index, self._distance))
            if self._sure and not self.held_up:
                # Driven gently, it does not show that the learned speed works.
                passed = None if self._warm_up else self.index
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
        inside = self._surely_inside()
        if sections[following].tile == tile and not inside:
            # By far the most likely one, so its error counts only half.
            matches.append((abs(self._distance - self.section.length) / 2, following))
        predicted = self.section.length + sections[following].length
        pieces = self.section.pieces + sections[following].pieces
        counted = self._counted if self._counter is not None else None
        for ahead in range(2, min(LOOK_AHEAD, count - 1) + 1):
            index = (self.index + ahead) % count
            error = abs(self._distance - predicted)
            if sections[index].tile == tile and error < predicted * TOLERANCE:
                if counted is None or counted >= pieces:
                    matches.append((error, index))
            predicted += sections[index].length
            pieces += sections[index].pieces
        return min(matches)[1] if matches else None

    def _surely_inside(self) -> bool:
        """The car has not passed all pieces of this section yet, so any other tile is misread."""
        fewer = self._counted is not None and self._counter is not None and self._counted < self.section.pieces
        return fewer and self._distance < self.section.length * ALMOST_THROUGH

    def _strange_tile(self, tile: int, now: float) -> None:
        self.misread.append((self.index, tile))
        self._strange += 1
        if self._strange >= MAX_STRANGE:
            self.lost = True
            self.lap_fits = False
            self._locator = Locator(self.track.sections, entered=True)
            self._locator.on_tile(tile)
            self._distance = self._distance_seen = self._shift = 0.0
        elif self._distance > self.section.length * NEXT_FROM and not self._surely_inside():
            # Most likely the next section, with a wrong code.
            self._before = (self.index, self._entered, self._distance)
            self._enter((self.index + 1) % len(self.track.sections), now, sure=False)
        else:
            self._odd = True

    def _find_again(self, tile: int, now: float) -> None:
        index = self._locator.on_tile(tile, self._distance)
        self._distance = self._distance_seen = 0.0
        if tile == START_TILE:
            index = 0
        if index is not None:
            self.lost = False
            self._strange = 0
            self._enter(index, now)
        elif self._locator.failed:
            self._locator = Locator(self.track.sections, entered=True)
            self._locator.on_tile(tile)

    def _enter(self, index: int, now: float, sure: bool = True) -> None:
        self.index = index
        self._warm_up = max(0, self._warm_up - 1)
        self._entered = now
        self._distance = self._distance_seen = self._shift = 0.0
        self._counted = 0
        self._sure = sure
        if sure:
            self._before = None
        self.held_up = False

    def _measure(self, now: float) -> None:
        if len(self.expected) < len(self.track.sections):
            self.expected.append(self.section.length)
            self.measured.append(self._distance)
        # A misread tile can make a section look much longer or shorter than it is.
        old, learned = self.section.length, self.section.duration * self.track.learn_throttle
        shortest = max(old * MAX_SHRINKING, learned * SHORTEST)
        measured = max(min(self._distance, old * MAX_GROWTH), shortest)
        self.section.length = round(old + (measured - old) * NEW_LENGTH_SHARE, 2)
        self.section.seconds = round(now - self._entered, 3)
        if self._counted and self._counted != self.section.pieces:
            if self._other_count.get(self.index) == self._counted:  # the same one twice: believe it
                self.section.pieces = self._counted
            self._other_count[self.index] = self._counted

    # ---- Throttle ----

    def throttle(
        self,
        now: float,
        ceiling: float | None = None,
        pace: float = 1.0,
        practise: bool = True,
        curve_speed: float | None = None,
    ) -> int:
        """Changes gradually, so the wheels don't spin. For the other values see traffic.Orders."""
        self.practise = practise
        self._curve_speed = curve_speed
        if practise:  # the cars in a battle have to start with the same pace
            pace *= self.warm_up_pace
        self._pace = pace
        target = self.track.learn_throttle if self.lost else self._target_speed(pace)
        if not practise or (ceiling is not None and ceiling < target):
            self.held_up = self.was_held_up = True
        if ceiling is not None:
            if ceiling <= 0:  # something is in the way
                self._wanted = 0.0
                return 0
            target = min(target, ceiling)
        passed = now - self._last_command
        highest = self._ramp + self._settings.acceleration * passed
        lowest = self._ramp - self._settings.braking * HARD_BRAKING * passed
        self._wanted = max(lowest, min(highest, target))
        return round(self._wanted)

    @property
    def warm_up_pace(self) -> float:
        """Rises to 1 during the first lap after a start."""
        return 1 - (1 - WARM_UP_PACE) * self._warm_up / len(self.track.sections)

    def _speed_in(self, section: Section) -> float:
        # While practising, the speed is one step higher than what has worked.
        return section.speed if self.practise else min(section.clean or section.speed, section.speed)

    def too_fast_for_the_side(self) -> bool:
        """In a curve, and still faster than this car may be at the side of the track."""
        if self._curve_speed is None or self.index not in self.curves:
            return False
        return self._speed > self._curve_speed * SIDE_TOLERANCE

    def battle_speed(self) -> float:
        """What this section allows at the moment, without practising."""
        return self._speed_in(self.section) * self._pace

    def _pace_in(self, index: int, pace: float) -> float:
        speed = self._speed_in(self.track.sections[index]) * pace
        if self._curve_speed is not None and index in self.curves:
            speed = min(speed, self._curve_speed)
        return speed

    def _target_speed(self, pace: float) -> float:
        """As fast as this section allows, but slow enough for all that come after it."""
        sections = self.track.sections
        speed = self._pace_in(self.index, pace)
        # For a small difference in speed the braking distance is tiny, so a longer one alone would
        # hardly change anything. That is why the reserve for the reaction grows, too.
        reaction = REACTION_SECONDS * self.section.brake_margin * self._speed
        distance = self.section.length - self._distance - self._shift - reaction
        before = self.section
        for step in range(1, len(sections)):
            index = (self.index + step) % len(sections)
            following = sections[index]
            braking = self._settings.braking / before.brake_margin
            # How fast the car can be here, to be slow enough there after this distance.
            entry = self._pace_in(index, pace)
            speed = min(speed, math.sqrt(entry**2 + 2 * braking * max(0.0, distance)))
            distance += following.length
            before = following
        return speed

    def sent(self, throttle: int, wanted: int, now: float) -> None:
        """Call with every command: what the car got, and what throttle() had asked for."""
        self._last_command = now
        if throttle < wanted:
            self.held_up = self.was_held_up = True
            self._ramp = float(throttle)
        else:
            self._ramp = self._wanted

    # ---- Estimates ----

    def progress(self) -> float:
        """Estimated position in the section, 0 to 1."""
        return max(0.0, min(1.0, (self._distance + self._shift) / self.section.length))

    def progress_seen(self) -> float:
        """The same, at the moment when the car last reported a tile."""
        return max(0.0, min(1.0, (self._distance_seen + self._shift) / self.section.length))

    def missing(self, now: float) -> bool:
        """The car has been driving without reading any track."""
        too_far = self._distance - self._distance_seen > MAX_MISSING
        return too_far and now - self.last_seen > MISSING_SECONDS

    def longer_than_map(self) -> bool:
        """Call when the tile is still the same. The car has passed a whole piece more than this
        section has, and reads the same tile on the next one, too: this is another track."""
        more = self._counted is not None and self._counted > self.section.pieces
        return more and not self.lost and self._distance > self.section.length * (1 + TOLERANCE)

    def overdue(self, now: float) -> bool:
        longest = self.section.length * OVERDUE_FACTOR
        slowest = min(self.section.speed, self.track.learn_throttle)
        elapsed = now - self._entered
        too_long = self._distance > longest or elapsed > longest / slowest
        return not self.lost and not self.held_up and too_long and elapsed > OVERDUE_MINIMUM

    def learned_speed(self) -> float:
        """Average of a whole lap. Braking and speeding up are left out."""
        sections = self.track.sections
        seconds = sum(section.length / self._speed_in(section) for section in sections)
        return sum(section.length for section in sections) / seconds

    def place(self) -> float:
        """Estimated place on the track, in pieces since start/finish."""
        done = sum(section.pieces for section in self.track.sections[: self.index])
        return done + self.section.pieces * self.progress()
