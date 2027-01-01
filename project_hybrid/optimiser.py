"""The optimiser: a little faster every clean lap, and it remembers where that was too much."""

from project_hybrid.settings import Settings
from project_hybrid.tiles import TileType, is_straight
from project_hybrid.trackmap import TrackMap


class Optimiser:
    """Changes section.speed and section.limit of a track. Saving is up to the caller."""

    def __init__(self, track: TrackMap, settings: Settings, tiles: dict[int, TileType]):
        self.track = track
        self._settings = settings
        self._tiles = tiles

    def clean_lap(self) -> bool:
        """Raise every section by one small step. Returns False if all are at their maximum."""
        raised = False
        for section in self.track.sections:
            straight = is_straight(section.tile, self._tiles)
            step = self._settings.straight_step if straight else self._settings.curve_step
            maximum = self._settings.throttle_cap
            if section.limit is not None:
                maximum = min(maximum, section.limit)
            speed = min(section.speed + step, maximum)
            raised = raised or speed > section.speed
            section.speed = speed
        return raised

    def left_track(self, index: int, near_end: bool) -> list[int]:
        """The car left the track, and this was the last section it reported. Lower it for good.

        Its neighbours can be the real cause, so they are lowered as well:
        - the section before, if it is faster: the car may have come in too fast
        - the section after, if the car was near the end: it may have left the track
          right at the next tile, before it could report it
        Returns the numbers of the lowered sections.
        """
        sections = self.track.sections
        lowered = [index]
        before = (index - 1) % len(sections)
        if sections[before].speed > sections[index].speed:
            lowered.append(before)
        after = (index + 1) % len(sections)
        if near_end and after not in lowered:
            lowered.append(after)
        for number in lowered:
            section = sections[number]
            section.limit = max(section.speed - self._settings.step_back, self.track.learn_throttle)
            section.speed = section.limit
        return lowered
