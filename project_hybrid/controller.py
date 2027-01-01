"""Decides what the car gets, and keeps the state the dashboard shows.

No Bluetooth, no asyncio and no real clock in here: the caller passes the
notifications in and asks for the next command. So tests can run it at full speed.
"""

import time
from collections import deque
from collections.abc import Callable

from project_hybrid import protocol
from project_hybrid.settings import Settings
from project_hybrid.tiles import TileType, describe_tile


class Controller:
    """Phase 2: listens only. Every command is a stop command."""

    def __init__(
        self,
        settings: Settings,
        tiles: dict[int, TileType],
        clock: Callable[[], float] = time.monotonic,
        on_event: Callable[[str], None] = lambda text: None,
    ):
        self.settings = settings
        self.tiles = tiles
        self.throttle = 0  # what the last command contained
        self.events = deque(maxlen=50)  # newest last
        self._clock = clock
        self._on_event = on_event
        self._telemetry: protocol.Telemetry | None = None

    def next_command(self) -> bytes:
        return protocol.stop_command()

    def on_data(self, data: bytes) -> None:
        try:
            telemetry = protocol.parse_notification(data)
        except ValueError as error:
            self.event(str(error))  # the raw bytes are in the log file
            return
        if self._telemetry is None or telemetry.tile != self._telemetry.tile:
            self.event(f"Tile: {describe_tile(telemetry.tile, self.tiles)}")
        self._telemetry = telemetry

    def stop(self, reason: str) -> None:
        self.event(f"Stopped: {reason}")

    def event(self, text: str) -> None:
        if self.events and self.events[-1] == text:
            return  # for example the same send error every 45 ms
        self.events.append(text)
        self._on_event(text)

    def snapshot(self) -> dict:
        """Everything the dashboard needs, ready for JSON."""
        telemetry = self._telemetry
        return {
            "throttle": self.throttle,
            "battery_raw": telemetry.battery_raw if telemetry else None,
            "tile": describe_tile(telemetry.tile, self.tiles) if telemetry else None,
            "raw": telemetry.raw.hex(" ") if telemetry else None,
            "events": list(self.events),
        }
