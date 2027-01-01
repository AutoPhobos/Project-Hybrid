"""Decides what the car gets, and keeps the state the dashboard shows.

No Bluetooth, no asyncio and no real clock in here: the caller passes the
notifications in and asks for the next command. So tests can run it at full speed.
"""

import time
from collections import deque
from collections.abc import Callable
from dataclasses import replace

from project_hybrid import protocol
from project_hybrid.driver import LEARN_ALONE, Driver
from project_hybrid.layout import PIECE_LENGTH, LiveMap, Shape, draw, piece_angle
from project_hybrid.line import LineChoice, LinePlan, limit_change
from project_hybrid.safety import Watchdog
from project_hybrid.settings import Settings, Training
from project_hybrid.tiles import TileType, describe_tile, is_straight
from project_hybrid.trackmap import START_TILE, TrackMap, TrackStore
from project_hybrid.traffic import Orders, Position

# After leaving the track in a learning lap, the next try is this much slower,
# but never slower than learn_throttle in settings.toml.
LEARN_STEP_BACK = 4

# Without a tile for this long, the other cars treat this one as an obstacle.
# It gets its own stop a bit later, see no_tile_seconds.
MISSING_SECONDS = 0.5

# With so many tiles in a lap that don't fit, the dashboard shows the live map instead of the saved one.
MAX_ODD_TILES = 3

AT_SIDE = 0.8  # with this share of the steering, a car counts as being at the side


class Controller:
    """The car only moves between start() and stop(). At any other time it gets stop commands."""

    def __init__(
        self,
        settings: Settings,
        tiles: dict[int, TileType],
        store: TrackStore,
        clock: Callable[[], float] = time.monotonic,
        on_event: Callable[[str], None] = lambda text: None,
    ):
        self.settings = settings
        self.tiles = tiles
        self.store = store
        self.training = Training()
        self.line = LineChoice()
        self.shown_line: LineChoice | None = None  # see Driver
        self.hotlap = False  # see Driver
        self.driving = False
        self.driver: Driver | None = None  # stays after a stop, so the dashboard can show the result
        self.throttle = 0  # what the last command contained
        self.steer = 0  # the same
        self.place = 0.0  # where in its lane the car should be, -1 left to 1 right
        self.stop_reason: str | None = None
        self.stopped_off_track = False
        self.left_at: str | None = None  # where and how fast the car last left the track
        self._assist = protocol.ASSIST_HIGH  # of the last command
        self._at_side = False  # the car has moved to the side of the track, for overtaking
        self._on_line = False  # the last command was for the racing line, not for a side
        self._on_line_seen = False  # the same, when the car last reported a tile
        self._last_throttle = 0  # when the car last reported a tile
        self.events = deque(maxlen=50)  # newest last
        self.recent_tiles = deque(maxlen=12)  # newest last
        self._clock = clock
        self._on_event = on_event
        # The garage sets these two when there are several cars.
        self.orders: Callable[[], Orders] = Orders
        self.on_stop: Callable[[], None] = lambda: None
        self.learns_from_mistakes = True  # False: leaving the track does not change the speeds
        self._learn_reduction = 0
        self._track_changed = False  # True: do not trust the last track at the next start
        self._watchdog: Watchdog | None = None
        self._telemetry: protocol.Telemetry | None = None
        self._telemetry_time = float("-inf")
        self._live = LiveMap(tiles)
        self._last_track = store.last_used()  # shown until the car drives

    @property
    def has_telemetry(self) -> bool:
        return self._clock() - self._telemetry_time <= self.settings.no_telemetry_seconds

    def now(self) -> float:
        return self._clock()

    def start(self, alone: bool = True, steer: int = 0, on_grid: bool = False) -> None:
        """
        alone: no other car is on the track. Only then may the car learn a new track.
        steer: with the wheels turned like this, for a start side by side.
        on_grid: the car stands at start/finish.
        """
        if self.driving:
            return
        if not self.has_telemetry:
            raise RuntimeError("the car is connected but sends no data")
        known_track = None if self._track_changed else self.store.last_used()
        if not known_track and not alone:
            raise RuntimeError(LEARN_ALONE)
        now = self._clock()
        settings = self.training.apply(self.settings)
        slowest = self.settings.learn_throttle
        learn_throttle = max(slowest, settings.learn_throttle - self._learn_reduction)
        self.driver = Driver(
            replace(settings, learn_throttle=learn_throttle),
            self.tiles,
            self.store,
            now,
            self.event,
            slowest=slowest,
            known_track=known_track,
            may_learn=alone,
            line=self.line,
            shown_line=self.shown_line,
            on_grid=on_grid,
            hotlap=self.hotlap,
        )
        self._track_changed = False
        self._live.restart()
        self.stopped_off_track = False
        self.left_at = None
        self._assist = protocol.ASSIST_HIGH
        self._at_side = self._on_line = self._on_line_seen = False
        self._watchdog = Watchdog(self.settings, now)
        self.driving = True
        self.steer = steer
        self.event("Started")
        if self.line != LineChoice() and not self.hotlap:
            self.event(f"Line: {self.line.key}")

    def stop(self, reason: str) -> None:
        was_driving = self.driving
        self.driving = False
        self.throttle = 0
        self.steer = 0
        self.place = 0.0
        self.stop_reason = reason
        self.event(f"Stopped: {reason}")
        if was_driving:
            try:
                if self.driver.track:
                    self.driver.track.angles.update(self._live.angles)
                self.driver.save()
            except OSError as error:  # a full disk must not get in the way of stopping
                self.event(f"The speeds could not be saved: {error}")
            self.on_stop()

    def position(self, number: int) -> Position | None:
        """Where the car is on the map, for the other cars. None = it does not know."""
        racer = self.driver.racer if self.driver else None
        if not racer or racer.lost:
            return None
        sections = racer.track.sections
        return Position(
            number,
            tiles=tuple(section.tile for section in sections),
            place=racer.place(),
            lap=sum(section.pieces for section in sections),
            speed=self.throttle,
            learned=racer.learned_speed(),
            standing=self._clock() - racer.last_seen > MISSING_SECONDS,
        )

    def _left_track(self) -> None:
        if self.driver.racer:
            self.driver.left_track()
        elif self.driver.settings.learn_throttle > self.settings.learn_throttle:
            self._learn_reduction += LEARN_STEP_BACK
            self.event("Left the track while learning, the next try is slower")

    def track_changed(self) -> None:
        """The user has rebuilt the track. Saved tracks stay, but the next start learns first."""
        if self.driving:
            return
        self._track_changed = True
        self._learn_reduction = 0
        self.driver = None
        self._last_track = None
        self._live.restart()
        self.event("The next start learns the track again")

    def reset_speeds(self) -> None:
        if self.driving or not self.driver or not self.driver.track:
            return
        self.driver.reset_speeds()
        self.event("Speeds and limits of this track are reset")

    def next_command(self) -> bytes:
        """The frame to send now. Never raises: on any error the car stops."""
        if not self.driving:
            return protocol.stop_command()
        try:
            now = self._clock()
            problem = self._watchdog.problem(now) or self.driver.problem(now)
            if problem:
                self.stopped_off_track = problem.left_track
                if problem.left_track:
                    self.left_at = self.driver.last_place(self._last_throttle)
                    self.event(f"Left the track {self.left_at}")
                self.stop(problem.text)
                if problem.left_track and (self.learns_from_mistakes or self._on_line_seen):
                    self._left_track()
                return protocol.stop_command()
            orders = self.orders()
            assist = orders.assist
            if orders.stop:
                self.stop(orders.stop)
                return protocol.stop_command()
            # The cap is applied here, last, so no driving code can get around it.
            wanted = self.driver.throttle(now, orders)
            self.throttle = max(0, min(wanted, self.settings.throttle_cap))
            self.driver.sent(self.throttle, wanted, now)
            self.place = self.driver.place() if orders.place is None else orders.place
            self._on_line = orders.place is None
            if self._on_line or self.steer * self.place < 0:
                self._at_side = False
            if orders.strength is None:
                self.steer = limit_change(self.steer, round(self.place * self.driver.line_steer))
            else:
                # First slower, then to the side. But once it is there, it stays there: the measured
                # speed jumps around, and the steering must not do the same.
                if abs(self.steer) >= AT_SIDE * orders.strength and self.steer * self.place > 0:
                    self._at_side = True
                racer = self.driver.racer
                if racer and not self._at_side and racer.too_fast_for_the_side():
                    self.place = 0.0
                wanted_steer = round(self.place * orders.strength)
                # A higher value means weaker lane keeping. First steer less, then weaken it, or
                # the old steering would push the car off.
                if orders.assist > self._assist and abs(self.steer) > abs(wanted_steer):
                    assist = self._assist
                self.steer = limit_change(self.steer, wanted_steer, protocol.MAX_STEER)
            flags = protocol.TRACK_MODE | protocol.HEADLIGHTS
            if self.throttle == 0:
                flags |= protocol.BRAKE_LIGHT
            self._assist = assist
            return protocol.build_command(self.throttle, self.steer, assist, flags)
        except Exception as error:
            self.stop(f"error in the driver: {error!r}")
            return protocol.stop_command()

    def on_data(self, data: bytes) -> None:
        try:
            telemetry = protocol.parse_notification(data)
        except ValueError as error:
            self.event(str(error))  # the raw bytes are in the log file
            return
        now = self._clock()
        if self._telemetry is None or telemetry.tile != self._telemetry.tile:
            self.recent_tiles.append(describe_tile(telemetry.tile, self.tiles))
        self._telemetry = telemetry
        self._telemetry_time = now
        self._live.on_data(telemetry, now)
        if not self.driving:
            return
        try:
            self._watchdog.on_telemetry(telemetry.tile, now)
            # The car reaches the wanted speed almost at once, so the throttle can replace it.
            speed = self.throttle if telemetry.speed is None else telemetry.speed
            self.driver.on_speed(speed, now, telemetry.pieces)
            self.driver.on_tile(telemetry.tile, now)
            if telemetry.tile is not None:
                self._last_throttle = self.throttle
                self._on_line_seen = self._on_line
            if self.driver.finished:
                self.stop(self.driver.finished)
        except Exception as error:
            self.stop(f"error in the driver: {error!r}")

    def event(self, text: str) -> None:
        if self.events and self.events[-1] == text:
            return  # for example the same send error every 45 ms
        self.events.append(text)
        self._on_event(text)

    def snapshot(self) -> dict:
        """Everything the dashboard needs, ready for JSON."""
        telemetry, driver = self._telemetry, self.driver
        return {
            "driving": self.driving,
            "mode": driver.mode if driver and self.driving else None,
            "stop_reason": None if self.driving else self.stop_reason,
            "throttle": self.throttle,
            "throttle_cap": self.settings.throttle_cap,
            "battery_raw": telemetry.battery_raw if telemetry else None,
            "battery_percent": protocol.battery_percent(telemetry.battery_raw) if telemetry else None,
            "tile": describe_tile(telemetry.tile, self.tiles) if telemetry else None,
            "recent_tiles": list(self.recent_tiles),
            "lap_times": driver.lap_times if driver else [],
            "running_lap": driver.running_lap(self._clock()) if driver and self.driving else None,
            "hotlap": driver.hotlap.snapshot() if driver and driver.hotlap else None,
            "track": self._track(),
            "map": self._map(),
            "events": list(self.events),
        }

    def _map(self) -> dict | None:
        """The shape of the track, and where the car is on it. None: nothing is known yet."""
        track = self.driver.track if self.driver else None
        racer = self.driver.racer if self.driver else None
        # The saved track does not fit: show what is really there until it is learned.
        other = self.driving and racer and (racer.lost or len(racer.misread) >= MAX_ODD_TILES)
        if track and not other:
            place = (racer.index, racer.progress()) if self.driving and not racer.lost else None
            return self._learned_map(track, "learned", place)
        codes = self._live.pieces()
        if codes:
            sections = [(code, 1) for code in codes]
            return self._draw(sections, self._live.angles, "live", self._live.lap is not None, self._live.place())
        if self._last_track and not self.driver:
            return self._learned_map(self._last_track, "last", None)
        return None

    def _learned_map(self, track: TrackMap, kind: str, place: tuple[int, float] | None) -> dict:
        sections = [(section.tile, section.pieces) for section in track.sections]
        return self._draw(sections, track.angles | self._live.angles, kind, True, place)

    def _draw(self, sections, angles, kind: str, closed: bool, place: tuple[int, float] | None) -> dict:
        """sections: tile code and number of pieces."""
        turns = [piece_angle(tile, self.tiles, angles) for tile, _ in sections]
        shapes = [Shape(turn * n, PIECE_LENGTH * n) for turn, (_, n) in zip(turns, sections)]
        paths, gap = draw(shapes, closed)
        return {
            "kind": kind,
            "closed": closed,
            "gap": gap,  # cm between the ends, before they were pulled together
            "tiles": [tile for tile, _ in sections],
            "place": {"index": place[0], "progress": round(place[1], 3)} if place else None,
            "sections": [
                {"path": path, "pieces": n, "turn": turn, "start": tile == START_TILE}
                for path, turn, (tile, n) in zip(paths, turns, sections)
            ],
        }

    def _track(self) -> dict | None:
        driver = self.driver
        if not driver or not driver.track:
            return None
        racer = driver.racer
        plan = LinePlan(driver.track.sections, self.tiles, self.shown_line or self.line)
        if driver.hotlap:
            plan = driver.plan
        return {
            "best_lap": driver.track.best_lap,
            "best_laps": driver.track.best_laps(),
            "place": self.place,
            # Where the car is. Unknown while it is stopped or does not match the map.
            "index": racer.index if self.driving and not racer.lost else None,
            "progress": round(racer.progress(), 3),
            "sections": [
                {
                    "tile": describe_tile(section.tile, self.tiles),
                    "straight": is_straight(section.tile, self.tiles),
                    "turn": self.tiles[section.tile].turn if section.tile in self.tiles else 0,
                    "duration": section.duration,
                    "pieces": section.pieces,
                    "speed": section.speed,
                    "limit": section.limit,
                    # The planned place across the lane, from the start to the end of the section
                    "line": [round(plan.place(index, step / 20), 2) for step in range(21)],
                }
                for index, section in enumerate(driver.track.sections)
            ],
        }
