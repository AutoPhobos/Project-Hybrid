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
from project_hybrid.battle import Battle
from project_hybrid.connection import Car, find_cars
from project_hybrid.line import DEFAULT_LINE, LINES, MAX_LINE_STEER, MIN_LINE_STEER, LineChoice
from project_hybrid.protocol import MAX_THROTTLE
from project_hybrid.session import Session
from project_hybrid.settings import DEFAULT_TRAINING, Settings, load_training
from project_hybrid.simcar import REAL_TRACK, SimCar
from project_hybrid.steering_test import SteeringTest, load_steering, save_steering
from project_hybrid.tiles import TileType
from project_hybrid.trackmap import TrackMap

# Simulated cars: top speed in m/s, and where on the track they start (share of the lap).
SIMULATED_CARS = ((1.27, 0.0), (1.17, 0.35), (1.37, 0.7))

MAX_BATTLE_LAPS = 50
COUNTDOWN = 3  # seconds
BATTLE_PACE = 0.95  # share of the learned speeds
MORE_CAREFUL = 0.05  # so much less after every battle in which a car left the track ...
LOWEST_PACE = 0.7  # ... but never less than this

MODES = ("training", "hotlap", "battle")  # what Start begins


class Garage:
    def __init__(self, settings: Settings, tiles: dict[int, TileType], data_folder: Path):
        self._choice_file = data_folder / "dashboard.json"
        self.settings = replace(settings, throttle_cap=self._saved_throttle_cap(settings))
        self.line = self._saved_line()
        self.battle_laps = self._saved_battle_laps(settings)
        self.mode = "training"
        self.battle: Battle | None = None  # stays after the end, so the dashboard can show the result
        self._countdown = 0
        self._battle_pace = BATTLE_PACE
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
                sim_car = SimCar(REAL_TRACK, top_speed=top_speed)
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

    def set_mode(self, mode, battle_laps) -> None:
        if self.driving or self.busy or mode not in MODES or not self._valid_laps(battle_laps):
            return
        self.mode, self.battle_laps = mode, battle_laps
        if mode != "battle":
            self.battle = None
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
            starts = {"training": self._start, "hotlap": self._start_hotlap, "battle": self._start_battle}
            self._begin(starts[self.mode]())

    def begin_steering_test(self, car_id: str) -> None:
        """This car alone drives some slow laps, to find out how it gets to the side."""
        if not self.driving and car_id in self.sessions:
            self._begin(self._start_steering_test(self.sessions[car_id]))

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
            "mode": self.mode,
            "battle": self._battle_snapshot(),
            "training": self.training,
            "trainings": list(self.trainings),
            "cars": [
                session.snapshot() | {"selected": car_id in self.selected, "side": self._side(session)}
                for car_id, session in self.sessions.items()
            ],
        }

    def _battle_snapshot(self) -> dict:
        battle = self.battle
        return {
            "laps": self.battle_laps,
            "max_laps": MAX_BATTLE_LAPS,
            "countdown": self._countdown,
            "phase": battle.phase if battle else None,
            "attack": battle.attack() if battle else None,
            "result": battle.result if battle else None,
            "winner": battle.winner if battle else None,
            "overtakes": battle.overtakes if battle else 0,
            "standings": battle.standings() if battle else [],
        }

    @staticmethod
    def _side(session: Session) -> float | None:
        """How many cm this car can drive at the side, or None if it has not been tested."""
        steering = load_steering(session.store.folder)
        return steering.offset if steering else None

    # ---- Inside ----

    @staticmethod
    def _valid_laps(value) -> bool:
        return type(value) is int and 1 <= value <= MAX_BATTLE_LAPS

    def _saved_battle_laps(self, settings: Settings) -> int:
        value = self._saved_choices().get("battle_laps")
        return value if self._valid_laps(value) else min(settings.battle_laps, MAX_BATTLE_LAPS)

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
            "battle_laps": self.battle_laps,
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

    async def _start_battle(self) -> None:
        if len(self.selected) != 2:
            raise RuntimeError("A battle needs exactly two cars. Tick both and press Start")
        sessions = await self._connect()
        steering = {session.car.id: load_steering(session.store.folder) for session in sessions}
        for session in sessions:
            if not steering[session.car.id]:
                raise RuntimeError(
                    f"{self._name(session)} needs its steering test first, or the cars would touch. "
                    "Put it alone on the track and press Steering test"
                )
        tracks = [session.store.last_used() for session in sessions]
        if None in tracks or len({tuple(s.tile for s in track.sections) for track in tracks}) != 1:
            raise RuntimeError("Let each car drive some laps alone on this track before the battle")
        sections = tracks[0].sections
        battle = Battle(
            (sessions[0].number, sessions[1].number),
            [turn for s, turn in zip(sections, self._turns(sections)) for _ in range(s.pieces)],
            self.battle_laps,
            self.settings.battle_ease / 100,
            self.settings.braking,
            self.settings.learn_throttle,
            self._battle_pace,
            self.settings.battle_rest,
            self.settings.battle_gap,
            event=lambda text: [session.controller.event(text) for session in sessions],
        )
        for session, place in zip(sessions, (-1, 1)):
            if session.sim_car:
                session.sim_car.put_beside(place * 0.6)
        await asyncio.gather(*(session.get_ready() for session in sessions))
        try:
            for self._countdown in range(COUNTDOWN, 0, -1):
                self.message = f"Battle starts in {self._countdown}"
                await asyncio.sleep(1)
        finally:  # also if Stop cancels it
            self._countdown = 0
        self.message = None
        self.battle = battle
        self._go(
            sessions,
            lambda session: self._battle_orders(battle, steering, sessions, session),
            lines={session: self._trained_line(session, track) for session, track in zip(sessions, tracks)},
            on_grid=True,
            first_steer=lambda session: steering[session.car.id].steer * (-1 if session is sessions[0] else 1),
        )

    async def _start_steering_test(self, session: Session) -> None:
        self.message = f"Connecting to {session.car.name}"
        await session.connect()
        track = session.store.last_used()
        if not track:
            raise RuntimeError("Let this car learn the track first, then run the steering test")
        if session.sim_car and session.sim_car.off_track:
            session.sim_car.put_back()
        await session.get_ready()
        self.message = None
        test = SteeringTest(self._turns(track.sections), session.controller.event)
        self._go([session], lambda session: test.orders(session.controller.driver.racer), {session: self.line})

        def stopped():
            if test.result:
                save_steering(session.store.folder, test.result)
            elif session.controller.stopped_off_track:
                self.message = test.left_track()
                if test.result:
                    save_steering(session.store.folder, test.result)

        session.controller.on_stop = stopped

    def _trained_line(self, session: Session, track: TrackMap) -> LineChoice:
        """The line of the dashboard, or the fastest one that this car has really driven.

        The speeds of a line that was never tried are only a guess, and a battle is no place for that.
        """
        laps = track.best_laps()
        if not laps or self.line.key in laps:
            return self.line
        for key in sorted(laps, key=laps.get):
            try:
                line = LineChoice.from_key(key)
            except ValueError:
                continue
            session.controller.event(
                f"{self._name(session)} has no complete lap with {self.line.key} yet, so it drives {key}"
            )
            return line
        return self.line

    def _go(
        self,
        sessions: list[Session],
        orders,
        lines: dict[Session, LineChoice],
        first_steer=lambda session: 0,
        on_grid: bool = False,
    ) -> None:
        """Start cars that follow orders instead of practising."""
        try:
            for session in sessions:
                controller = session.controller
                controller.training = self.trainings[self.training]
                controller.orders = lambda session=session: orders(session)
                controller.on_stop = lambda session=session: self._car_stopped(session)
                controller.line = line = lines[session]
                # Cars that always stay in the middle would look like trains, so they drive a line anyway.
                controller.shown_line = LineChoice("racing line") if line.name == DEFAULT_LINE else line
                controller.learns_from_mistakes = False
                controller.hotlap = False
                controller.start(alone=False, steer=first_steer(session), on_grid=on_grid)
        except Exception as error:
            self._stop_cars(sessions, str(error))
            raise

    @staticmethod
    def _battle_orders(battle: Battle, steering: dict, sessions: list[Session], session: Session):
        positions = {s.number: s.controller.position(s.number) for s in sessions}
        orders = battle.orders(session.number, positions, session.controller.now())
        mine = steering[session.car.id]
        if orders.place is None:
            return orders  # the same steering as in the training, because the speeds belong to it
        return replace(orders, strength=mine.steer, assist=mine.assist)

    def _turns(self, sections) -> list[int]:
        return [self._tiles[s.tile].turn if s.tile in self._tiles else 0 for s in sections]

    async def _start_hotlap(self) -> None:
        """One car alone tries to get faster every lap, with a different line in every curve."""
        if len(self.selected) > 1:
            raise RuntimeError("Hotlap is for one car. Tick only that one, and take the others off the track")
        session = (await self._connect())[0]
        track = session.store.last_used()
        if not track or not track.best_laps():
            raise RuntimeError("Choose Training first and let this car drive some laps on this track")
        await self._start(hotlap=True)

    async def _start(self, hotlap: bool = False) -> None:
        # All or none: a car that can't start may stand in the way of the others.
        sessions = await self._connect()
        if any(session.sim_car and session.sim_car.off_track for session in sessions):
            for session in sessions:
                session.sim_car.put_back()
        await asyncio.gather(*(session.get_ready() for session in sessions))
        self.battle = None
        try:
            for session in sessions:
                self._drive_normally(session)
                session.controller.training = self.trainings[self.training]
                session.controller.hotlap = hotlap
                session.controller.start(alone=len(sessions) == 1)
        except Exception as error:
            self._stop_cars(sessions, str(error))
            raise

    def _add(self, car: Car, sim_car: SimCar | None = None) -> None:
        taken = {session.number for session in self.sessions.values()}
        number = next(n for n in range(1, len(taken) + 2) if n not in taken)
        session = Session(self.settings, self._tiles, self._data_folder, car, number, sim_car)
        session.controller.line = self.line
        self._drive_normally(session)
        self.sessions[car.id] = session

    def _drive_normally(self, session: Session) -> None:
        session.controller.orders = lambda: traffic.Orders(ceiling=self._ceiling(session))
        session.controller.on_stop = lambda: self._car_stopped(session)
        session.controller.line = self.line
        session.controller.shown_line = None
        session.controller.learns_from_mistakes = True
        session.controller.hotlap = False

    def _connected(self) -> list[Session]:
        return [s for s in self.sessions.values() if s.connection_state != "disconnected"]

    def _ceiling(self, session: Session) -> float | None:
        others = [s for s in self.sessions.values() if s is not session and s.controller.driving]
        return traffic.ceiling(
            session.controller.position(session.number),
            [other.controller.position(other.number) for other in others],
            self.settings.min_gap_seconds,
            session.controller.driver.settings.learn_throttle,
            self.settings.braking,
        )

    def _car_stopped(self, stopped: Session) -> None:
        if stopped.controller.stopped_off_track and not stopped.controller.learns_from_mistakes:
            self._battle_pace = max(LOWEST_PACE, self._battle_pace - MORE_CAREFUL)
        if self._stopping_all:
            return
        # Every car has its own log, so this helps if there is only the log of another one.
        what = "stopped"
        if stopped.controller.stopped_off_track and stopped.controller.left_at:
            what = f"left the track {stopped.controller.left_at}"
        reason = f"{self._name(stopped)} {what}, so all cars stop"
        if self.battle:
            if stopped.controller.stopped_off_track:
                self.battle.left_track(stopped.number)
            if self.battle.winner is not None:
                reason = self.battle.result
        others = [session for session in self.sessions.values() if session.controller.driving]
        self._stop_cars(others, reason)

    @staticmethod
    def _name(session: Session) -> str:
        # Not the name of the real car, because it contains the Bluetooth address, and this is logged.
        return f"Car {session.number}"

    def _stop_cars(self, sessions: list[Session], reason: str) -> None:
        self._stopping_all = True
        try:
            for session in sessions:
                session.controller.stop(reason)
        finally:
            self._stopping_all = False
