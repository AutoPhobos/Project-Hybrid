"""Decides what the car gets, and keeps the state the dashboard shows.

No Bluetooth, no asyncio and no real clock in here: the caller passes the
notifications in and asks for the next command. So tests can run it at full speed.
"""

import time
from collections import deque
from collections.abc import Callable

from project_hybrid import protocol
from project_hybrid.driver import Driver
from project_hybrid.safety import Watchdog
from project_hybrid.settings import Settings
from project_hybrid.tiles import TileType, describe_tile
from project_hybrid.trackmap import TrackStore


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
        self.driving = False
        self.driver: Driver | None = None  # stays after a stop, so the dashboard can show the result
        self.throttle = 0  # what the last command contained
        self.events = deque(maxlen=50)  # newest last
        self._clock = clock
        self._on_event = on_event
        self._watchdog: Watchdog | None = None
        self._telemetry: protocol.Telemetry | None = None
        self._telemetry_time = float("-inf")

    @property
    def has_telemetry(self) -> bool:
        return self._clock() - self._telemetry_time <= self.settings.no_telemetry_seconds

    def start(self) -> None:
        if self.driving:
            return
        if not self.has_telemetry:
            raise RuntimeError("the car is connected but sends no data")
        now = self._clock()
        self.driver = Driver(self.settings, self.tiles, self.store, now, self.event)
        self._watchdog = Watchdog(self.settings, now)
        self.driving = True
        self.event("Started")

    def stop(self, reason: str) -> None:
        self.driving = False
        self.throttle = 0
        self.event(f"Stopped: {reason}")

    def next_command(self) -> bytes:
        """The frame to send now. Never raises: on any error the car stops."""
        if not self.driving:
            return protocol.stop_command()
        try:
            now = self._clock()
            problem = self._watchdog.problem(now) or self.driver.problem(now)
            if problem:
                self.stop(problem.text)
                if problem.left_track:
                    self.driver.left_track()
                return protocol.stop_command()
            # The cap is applied here, last, so no driving code can get around it.
            self.throttle = max(0, min(self.driver.throttle(now), self.settings.throttle_cap))
            return protocol.build_command(throttle=self.throttle)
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
            self.event(f"Tile: {describe_tile(telemetry.tile, self.tiles)}")
        self._telemetry = telemetry
        self._telemetry_time = now
        if not self.driving:
            return
        try:
            self._watchdog.on_telemetry(telemetry.tile, now)
            self.driver.on_tile(telemetry.tile, now)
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
            "throttle": self.throttle,
            "battery_raw": telemetry.battery_raw if telemetry else None,
            "tile": describe_tile(telemetry.tile, self.tiles) if telemetry else None,
            "raw": telemetry.raw.hex(" ") if telemetry else None,
            "lap_times": driver.lap_times if driver else [],
            "track": self._track(),
            "events": list(self.events),
        }

    def _track(self) -> list[dict] | None:
        if not self.driver or not self.driver.track:
            return None
        return [
            {"tile": describe_tile(s.tile, self.tiles), "duration": s.duration, "pieces": s.pieces, "speed": s.speed, "limit": s.limit}
            for s in self.driver.track.sections
        ]
