"""One car: its connection, controller and log file."""

import asyncio
from pathlib import Path

from project_hybrid.connection import BleLink, Car, CarConnection, SimLink
from project_hybrid.controller import Controller
from project_hybrid.recorder import Recorder
from project_hybrid.settings import Settings
from project_hybrid.simcar import SimCar
from project_hybrid.tiles import TileType
from project_hybrid.trackmap import TrackStore

TELEMETRY_WAIT = 3.0  # s; how long the car may take to send its first data after connecting


class Session:
    def __init__(
        self,
        settings: Settings,
        tiles: dict[int, TileType],
        data_folder: Path,
        car: Car,
        number: int,
        sim_car: SimCar | None = None,
    ):
        """number: shown in the dashboard. sim_car: drive this one instead of a real car."""
        self.settings = settings
        self.car = car
        self.number = number
        self.sim_car = sim_car
        self._data_folder = data_folder
        # Separate folders: the real car must never get speeds learned in the simulation.
        tracks = data_folder / "tracks" / ("simulated" if sim_car else "real")
        self.store = store = TrackStore(tracks, car.id, settings.learn_throttle)
        self.controller = Controller(settings, tiles, store, on_event=self._log_event)
        self._connection: CarConnection | None = None
        self._recorder: Recorder | None = None

    @property
    def connection_state(self) -> str:
        return self._connection.state if self._connection else "disconnected"

    async def connect(self) -> None:
        if self.connection_state == "connected":
            return
        if self.connection_state != "disconnected":
            raise RuntimeError(f"{self.car.name} is not connected yet, please wait and try again")
        if not self._recorder:
            self._recorder = Recorder(self._data_folder / "logs", f"car{self.number}")
        self.controller.event("Connecting")
        self._connection = CarConnection(
            SimLink(self.sim_car) if self.sim_car else BleLink(self.car.address),
            next_command=self.controller.next_command,
            on_data=self._on_data,
            on_lost=lambda: self.controller.stop("the connection to the car dropped, reconnecting"),
            on_write_error=lambda error: self.controller.stop(f"could not send to the car: {error!r}"),
            stop_frames=self.settings.stop_frames,
        )
        await self._connection.connect()
        self.controller.event("Connected")

    async def get_ready(self) -> None:
        """Wait until the car can start. Raises if it can't."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + TELEMETRY_WAIT
        while not self.controller.has_telemetry:
            if loop.time() > deadline:
                raise RuntimeError(f"{self.car.name} is connected but sends no data")
            await asyncio.sleep(0.05)

    async def disconnect(self) -> None:
        """Stop the car, then close the connection and the log file."""
        if self._connection:
            await self._connection.disconnect()
            self._connection = None
            self.controller.event("Disconnected")
        if self._recorder:
            self._recorder.close()
            self._recorder = None

    def snapshot(self) -> dict:
        return self.controller.snapshot() | {
            "id": self.car.id,
            "name": self.car.name,
            "number": self.number,
            "connection": self.connection_state,
            "log_file": self._recorder.path.name if self._recorder else None,
        }

    def _on_data(self, data: bytes) -> None:
        if self._recorder:
            self._recorder.packet(data, self.controller.throttle, self.controller.steer)
        self.controller.on_data(data)

    def _log_event(self, text: str) -> None:
        if self._recorder:
            self._recorder.event(text)
