import pytest

from project_hybrid.racer import Racer
from project_hybrid.settings import Settings
from project_hybrid.simcar import DEMO_TRACK, LEFT, STRAIGHT
from project_hybrid.trackmap import Lap, TrackMap
from tests.simulation import Simulation


@pytest.fixture
def racer():
    """start (1 s), straight (2 s), curve (1 s) at throttle 20, raced with 26, 26 and 20."""
    lap = Lap((1, 2, 3), (1.0, 2.0, 1.0))
    track = TrackMap.from_laps(lap, lap, learn_throttle=20)
    track.sections[0].speed = track.sections[1].speed = 26
    return Racer(track, Settings(), now=0.0)


def test_slows_down_before_the_curve(racer):
    assert racer.throttle(0.9) == 26  # a straight follows: no braking
    racer.on_tile(2, 1.0)
    # Expected: 2 s * 20 / 26 = 1.54 s. Braking after 60 % of that = 0.92 s.
    assert racer.throttle(1.9) == 26
    assert racer.throttle(1.95) == 20
    racer.on_tile(3, 2.4)
    assert racer.throttle(2.5) == 20
    racer.on_tile(1, 3.4)
    assert racer.throttle(3.5) == 26


def test_slows_down_at_the_curve_even_when_it_comes_early(racer):
    racer.on_tile(2, 1.0)
    racer.on_tile(3, 1.2)
    assert racer.throttle(1.2) == 20


def test_measures_every_section_again(racer):
    racer.on_tile(2, 0.7)
    assert racer.track.sections[0].measured_duration == 0.7
    assert racer.track.sections[0].measured_throttle == 26


def test_unexpected_tile_means_slow_until_the_line(racer):
    racer.on_tile(3, 1.0)
    assert racer.lost
    assert racer.throttle(1.1) == 20
    racer.on_tile(2, 2.0)
    assert racer.lost
    racer.on_tile(1, 3.0)
    assert not racer.lost
    assert racer.throttle(3.1) == 26


def test_overdue_section(racer):
    racer.on_tile(2, 1.0)
    assert not racer.overdue(5.0)
    assert racer.overdue(6.0)


def test_racing_is_faster_than_learning(tmp_path):
    sim = Simulation(tmp_path, training="careful")
    sim.controller.start()
    sim.run_until_learned()
    sim.run(60)
    learning, *racing = sim.controller.driver.lap_times[1:]
    assert sim.controller.driving
    assert max(racing) < learning
    assert sim.top_throttle <= 40


def test_changed_track_is_learned_again_while_driving(tmp_path):
    sim = Simulation(tmp_path)
    sim.controller.start()
    sim.run_until_learned()
    sim.car.track = (*DEMO_TRACK[:3], LEFT, STRAIGHT, *DEMO_TRACK[3:])
    sim.car.track_length = sum(piece.length for piece in sim.car.track)
    sim.run(60, until=lambda: sim.controller.driver.mode == "learning")
    assert sim.controller.driver.mode == "learning"
    sim.run_until_learned()
    assert [section.tile for section in sim.controller.driver.track.sections] == [1, 2, 3, 2, 3, 2, 5]


def test_stops_when_the_last_tile_stays_after_leaving_the_track(tmp_path):
    sim = Simulation(tmp_path)
    sim.controller.start()
    sim.run_until_learned()
    sim.run(2)
    sim.car._move = lambda: None
    stuck_at = sim.now
    assert "much too long" in sim.run_until_stopped()
    assert sim.now - stuck_at < 7  # sooner than the 10 s of the watchdog
