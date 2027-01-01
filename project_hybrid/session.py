"""Ties connection, controller and log file together. The dashboard talks only to this."""

import asyncio
from pathlib import Path

from project_hybrid.connection import BleLink, CarConnection, SimLink
from project_hybrid.controller import Controller
from project_hybrid.recorder import Recorder
from project_hybrid.settings import Settings
from project_hybrid.tiles import TileType


class Session:
    def __init__(self, settings: Settings, tiles: dict[int, TileType], data_folder: Path):
        self.settings = settings
        self.data_folder = data_folder
        self.controller = Controller(settings, tiles, on_event=self._log_event)
        self.simulated = False
        self._connection: CarConnection | None = None
        self._recorder: Recorder | None = None
        self._starting: asyncio.Task | None = None  # connecting; stop cancels it
        self._closing: asyncio.Task | None = None  # disconnecting; nothing cancels it
        self._close_lock = asyncio.Lock()

    def begin_connect(self, simulated: bool) -> None:
        self._begin(self._connect(simulated))

    def begin_disconnect(self) -> None:
        if self._closing is None or self._closing.done():
            self._closing = asyncio.create_task(self.disconnect("disconnect button"))

    def stop(self, reason: str) -> None:
        """Stop the car now. Never waits, so nothing can delay it."""
        if self._starting:
            self._starting.cancel()
        self.controller.stop(reason)

    async def disconnect(self, reason: str) -> None:
        """Stop the car, then close the connection and the log file."""
        self.stop(reason)
        if self._starting:
            await asyncio.gather(self._starting, return_exceptions=True)
        async with self._close_lock:  # the button and Ctrl+C can come at the same time
            if self._connection:
                await self._connection.disconnect()
                self._connection = None
                self.controller.event("Disconnected")
            if self._recorder:
                self._recorder.close()
                self._recorder = None

    @property
    def busy(self) -> bool:
        return any(task is not None and not task.done() for task in (self._starting, self._closing))

    def snapshot(self) -> dict:
        connection = self._connection
        return self.controller.snapshot() | {
            "connection": connection.state if connection else "disconnected",
            "car": connection.link.name if connection else None,
            "simulated": self.simulated,
            "busy": self.busy,
            "log_file": self._recorder.path.name if self._recorder else None,
        }

    def _begin(self, work) -> None:
        """Run work in the background, unless something else is still running."""
        if self.busy:
            work.close()
            return
        self._starting = asyncio.create_task(self._run(work))

    async def _run(self, work):
        try:
            await work
        except Exception as error:
            self.controller.stop(str(error) or repr(error))

    async def _connect(self, simulated: bool) -> None:
        if self._connection:
            if self._connection.state != "disconnected":
                return
            self._connection = None
        self.simulated = simulated
        if not self._recorder:
            self._recorder = Recorder(self.data_folder / "logs")
        self.controller.event("Connecting to the simulated car" if simulated else "Searching for the car")
        connection = CarConnection(
            SimLink() if simulated else BleLink(),
            next_command=self.controller.next_command,
            on_data=self._on_data,
            on_lost=lambda: self.controller.stop("the connection to the car dropped, reconnecting"),
            on_write_error=lambda error: self.controller.stop(f"could not send to the car: {error!r}"),
            stop_frames=self.settings.stop_frames,
        )
        self._connection = connection
        await connection.connect()
        self.controller.event("Connected")

    def _on_data(self, data: bytes) -> None:
        if self._recorder:
            self._recorder.packet(data, self.controller.throttle)
        self.controller.on_data(data)

    def _log_event(self, text: str) -> None:
        if self._recorder:
            self._recorder.event(text)
