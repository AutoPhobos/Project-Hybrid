import pytest

from project_hybrid.optimiser import Optimiser
from project_hybrid.settings import Settings, Training
from project_hybrid.simcar import HAIRPIN_LEFT, LEFT, START, STRAIGHT, Piece, SimCar
from project_hybrid.tiles import load_tiles
from project_hybrid.trackmap import Lap, TrackMap
from tests.simulation import Simulation


@pytest.fixture
def track():
    lap = Lap((1, 2, 3), (1.0, 2.0, 1.0))
    return TrackMap.from_laps(lap, lap, learn_throttle=20)


@pytest.fixture
def optimiser(track):
    return Optimiser(track, Settings(), load_tiles(), slowest=20)


def speeds(track):
    return [section.speed for section in track.sections]


def test_small_steps_up_to_the_cap(track, optimiser):
    assert optimiser.clean_lap()
    assert speeds(track) == [22, 22, 21]
    for _ in range(50):
        optimiser.clean_lap()
    assert speeds(track) == [40, 40, 40]
    assert not optimiser.clean_lap()


def test_steps_get_smaller_near_a_limit(track, tmp_path):
    fast = Training(step_factor=4).apply(Settings())
    optimiser = Optimiser(track, fast, load_tiles(), slowest=20)
    curve = track.sections[2]
    seen = []
    for _ in range(4):
        optimiser.clean_lap()
        seen.append(curve.speed)
    assert seen == [24, 28, 32, 36]
    optimiser.left_track(2, near_end=False)
    assert (curve.speed, curve.limit) == (32, 33)  # back to the last speed that worked
    curve.limit, seen = 40, []
    for _ in range(5):
        optimiser.clean_lap()
        seen.append(curve.speed)
    assert seen == [36, 38, 39, 40, 40]


def test_a_speed_that_worked_before_can_become_too_fast(track, optimiser):
    """For example because the battery is full now."""
    curve = track.sections[2]
    curve.speed = curve.clean = curve.limit = 35
    optimiser.left_track(2, near_end=False)
    assert (curve.speed, curve.limit, curve.clean) == (32, 32, 32)
    optimiser.clean_lap()
    assert curve.speed == 32


def test_leaving_the_track_sets_a_limit_for_good(track, optimiser):
    for section, speed in zip(track.sections, (30, 30, 30)):
        section.speed = speed
    assert optimiser.left_track(2, near_end=False) == [2]
    for _ in range(50):
        optimiser.clean_lap()
    assert speeds(track) == [40, 40, 27]


def test_faster_section_before_it_is_lowered_too(track, optimiser):
    for section, speed in zip(track.sections, (30, 36, 25)):
        section.speed = speed
    assert optimiser.left_track(2, near_end=False) == [2, 1]
    assert speeds(track) == [30, 33, 22]


def test_next_section_is_lowered_too_near_the_end(track, optimiser):
    for section, speed in zip(track.sections, (30, 36, 25)):
        section.speed = speed
    assert optimiser.left_track(1, near_end=True) == [1, 2]
    assert speeds(track) == [30, 33, 22]


def test_never_slower_than_learning(track, optimiser):
    optimiser.left_track(0, near_end=True)
    assert speeds(track) == [20, 20, 20]


def test_gets_faster_leaves_the_track_once_and_remembers(tmp_path):
    sim = Simulation(tmp_path)
    sim.controller.start()
    assert "no track tile" in sim.run_until_stopped()  # the hairpin allows about 35
    hairpin = sim.controller.driver.track.sections[4]
    assert hairpin.limit is not None
    laps = sim.controller.driver.lap_times
    assert laps[-1] < 0.75 * laps[0]

    sim.car.put_back()
    sim.controller.start()
    assert sim.run(300) is False
    assert sim.controller.driving, "left the track again"
    sections = sim.controller.driver.track.sections
    assert sections[4].speed == sections[4].limit == hairpin.limit
    assert max(section.speed for section in sections) == 40
    assert sim.controller.driver.track.best_lap < laps[-1]
    assert len(list(tmp_path.glob("car/*"))) == 1


def test_stop_button_and_lost_data_do_not_count_as_leaving_the_track(tmp_path):
    sim = Simulation(tmp_path)
    sim.controller.start()
    sim.run_until_learned()
    sim.run(5)
    sim.controller.stop("stop button")
    sim.controller.start()
    sim.run_until_learned()
    sim.run(5)
    sim.now += 2
    sim.controller.next_command()
    assert not sim.controller.driving
    assert all(section.limit is None for section in sim.controller.driver.track.sections)


TIGHT = Piece(0x0B, 0.2, max_speed=0.45)


@pytest.mark.parametrize("training", ["careful", "normal", "fast"])
@pytest.mark.parametrize(
    "pieces",
    [
        (STRAIGHT, TIGHT, TIGHT, STRAIGHT, STRAIGHT, LEFT),
        (HAIRPIN_LEFT, STRAIGHT, HAIRPIN_LEFT, LEFT, TIGHT),
        (TIGHT, LEFT, STRAIGHT, TIGHT, STRAIGHT, HAIRPIN_LEFT, STRAIGHT, STRAIGHT),
    ],
)
def test_ends_up_fast_and_on_the_track(tmp_path, pieces, training):
    """Like a real evening: put the car back and press start until it stays on."""
    sim = Simulation(tmp_path, SimCar(track=(START, *pieces)), training)
    learning = None
    for _ in range(10):
        sim.car.put_back()
        sim.run(1)
        sim.controller.start()
        if not sim.run(300, until=lambda: not sim.controller.driving):
            break
        learning = learning or sim.controller.driver.lap_times[0]
    assert sim.controller.driving
    assert sim.controller.driver.lap_times[-1] < 0.9 * learning


def test_reset_speeds(tmp_path):
    sim = Simulation(tmp_path, training="careful")
    sim.controller.start()
    sim.run_until_stopped()
    sim.controller.reset_speeds()
    sections = sim.controller.driver.track.sections
    assert [section.speed for section in sections] == [26, 26, 20, 26, 20]
    assert all(section.limit is None for section in sections)

    sim.car.put_back()  # the reset is in the file too
    sim.run(1)
    sim.controller.start()
    sim.run_until_learned()
    assert all(section.limit is None for section in sim.controller.driver.track.sections)


def test_reset_is_ignored_while_driving(tmp_path):
    sim = Simulation(tmp_path)
    sim.controller.reset_speeds()  # no track yet
    sim.controller.start()
    sim.run_until_learned()
    sim.run(30)
    before = speeds(sim.controller.driver.track)
    sim.controller.reset_speeds()
    assert speeds(sim.controller.driver.track) == before
