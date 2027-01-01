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


def lap(track, optimiser, times=1):
    for _ in range(times):
        for index in range(len(track.sections)):
            optimiser.passed(index)


def test_every_section_gets_faster_right_after_it_was_passed(track, optimiser):
    optimiser.passed(1)
    assert speeds(track) == [20, 22, 20]  # no waiting for start/finish
    lap(track, optimiser, 50)
    assert speeds(track) == [40, 40, 40]


def test_steps_grow_with_the_speed(track):
    optimiser = Optimiser(track, Settings(throttle_cap=127), load_tiles(), slowest=20)
    track.sections[1].speed = 100
    optimiser.passed(1)
    assert track.sections[1].speed == 108


def test_steps_get_smaller_near_a_limit(track):
    fast = Training(step_factor=4).apply(Settings())
    optimiser = Optimiser(track, fast, load_tiles(), slowest=20)
    curve = track.sections[2]
    curve.speed, curve.limit = 30, 40
    seen = []
    for _ in range(5):
        optimiser.passed(2)
        seen.append(curve.speed)
    assert seen == [35, 38, 39, 40, 40]


def test_a_curve_that_was_too_fast_gets_a_limit(track, optimiser):
    curve = track.sections[2]
    curve.speed, curve.clean = 30, 28
    optimiser.left_track(2, progress=0.5)
    assert (curve.speed, curve.limit, curve.too_fast) == (27, 27, 30)
    lap(track, optimiser, 200)
    assert speeds(track) == [40, 40, 27]


def test_a_limit_is_tried_again_but_never_the_speed_that_was_too_much(track, optimiser):
    curve = track.sections[2]
    curve.limit = curve.speed = 27
    curve.too_fast = 32
    lap(track, optimiser, 15)
    assert curve.speed == 27
    lap(track, optimiser, 200)
    assert curve.speed == 32 - 3


def test_a_speed_that_worked_before_can_become_too_fast(track, optimiser):
    """For example because the battery is full now."""
    curve = track.sections[2]
    curve.speed = curve.clean = curve.limit = 35
    optimiser.left_track(2, progress=0.5)
    assert (curve.speed, curve.limit, curve.clean) == (32, 32, 32)


def test_a_straight_is_never_blamed_for_the_curve_behind_it(track, optimiser):
    track.sections[1].speed = 40
    curve = track.sections[2]
    curve.speed = 30
    optimiser.left_track(1, progress=0.95)
    assert (track.sections[1].speed, track.sections[1].limit) == (40, None)
    assert curve.limit == 27  # this speed was new, so the curve was too fast


def test_brakes_later_until_the_car_leaves_the_track(track, optimiser):
    straight, curve = track.sections[1:]
    straight.speed = straight.limit = 40
    curve.speed = curve.limit = curve.clean = curve.too_fast = 30
    optimiser.passed(2)
    optimiser.passed(2)
    margin = straight.brake_margin
    assert margin < 2
    optimiser.left_track(1, progress=0.95)
    assert curve.speed == 30  # it worked before, so the car braked too late
    assert straight.brake_margin > margin
    assert track.sections[0].brake_margin >= straight.brake_margin  # it is the same car there
    found = straight.brake_margin
    lap(track, optimiser, 5)
    assert straight.brake_margin == found


def test_leaving_a_straight_too_early_means_it_is_shorter(track, optimiser):
    straight, curve = track.sections[1:]
    straight.speed, curve.speed = 40, 25
    length = straight.length
    optimiser.left_track(1, progress=0.6)
    assert straight.length == pytest.approx(length * 0.8)
    assert (curve.speed, curve.limit, straight.limit) == (25, None, None)


def test_sliding_out_right_after_a_curve(track, optimiser):
    track.sections[2].speed = 30
    optimiser.left_track(0, progress=0.1)
    assert track.sections[2].limit == 27
    assert track.sections[0].limit is None


def test_curves_of_the_same_kind_learn_from_each_other():
    lap = Lap((1, 3, 2, 3), (1.0, 1.0, 2.0, 1.0))
    track = TrackMap.from_laps(lap, lap, learn_throttle=20)
    optimiser = Optimiser(track, Settings(), load_tiles(), slowest=20)
    first, second = track.sections[1], track.sections[3]
    first.speed = 30
    optimiser.passed(1)
    assert second.speed == first.speed
    optimiser.left_track(1, progress=0.5)
    assert second.speed == second.limit == first.limit
    assert (first.too_fast, second.too_fast) == (31, None)


def test_never_slower_than_learning(track, optimiser):
    for index in range(3):
        for progress in (0.1, 0.5, 0.9):
            optimiser.left_track(index, progress)
    assert min(speeds(track)) == 20


def test_gets_faster_finds_the_limits_and_remembers_them(tmp_path):
    """The hairpin allows about 35. One exit for its speed, and perhaps one for the braking point."""
    sim = Simulation(tmp_path)
    sim.controller.start()
    assert "off the track" in sim.run_until_stopped()
    hairpin = sim.controller.driver.track.sections[4]
    assert hairpin.limit is not None
    laps = sim.controller.driver.lap_times
    assert laps[-1] < 0.75 * laps[0]

    for _ in range(2):
        sim.car.put_back()
        sim.run(1)
        sim.controller.start()
        if not sim.run(300, until=lambda: not sim.controller.driving):
            break
    assert sim.controller.driving, "left the track again and again"
    sections = sim.controller.driver.track.sections
    assert 32 <= sections[4].speed <= 35
    assert [section.speed for section in sections[:4]] == [40, 40, 40, 40]  # never blamed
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
