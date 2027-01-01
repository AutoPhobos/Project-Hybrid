"""All cars together. The dashboard talks only to this.

The ticked cars start together, and whatever stops one car stops all of them: a car
that stands or lies on the track is in the way of the others.
"""

import asyncio
import contextlib
import json
from dataclasses import replace
from pathlib import Path

from project_hybrid import traffic
from project_hybrid.connection import Car, find_cars
from project_hybrid.line import LINES, MAX_LINE_STEER, MIN_LINE_STEER, LineChoice
from project_hybrid.protocol import MAX_THROTTLE
from project_hybrid.session import Session
from project_hybrid.settings import DEFAULT_TRAINING, Settings, load_training
from project_hybrid.simcar import SimCar
from project_hybrid.tiles import TileType

# Simulated cars: top speed in m/s, and where on the track they start (share of the lap).
SIMULATED_CARS = ((1.27, 0.0), (1.17, 0.35), (1.37, 0.7))


class Garage:
    def __init__(self, settings: Settings, tiles: dict[int, TileType], data_folder: Path):
        self._choice_file = data_folder / "dashboard.json"
        self.settings = replace(settings, throttle_cap=self._saved_throttle_cap(settings))
        self.line = self._saved_line()
        self.trainings = load_training()
        self.training = DEFAULT_TRAINING
        self.simulated = False
        self.sessions: dict[str, Session] = {}  # by car id
        self.selected: set[str] = set()  # ids of the cars that should drive
        self.message: str | None = None  # about all cars, for example "No car found"
        self._tiles = tiles
        self._data_folder = data_folder
        self._starting: asyncio.Task | None = None  # finding, connecting or starting; stop cancels it
        self._closing: asyncio.Task | None = None  # disconnecting; nothing cancels it
        self._close_lock = asyncio.Lock()
        self._stopping_all = False

    # ---- What the dashboard can ask for ----

    def use_simulation(self, simulated: bool) -> None:
        if simulated == self.simulated:
            return
        if self.busy or self._connected():
            self.message = "Disconnect first to change between real and simulated cars"
            return
        self.simulated = simulated
        self.message = None
        self.sessions.clear()
        self.selected.clear()
        if simulated:
            for number, (top_speed, place) in enumerate(SIMULATED_CARS, start=1):
                sim_car = SimCar(top_speed=top_speed)
                sim_car.start = place * sim_car.track_length
                sim_car.put_back()
                self._add(Car(f"sim{number}", f"Simulated car {number}", None), sim_car)
            self.selected.add("sim1")

    def select(self, car_id: str, selected: bool) -> None:
        """Choose whether a car takes part in the next start."""
        if car_id not in self.sessions or self.driving or self.busy:
            return
        if selected:
            self.selected.add(car_id)
        else:
            self.selected.discard(car_id)

    def set_training(self, name: str) -> None:
        """Takes effect at the next start."""
        if name in self.trainings:
            self.training = name

    def set_throttle_cap(self, value) -> None:
        """The most throttle any car ever gets. Remembered for the next time."""
        if self.driving or self.busy or not self._valid_cap(value, self.settings):
            return
        self.settings = replace(self.settings, throttle_cap=value)
        for session in self.sessions.values():
            session.controller.settings = self.settings
        self._save_choices()

    def set_line(self, name, steer) -> None:
        """The racing line of all cars. Takes effect at the next start, and is remembered."""
        if self.driving or self.busy:
            return
        with contextlib.suppress(ValueError, TypeError):
            self.line = LineChoice(name, steer)
            for session in self.sessions.values():
                session.controller.line = self.line
            self._save_choices()

    def track_changed(self) -> None:
        for session in self.sessions.values():
            session.controller.track_changed()

    def reset_speeds(self, car_id: str) -> None:
        if car_id in self.sessions:
            self.sessions[car_id].controller.reset_speeds()

    def begin_find(self) -> None:
        if not self.simulated and not self.driving:
            self._begin(self._find())

    def begin_connect(self) -> None:
        if not self.driving:
            self._begin(self._connect())

    def begin_start(self) -> None:
        """The one button: find and connect the cars if needed, then drive."""
        if not self.driving:
            self._begin(self._start())

    def begin_disconnect(self) -> None:
        if self._closing is None or self._closing.done():
            self._closing = asyncio.create_task(self.disconnect("disconnect button"))

    def stop(self, reason: str) -> None:
        """Stop all cars now. Never waits, so nothing can delay it."""
        if self._starting:
            self._starting.cancel()
        self._stop_cars(list(self.sessions.values()), reason)

    async def disconnect(self, reason: str) -> None:
        """Stop all cars, then close all connections."""
        self.stop(reason)
        if self._starting:
            await asyncio.gather(self._starting, return_exceptions=True)
        async with self._close_lock:  # the button and Ctrl+C can come at the same time
            closing = [session.disconnect() for session in self.sessions.values()]
            await asyncio.gather(*closing, return_exceptions=True)

    # ---- What the dashboard shows ----

    @property
    def driving(self) -> bool:
        return any(session.controller.driving for session in self.sessions.values())

    @property
    def busy(self) -> bool:
        return any(task is not None and not task.done() for task in (self._starting, self._closing))

    def snapshot(self) -> dict:
        return {
            "simulated": self.simulated,
            "driving": self.driving,
            "busy": self.busy,
            "message": self.message,
            "throttle_cap": self.settings.throttle_cap,
            "throttle_cap_range": [self.settings.learn_throttle_max, MAX_THROTTLE],
            "line": self.line.name,
            "lines": list(LINES),
            "line_steer": self.line.steer,
            "line_steer_range": [MIN_LINE_STEER, MAX_LINE_STEER],
            "training": self.training,
            "trainings": list(self.trainings),
            "cars": [
                session.snapshot() | {"selected": car_id in self.selected}
                for car_id, session in self.sessions.items()
            ],
        }

    # ---- Inside ----

    @staticmethod
    def _valid_cap(value, settings: Settings) -> bool:
        return type(value) is int and settings.learn_throttle_max <= value <= MAX_THROTTLE

    def _saved_throttle_cap(self, settings: Settings) -> int:
        """The choice from the last time, or the one from settings.toml."""
        value = self._saved_choices().get("throttle_cap")
        return value if self._valid_cap(value, settings) else settings.throttle_cap

    def _saved_line(self) -> LineChoice:
        choices = self._saved_choices()
        try:
            return LineChoice(choices["line"], choices["line_steer"])
        except (KeyError, ValueError, TypeError):
            return LineChoice()

    def _saved_choices(self) -> dict:
        try:
            choices = json.loads(self._choice_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return choices if isinstance(choices, dict) else {}

    def _save_choices(self) -> None:
        self._data_folder.mkdir(parents=True, exist_ok=True)
        choices = {
            "throttle_cap": self.settings.throttle_cap,
            "line": self.line.name,
            "line_steer": self.line.steer,
        }
        self._choice_file.write_text(json.dumps(choices), encoding="utf-8")

    def _begin(self, work) -> None:
        """Run work in the background, unless something else is still running."""
        if self.busy:
            work.close()
            return
        self.message = None
        self._starting = asyncio.create_task(self._run(work))

    async def _run(self, work):
        try:
            await work
        except asyncio.CancelledError:
            self.message = "Cancelled"
        except Exception as error:
            self.message = str(error) or repr(error)

    async def _find(self) -> None:
        self.message = "Looking for cars"
        cars = await find_cars()
        # A connected car is not visible to the search, so keep it.
        found = {car.id for car in cars} | {session.car.id for session in self._connected()}
        self.sessions = {car_id: s for car_id, s in self.sessions.items() if car_id in found}
        self.selected &= found
        for car in cars:
            if car.id not in self.sessions:
                self._add(car)
        if len(self.sessions) == 1:
            self.selected = set(self.sessions)
        self.message = None

    async def _connect(self) -> list[Session]:
        if not self.selected and not self.simulated:
            await self._find()
        if not self.selected:
            raise RuntimeError("Tick the cars that should drive, then press Start")
        sessions = [session for car_id, session in self.sessions.items() if car_id in self.selected]
        for session in sessions:  # one after the other, Bluetooth does not like it all at once
            self.message = f"Connecting to {session.car.name}"
            await session.connect()
        self.message = None
        return sessions

    async def _start(self) -> None:
        # All or none: a car that can't start may stand in the way of the others.
        sessions = await self._connect()
        if any(session.sim_car and session.sim_car.off_track for session in sessions):
            for session in sessions:
                session.sim_car.put_back()
        await asyncio.gather(*(session.get_ready() for session in sessions))
        try:
            for session in sessions:
                session.controller.training = self.trainings[self.training]
                session.controller.start(alone=len(sessions) == 1)
        except Exception as error:
            self._stop_cars(sessions, str(error))
            raise

    def _add(self, car: Car, sim_car: SimCar | None = None) -> None:
        taken = {session.number for session in self.sessions.values()}
        number = next(n for n in range(1, len(taken) + 2) if n not in taken)
        session = Session(self.settings, self._tiles, self._data_folder, car, number, sim_car)
        session.controller.line = self.line
        session.controller.traffic_ceiling = lambda: self._ceiling(session)
        session.controller.on_stop = lambda: self._car_stopped(session)
        self.sessions[car.id] = session

    def _connected(self) -> list[Session]:
        return [s for s in self.sessions.values() if s.connection_state != "disconnected"]

    def _ceiling(self, session: Session) -> int | None:
        others = [s for s in self.sessions.values() if s is not session and s.controller.driving]
        return traffic.ceiling(
            session.controller.position(session.number),
            [other.controller.position(other.number) for other in others],
            self.settings.min_gap_seconds,
            session.controller.driver.settings.learn_throttle,
        )

    def _car_stopped(self, stopped: Session) -> None:
        if not self._stopping_all:
            others = [session for session in self.sessions.values() if session.controller.driving]
            self._stop_cars(others, f"{stopped.car.name} stopped, so all cars stop")

    def _stop_cars(self, sessions: list[Session], reason: str) -> None:
        self._stopping_all = True
        try:
            for session in sessions:
                session.controller.stop(reason)
        finally:
            self._stopping_all = False
