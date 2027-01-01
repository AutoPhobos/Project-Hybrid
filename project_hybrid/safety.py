"""The watchdog: notices when the car must stop because something is wrong."""

from project_hybrid.settings import Settings


class Watchdog:
    """Create one at every start. Feed it every notification, and ask problem() before every command."""

    def __init__(self, settings: Settings, now: float):
        self._settings = settings
        self._last_telemetry = now
        self._last_tile_time = now
        self._tile: int | None = None
        self._tile_since = now

    def on_telemetry(self, tile: int | None, now: float) -> None:
        self._last_telemetry = now
        if tile is None:
            return
        self._last_tile_time = now
        if tile != self._tile:
            self._tile = tile
            self._tile_since = now

    def problem(self, now: float) -> str | None:
        """Why the car must stop, or None if all is well."""
        settings = self._settings
        if now - self._last_telemetry > settings.no_telemetry_seconds:
            return f"no data from the car for {settings.no_telemetry_seconds:g} s"
        if now - self._last_tile_time > settings.no_tile_seconds:
            return f"no track tile for {settings.no_tile_seconds:g} s, is the car off the track?"
        if now - self._tile_since > settings.stuck_seconds:
            return f"the same tile for {settings.stuck_seconds:g} s, is the car stuck?"
        return None
