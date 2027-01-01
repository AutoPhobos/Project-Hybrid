"""The optimiser: makes every section faster after every clean pass, and remembers limits.

Two things are learned:
- the throttle of a section. In curves this is the speed that the car can hold.
- where to brake at the end of a section, when the next one is slower. Straights never
  get slower because of a curve behind them, the car just brakes earlier.

Only one of the two changes at a time: first the curve finds its speed, then the braking
before it gets later. So when the car leaves the track, it is clear what was too much.
"""

import math

from project_hybrid.settings import Settings
from project_hybrid.tiles import TileType, is_straight
from project_hybrid.trackmap import Section, TrackMap

# One step is at least straight_step or curve_step, but also grows with the speed:
# this share of the throttle per step_factor.
STEP_SHARE = 0.04
# Our car took all its curves cleanly at 60. Above this speed the steps in curves are only half
# as big, because every step could be the one too much.
CAREFUL_FROM = 50

BRAKE_LATER = 0.9  # braking distance after every clean pass
BRAKE_EARLIER = 1.4  # braking distance after leaving the track
MAX_BRAKE_MARGIN = 4.0
ENOUGH_BRAKE_MARGIN = 2.5  # braking this gently can't be the reason any more

# Where in a section the car left the track
NEAR_START = 0.4
NEAR_END = 0.75
SHORTER = 0.8  # correction of the length if the car left a straight before its end

# The car flies off again and again without completing a lap: the speeds are wrong everywhere,
# not only in the curve where it happened. Then the whole track gets this much slower each time.
# Near the limit, flying off twice in a row is normal, unless it happens right after the start.
SLOWER_EVERYWHERE = 0.8
MANY_EXITS = 3
MANY_EXITS_EARLY = 2

# The car may have left the track by accident. So after this many clean passes at the limit,
# the limit rises by 1. But it stays step_back below the speed that was too much here.
RETRY_AFTER = 20


class Optimiser:
    """Changes the sections of a track. Saving is up to the caller."""

    def __init__(self, track: TrackMap, settings: Settings, tiles: dict[int, TileType], slowest: int):
        """slowest: no section ever gets less throttle than this."""
        self.track = track
        self._settings = settings
        self._tiles = tiles
        self._slowest = slowest
        self._pace = 1.0  # when the car left the track, see left_track()

    def passed(self, index: int) -> None:
        """The car has passed this section cleanly and is in the next one now."""
        section = self.track.sections[index]
        section.clean = max(section.clean or 0, section.speed)
        if section.limit is not None and section.speed >= section.limit:
            section.passes += 1
        before = self.track.sections[index - 1]
        if not self._raise(section) and before.speed > section.speed:
            before.brake_margin = max(before.brake_margin * BRAKE_LATER, before.brake_minimum)
        self._share(section)

    def found_limit(self, index: int) -> bool:
        """This section does not get faster any more, except in tiny steps."""
        section = self.track.sections[index]
        return section.limit is not None or section.speed >= self._settings.throttle_cap

    def new_limit(self, index: int, share: float) -> bool:
        """Try more speed than before, because something else has changed here. False: not possible."""
        section = self.track.sections[index]
        limit = min(self._settings.throttle_cap, round(section.speed * (1 + share)))
        if limit <= section.speed:
            return False
        section.limit = limit
        section.too_fast = None
        section.passes = 0
        return True

    def straights_at_cap(self) -> bool:
        cap = self._settings.throttle_cap
        return all(s.speed >= cap for s in self.track.sections if is_straight(s.tile, self._tiles))

    def left_track(
        self, index: int, progress: float, pace: float = 1.0, early: bool = False, undone: bool = False
    ) -> list[str]:
        """The car left the track. Returns what has changed.

        index, progress: its last known place.
        pace: the share of the learned speeds that it was driving with.
        early: it had not even driven half a lap since the start.
        undone: what was too much is known and has been changed already.
        """
        self.track.exits += 1
        self._pace = pace
        changes = [] if undone else self._blame(index, progress)
        if self.track.exits >= (MANY_EXITS_EARLY if early else MANY_EXITS):
            for section in self.track.sections:
                section.speed = max(self._slowest, round(section.speed * SLOWER_EVERYWHERE))
                # Not as a limit: the car may get faster again as soon as it completes laps.
                section.clean = min(section.clean, section.speed) if section.clean else None
            times = f"{self.track.exits} times in a row"
            changes.append(f"Left the track {times} without a complete lap, so the whole track gets slower")
        return changes

    def _blame(self, index: int, progress: float) -> list[str]:
        """Find out which speed or which braking was too much, and change that."""
        sections = self.track.sections
        before, section = sections[index - 1], sections[index]
        after = sections[(index + 1) % len(sections)]
        straight = is_straight(section.tile, self._tiles)
        if progress < NEAR_START and straight and not is_straight(before.tile, self._tiles):
            return self._lower(before)  # it slid out at the end of the curve
        if progress < NEAR_START and before.speed > section.speed:
            return self._too_fast_into(section, before)
        if (straight or progress > NEAR_END) and after.speed < section.speed:
            # Probably right at the next tile, before the car could report it.
            if progress > NEAR_END:
                return self._too_fast_into(after, section)
            # But that was much too early: the straight is shorter than on the map.
            section.length *= SHORTER
            return [f"{self._name(section)} seems to be shorter, the car brakes earlier there"]
        changes = self._lower(section)
        if progress > NEAR_END and not is_straight(after.tile, self._tiles):
            changes += self._lower(after)
        return changes

    def _too_fast_into(self, section: Section, before: Section) -> list[str]:
        """Was the section itself too fast, or did the car brake too late for it?"""
        worked_before = section.clean is not None and section.clean >= section.speed
        if worked_before and before.brake_margin < ENOUGH_BRAKE_MARGIN:
            return [self._brake_earlier(before)]
        return self._lower(section)

    def _raise(self, section: Section) -> bool:
        straight = is_straight(section.tile, self._tiles)
        step = self._settings.straight_step if straight else self._settings.curve_step
        careful = not straight and section.speed >= CAREFUL_FROM
        step = max(step, round(section.speed * STEP_SHARE * step / (2 if careful else 1)))
        maximum = self._settings.throttle_cap
        if section.limit is not None:
            step_back = self._settings.step_back
            highest = section.too_fast - step_back if section.too_fast else maximum
            at_limit = section.speed >= section.limit and section.limit < highest
            if at_limit and section.passes >= RETRY_AFTER:
                section.limit += 1
                section.passes = 0
            maximum = min(maximum, section.limit)
            step = min(step, max(0, math.ceil((maximum - section.speed) / 2)))
        before = section.speed
        section.speed = min(before + step, maximum)
        return section.speed > before

    def _share(self, source: Section) -> None:
        """What works in one curve is worth a try in the others of its kind, if they are not longer."""
        same = [s for s in self.track.sections if s.tile == source.tile and s is not source]
        limits = [s.limit for s in [*same, source] if s.limit is not None]
        speed = min([source.speed, *limits])
        for section in same:
            if section.limit is None and section.pieces <= source.pieces:
                section.speed = max(section.speed, speed)

    def _lower(self, section: Section) -> list[str]:
        section.speed = max(self._slowest, round(section.speed * self._pace))  # what it really drove
        step_back = max(self._settings.step_back, round(section.speed * STEP_SHARE * 2))
        section.too_fast = section.speed
        section.limit = max(section.speed - step_back, self._slowest)
        # Go back to what worked. If even that was too fast this time, forget it.
        section.clean = min(section.clean or section.limit, section.limit)
        section.speed = section.clean
        section.passes = 0
        if not is_straight(section.tile, self._tiles):
            for other in self.track.sections:  # the same curve elsewhere: no need to fly off there, too
                if other.tile == section.tile and other.too_fast is None:
                    other.limit = max(section.limit, other.clean or 0)
                    other.speed = min(other.speed, other.limit)
        return [f"{self._name(section)} gets throttle {section.limit} at most from now on"]

    def _brake_earlier(self, section: Section) -> str:
        section.brake_margin = min(section.brake_margin * BRAKE_EARLIER, MAX_BRAKE_MARGIN)
        # Found, so don't try it later again. It is the same car everywhere, so the other
        # sections can learn from it, too.
        for other in self.track.sections:
            other.brake_minimum = max(other.brake_minimum, section.brake_margin)
            other.brake_margin = max(other.brake_margin, other.brake_minimum)
        return f"Left the track at the end of {self._name(section).lower()}, the car brakes earlier now"

    def _name(self, section: Section) -> str:
        number = next(i for i, other in enumerate(self.track.sections, start=1) if other is section)
        name = self._tiles[section.tile].name if section.tile in self._tiles else f"0x{section.tile:02X}"
        return f"Section {number} ({name})"
