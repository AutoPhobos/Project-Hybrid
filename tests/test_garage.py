"""Several simulated cars on the same track, much faster than real time."""

import asyncio
import json
from dataclasses import replace

import pytest

from project_hybrid import garage as garage_module
from project_hybrid.connection import Car, CarNotFound
from project_hybrid.garage import Garage
from project_hybrid.protocol import SEND_INTERVAL_S
from project_hybrid.settings import Settings
from project_hybrid.simcar import DEMO_TRACK
from project_hybrid.tiles import load_tiles
from project_hybrid.traffic import Position, ceiling


class Race:
    """Runs the cars of a garage without connections or real time."""

    def __init__(self, folder, cars):
        self.now = 1000.0
        self.garage = Garage(Settings(), load_tiles(), folder)
        self.garage.use_simulation(True)
        self.sessions = [self.garage.sessions[car] for car in cars]
        for session in self.sessions:
            session.controller._clock = lambda: self.now
            car = session.sim_car
            share = car.start / car.track_length
            car.track, car.track_length = DEMO_TRACK, sum(piece.length for piece in DEMO_TRACK)
            car.start = share * car.track_length
            car.put_back()
        self.smallest_gap = float("inf")
        self.run(0.5)

    def start(self):
        for session in self.sessions:
            session.controller.training = self.garage.trainings["normal"]
            session.sim_car.put_back()
        self.run(0.5)
        for session in self.sessions:
            session.controller.start(alone=len(self.sessions) == 1)

    def run(self, seconds):
        end = self.now + seconds
        while self.now < end:
            for session in self.sessions:
                session.sim_car.receive(session.controller.next_command())
            self.now += SEND_INTERVAL_S
            for session in self.sessions:
                for data in session.sim_car.step(SEND_INTERVAL_S):
                    session.controller.on_data(data)
            if len(self.sessions) == 2:
                a, b = (session.sim_car for session in self.sessions)
                gap = (a.distance - b.distance) % a.track_length
                self.smallest_gap = min(self.smallest_gap, gap, a.track_length - gap)


def learned_by(folder, car):
    """One car learns the track alone, before the others come."""
    race = Race(folder, [car])
    race.start()
    race.run(50)
    assert race.sessions[0].controller.driver.mode == "racing"


def test_cars_keep_their_distance(tmp_path):
    learned_by(tmp_path, "sim1")
    race = Race(tmp_path, ["sim1", "sim3"])
    race.start()
    for _ in range(12):  # 10 minutes, with new starts whenever one leaves the track
        race.run(50)
        if not race.garage.driving:
            race.start()
    assert race.smallest_gap > 0.1  # m; a car is about 0.1 m long
    for session in race.sessions:
        laps = session.controller.driver.lap_times
        assert laps[-1] < 9  # held up at times, but still faster than learning (10 s)


def test_without_spacing_the_same_cars_would_collide(tmp_path, monkeypatch):
    """Makes sure the test above really tests something."""
    learned_by(tmp_path, "sim1")
    monkeypatch.setattr(garage_module.traffic, "ceiling", lambda *args: None)
    race = Race(tmp_path, ["sim1", "sim3"])
    race.start()
    for _ in range(12):
        race.run(50)
        if not race.garage.driving:
            race.start()
    assert race.smallest_gap < 0.1


def test_a_new_track_is_learned_by_one_car_alone(tmp_path):
    race = Race(tmp_path, ["sim1", "sim2"])
    with pytest.raises(RuntimeError, match="learn it alone"):
        race.start()
    assert race.sessions[0].sim_car.distance == 0


def test_cars_stop_on_an_unknown_track(tmp_path):
    learned_by(tmp_path, "sim1")
    race = Race(tmp_path, ["sim1", "sim2"])
    for session in race.sessions:
        car = session.sim_car
        car.track = (*car.track[:2], *car.track[3:5], car.track[1], *car.track[5:], car.track[4], car.track[1])
        car.track_length = sum(piece.length for piece in car.track)
    race.start()
    race.run(60)
    assert not race.garage.driving
    assert any("learn it alone" in session.controller.stop_reason for session in race.sessions)


def test_car_behind_stops_before_a_car_that_left_the_track(tmp_path):
    learned_by(tmp_path, "sim1")
    race = Race(tmp_path, ["sim1", "sim2"])
    race.start()
    race.run(8)
    behind, ahead = (session.sim_car for session in race.sessions)
    ahead.distance = behind.distance + 0.9
    ahead.off_track = True
    ahead.speed = 0
    place = ahead.distance
    race.run(3.5)
    assert not race.garage.driving
    assert behind.distance < place


def test_one_car_off_the_track_stops_all(tmp_path):
    learned_by(tmp_path, "sim1")
    race = Race(tmp_path, ["sim1", "sim2"])
    race.start()
    race.run(5)
    first, second = race.sessions
    first.sim_car.off_track = True
    race.run(3.5)
    assert not race.garage.driving
    assert "reads no track" in first.controller.stop_reason
    reason = second.controller.stop_reason
    assert reason.startswith("Car 1 left the track ") and reason.endswith(", so all cars stop")
    assert " at throttle " in reason


def test_stop_button_reason_is_the_same_for_all(tmp_path):
    learned_by(tmp_path, "sim1")
    race = Race(tmp_path, ["sim1", "sim2"])
    race.start()
    race.garage.stop("stop button")
    assert [session.controller.stop_reason for session in race.sessions] == ["stop button"] * 2


def test_second_car_starts_carefully_with_the_map_of_the_first(tmp_path):
    first = Race(tmp_path, ["sim1"])
    first.start()
    first.run(120)
    assert not first.garage.driving  # left the track at the hairpin
    track = first.sessions[0].controller.driver.track
    assert track.sections[4].limit is not None

    second = Race(tmp_path, ["sim2"])
    second.start()
    second.run(4)
    driver = second.sessions[0].controller.driver
    assert driver.mode == "racing"  # without learning laps
    for mine, other in zip(driver.track.sections, track.sections):
        assert mine.limit is None and mine.too_fast is None
        assert mine.speed == max(round(other.clean * 0.6), 20)


def test_tracks_from_before_several_cars_are_still_used(tmp_path):
    race = Race(tmp_path, ["sim1"])
    race.start()
    race.run(60)
    speeds = [section.speed for section in race.sessions[0].controller.driver.track.sections]
    race.garage.stop("stop button")
    folder = tmp_path / "tracks" / "simulated"
    for file in (folder / "sim1").glob("*.json"):
        file.rename(folder / file.name)

    again = Race(tmp_path, ["sim1"])
    again.start()
    again.run(4)
    assert [section.speed for section in again.sessions[0].controller.driver.track.sections] == speeds


# ---- Top throttle ----


def test_top_throttle_reaches_the_cars_and_is_remembered(tmp_path):
    garage = Garage(Settings(), load_tiles(), tmp_path)
    assert garage.snapshot()["throttle_cap"] == 40
    garage.use_simulation(True)
    garage.set_throttle_cap(127)
    garage.use_simulation(False)
    garage.use_simulation(True)
    controller = garage.sessions["sim1"].controller
    assert controller.settings.throttle_cap == 127
    assert Garage(Settings(), load_tiles(), tmp_path).settings.throttle_cap == 127


@pytest.mark.parametrize("value", [128, 29, 60.5, "60", None, True])
def test_impossible_top_throttle_is_ignored(tmp_path, value):
    garage = Garage(Settings(), load_tiles(), tmp_path)
    garage.set_throttle_cap(value)
    assert garage.settings.throttle_cap == 40
    (tmp_path / "dashboard.json").write_text(json.dumps({"throttle_cap": value}), encoding="utf-8")
    assert Garage(Settings(), load_tiles(), tmp_path).settings.throttle_cap == 40


def test_car_goes_faster_than_40_but_never_above_the_top_throttle(tmp_path):
    race = Race(tmp_path, ["sim1"])
    race.garage.set_throttle_cap(60)
    car = race.sessions[0].sim_car
    car.track = tuple(replace(piece, max_speed=9) for piece in car.track)  # no limit in the curves
    race.start()
    highest = 0
    for _ in range(3000):
        race.run(0.045)
        highest = max(highest, race.sessions[0].controller.throttle)
    assert highest == 60


def test_top_throttle_can_not_change_while_driving(tmp_path):
    race = Race(tmp_path, ["sim1"])
    race.start()
    race.garage.set_throttle_cap(127)
    assert race.garage.settings.throttle_cap == 40


# ---- Finding real cars ----


def found(monkeypatch, *names):
    async def find_cars():
        if not names:
            raise CarNotFound("No car found")
        return [Car(name.lower(), name, name) for name in names]

    monkeypatch.setattr(garage_module, "find_cars", find_cars)


def test_a_single_car_is_ticked_by_itself(tmp_path, monkeypatch):
    garage = Garage(Settings(), load_tiles(), tmp_path)
    found(monkeypatch, "A")
    asyncio.run(garage._find())
    assert garage.selected == {"a"}


def test_with_several_cars_the_user_chooses(tmp_path, monkeypatch):
    garage = Garage(Settings(), load_tiles(), tmp_path)
    found(monkeypatch, "A", "B")

    async def start():
        garage.begin_start()
        await garage._starting

    asyncio.run(start())
    assert "Tick the cars" in garage.message
    assert [session.number for session in garage.sessions.values()] == [1, 2]
    assert not garage.driving

    found(monkeypatch, "B", "C")  # A was switched off
    asyncio.run(garage._find())
    assert {s.car.name: s.number for s in garage.sessions.values()} == {"B": 2, "C": 1}


def test_nobody_drives_when_one_car_can_not_connect(tmp_path, monkeypatch):
    garage = Garage(Settings(stop_frames=1), load_tiles(), tmp_path)
    garage.use_simulation(True)
    garage.select("sim2", True)

    async def broken():
        raise CarNotFound("No car found")

    monkeypatch.setattr(garage.sessions["sim2"], "connect", broken)

    async def start():
        garage.begin_start()
        await garage._starting
        assert garage.message == "No car found"
        assert garage.sessions["sim1"].connection_state == "connected"
        assert not garage.driving
        await garage.disconnect("end")

    asyncio.run(start())


# ---- Spacing ----


def position(number, place, speed=30, tiles=(1, 2, 3), standing=False):
    return Position(number, tiles, place, lap=20, speed=speed, standing=standing)


# One piece is 36 long. At speed 30, the cars keep 15 + 1.5 * 30 = 60 apart.
@pytest.mark.parametrize(
    ("me", "others", "expected"),
    [
        (position(1, 5), [], None),
        (position(1, 5), [position(2, 5 + 60 / 36)], 30),  # exactly far enough: as fast as the other car
        (position(1, 5), [position(2, 6)], 30 * 36 / 60),  # closer: slower
        (position(1, 19.5), [position(2, 0.5)], 30 * 36 / 60),  # also across the line
        (position(1, 5), [position(2, 5.1)], 15),  # never below half ...
        (position(1, 5), [position(2, 5.1, speed=10)], 14),  # ... or too slow to move
        (position(1, 5), [position(2, 5)], None),  # side by side: car 1 goes first
        (position(2, 5), [position(1, 5)], 15),
        (position(1, 5), [position(2, 6, tiles=(1, 2))], None),  # on another track
        (position(1, 5), [position(2, 6, standing=True)], 0),
        (position(1, 5), [None], 20),  # somewhere, still looking for its place
        (None, [position(2, 5)], None),
    ],
)
def test_ceiling(me, others, expected):
    result = ceiling(me, others, min_gap=1.5, learn_throttle=20, braking=120)
    assert result == (None if expected is None else pytest.approx(expected))


def test_ceiling_never_jumps():
    """In the log of the first drive with two real cars, the throttle fell from 127 to 69 at once."""
    allowed = [
        ceiling(position(1, 0), [position(2, step / 100, speed=70)], 1.5, 20, 120) for step in range(1, 1900)
    ]
    assert allowed[-1] > 127  # far behind: full speed
    assert max(abs(b - a) for a, b in zip(allowed, allowed[1:])) < 0.5  # per 0.4 cm
