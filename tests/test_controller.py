import json

import pytest

from project_hybrid.protocol import THROTTLE_NEUTRAL, stop_command
from project_hybrid.simcar import START, STRAIGHT, SimCar
from tests.simulation import Simulation


def test_never_moves_before_start(tmp_path):
    sim = Simulation(tmp_path)
    sim.run(5)
    assert sim.car.distance == 0


def test_start_needs_telemetry(tmp_path):
    sim = Simulation(tmp_path)
    sim.now += 2  # silence
    with pytest.raises(RuntimeError, match="sends no data"):
        sim.controller.start()
    assert not sim.controller.driving


def test_stop_ends_driving_at_once(tmp_path):
    sim = Simulation(tmp_path)
    sim.controller.start()
    sim.run(3)
    assert sim.controller.throttle > 0
    sim.controller.stop("stop button")
    assert sim.controller.next_command() == stop_command()
    sim.run(5)
    assert sim.car.speed == pytest.approx(0, abs=0.001)


def test_throttle_cap_holds_whatever_the_driver_wants(tmp_path):
    sim = Simulation(tmp_path)
    sim.controller.start()
    for wanted, sent in [(127, 40), (40, 40), (-50, 0)]:
        sim.controller.driver.throttle = lambda now, orders, wanted=wanted: wanted
        assert sim.controller.next_command()[6] == (THROTTLE_NEUTRAL + sent) & 0xFF


@pytest.mark.parametrize("method", ["throttle", "on_tile"])
def test_error_in_the_driver_stops_the_car(tmp_path, method):
    sim = Simulation(tmp_path)
    sim.controller.start()

    def broken(*args):
        raise ZeroDivisionError

    setattr(sim.controller.driver, method, broken)
    sim.run(0.5)
    assert not sim.controller.driving
    assert "ZeroDivisionError" in sim.controller.events[-1]


def test_stops_without_telemetry(tmp_path):
    sim = Simulation(tmp_path)
    sim.controller.start()
    sim.run(2)
    sim.now += 1.1
    assert sim.controller.next_command() == stop_command()
    assert "no data" in sim.controller.events[-1]


def test_stops_without_tiles(tmp_path):
    sim = Simulation(tmp_path)
    sim.controller.start()
    sim.run(2)
    sim.car.off_track = True
    lost_at = sim.now
    assert "reads no track" in sim.run_until_stopped()
    assert sim.now - lost_at == pytest.approx(60 / 24, abs=0.3)  # after less than two pieces of track


def test_stops_when_stuck(tmp_path):
    sim = Simulation(tmp_path, SimCar(track=(START, STRAIGHT)))
    sim.controller.start()
    sim.run(2)
    sim.car._move = lambda: None  # blocked by something, but still on the track
    assert "stuck" in sim.run_until_stopped(30)


def test_short_packets_do_not_count_as_telemetry(tmp_path):
    sim = Simulation(tmp_path)
    sim.controller.start()
    for _ in range(30):
        sim.now += 0.045
        sim.controller.on_data(b"\xaf\x01")
        sim.controller.next_command()
    assert not sim.controller.driving


def test_dashboard_position_follows_the_car(tmp_path):
    sim = Simulation(tmp_path)
    assert sim.controller.snapshot()["track"] is None
    sim.controller.start()
    sim.run_until_learned()
    codes = [section.tile for section in sim.controller.driver.track.sections]
    wrong = 0
    for _ in range(300):
        sim.run(0.045)
        state = sim.controller.snapshot()
        assert 0 <= state["track"]["progress"] <= 1
        wrong += codes[state["track"]["index"]] != sim.car.piece.tile
    assert wrong < 15  # a new tile is known at most one notification later
    json.dumps(state)
    sim.controller.stop("stop button")
    assert sim.controller.snapshot()["track"]["index"] is None
