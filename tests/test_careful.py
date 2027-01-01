"""A car must not fly off right after the start, again and again."""

from dataclasses import replace

import pytest

from project_hybrid.optimiser import Optimiser
from project_hybrid.racer import WARM_UP_PACE, Racer
from project_hybrid.settings import Settings
from project_hybrid.simcar import REAL_TRACK, SimCar
from project_hybrid.tiles import load_tiles
from project_hybrid.trackmap import Lap, TrackMap, TrackStore
from tests.simulation import Simulation


@pytest.fixture
def track():
    lap = Lap((1, 2, 4, 2, 3), (1.0, 2.0, 1.0, 1.0, 1.0))
    track = TrackMap.from_laps(lap, lap, learn_throttle=20)
    for section in track.sections:
        section.speed = section.clean = 100
    return track


@pytest.fixture
def optimiser(track):
    return Optimiser(track, Settings(throttle_cap=127), load_tiles(), slowest=20)


def with_grip(speed):
    """Our real track, but this is the highest speed (m/s) in its curves."""
    return tuple(replace(piece, max_speed=speed) if piece.turn else piece for piece in REAL_TRACK)


def train(folder, car, grip, laps):
    """Put the car back until it manages so many laps. Returns how often it left the track."""
    sim = Simulation(folder, SimCar(track=with_grip(grip), top_speed=1.27), throttle_cap=127)
    sim.controller.store = TrackStore(folder, car, slowest=20)
    for exits in range(30):
        sim.car.put_back()
        sim.run(0.5)
        sim.controller.start()
        sim.run(400, lambda: not sim.controller.driving or len(sim.controller.driver.lap_times) >= laps)
        if sim.controller.driving:
            sim.controller.stop("stop button")
            return exits
    raise AssertionError("left the track again and again")


@pytest.mark.parametrize("grip", [0.5, 0.7])
def test_car_with_less_grip_can_use_the_map_of_a_fast_one(tmp_path, grip):
    """This took 17 and 8 tries when it started with nearly the same speeds."""
    train(tmp_path, "fast", grip=1.0, laps=40)
    assert train(tmp_path, "slow", grip=grip, laps=10) <= 5


def test_first_lap_after_a_start_is_gentle(track):
    racer = Racer(track, Settings(throttle_cap=127), 0.0, index=1, warm_up=True)
    paces = [racer.warm_up_pace]
    now = 0.0
    for tile in (4, 2, 3, 1, 2):
        now += 1
        racer.moved(racer.section.length, now)
        racer._distance = racer.section.length
        passed = racer.on_tile(tile, now)
        paces.append(racer.warm_up_pace)
        assert passed is None  # the learned speed was not tried
    assert paces[0] == pytest.approx(WARM_UP_PACE)
    assert paces == sorted(paces) and paces[-1] == 1
    racer.moved(1, now + 1)
    racer._distance = racer.section.length
    assert racer.on_tile(4, now + 1) == 1  # from now on it counts
    assert Racer(track, Settings(), 0.0).warm_up_pace == 1  # right after learning


def test_limit_comes_from_the_speed_that_was_really_driven(track, optimiser):
    optimiser.left_track(2, 0.5, pace=0.7)
    assert track.sections[2].too_fast == 70
    assert track.sections[2].limit < 70
    assert track.sections[1].speed == 100


def test_whole_track_gets_slower_after_flying_off_early_twice(track, optimiser):
    optimiser.left_track(2, 0.5, early=True)
    assert track.sections[4].speed == 100
    changes = optimiser.left_track(2, 0.5, early=True)
    assert "2 times in a row" in changes[-1]
    assert track.sections[4].speed == track.sections[1].speed == 80
    assert track.sections[4].limit is None  # it may get faster again


def test_near_the_limit_it_takes_three_times(track, optimiser):
    optimiser.left_track(2, 0.5)
    optimiser.left_track(4, 0.5)
    assert track.sections[1].speed == 100
    optimiser.left_track(2, 0.5)
    assert track.sections[1].speed == 80


def test_exits_are_saved_and_a_complete_lap_resets_them(tmp_path, track):
    track.exits = 2
    store = TrackStore(tmp_path, "car", slowest=20)
    store.save(track)
    assert store.last_used().exits == 2

    folder = tmp_path / "other"
    train(folder, "car", grip=0.7, laps=5)
    store = TrackStore(folder, "car", slowest=20)
    assert store.last_used().exits == 0


def test_braking_earlier_also_helps_for_a_small_difference_in_speed(track):
    """From 40 to 34, the braking distance itself is only about 2 units."""

    def slows_down_at(margin):
        for section in track.sections:
            section.speed, section.brake_margin = 40, margin
        track.sections[2].speed = 34
        racer = Racer(track, Settings(), 0.0, index=1)
        racer._speed = 40
        while racer._target_speed(1.0) >= 40:
            racer._distance += 0.1
        return racer._distance

    assert slows_down_at(1.0) - slows_down_at(1.4) > 2.5
