import random

import pytest

from project_hybrid.racer import Racer
from project_hybrid.settings import Settings
from project_hybrid.simcar import DEMO_TRACK, LEFT, STRAIGHT, SimCar
from project_hybrid.trackmap import Lap, TrackMap
from tests.simulation import Simulation


STEP = 0.01


class Drive:
    """A racer on: start (1 s), straight (2 s), curve (1 s), straight (2 s), hairpin (1 s).

    The lengths are 20, 40, 20, 40 and 20, at a learning throttle of 20.
    """

    def __init__(self):
        lap = Lap((1, 2, 3, 2, 5), (1.0, 2.0, 1.0, 2.0, 1.0))
        track = TrackMap.from_laps(lap, lap, learn_throttle=20)
        for section, speed in zip(track.sections, (60, 60, 30, 60, 25)):
            section.speed = speed
        self.racer = Racer(track, Settings(), now=0.0)
        self.now = 0.0

    def go(self, share):
        """Drive until this share of the section is done. Returns the throttles used."""
        used = []
        while self.racer.progress() < share:
            self.now += STEP
            used.append(self.racer.throttle())
            self.racer.sent(used[-1], used[-1], self.now)
        return used

    def tile(self, tile):
        return self.racer.on_tile(tile, self.now)


@pytest.fixture
def drive():
    return Drive()


def test_full_throttle_on_a_straight_and_brakes_only_at_the_end(drive):
    assert set(drive.go(1)) == {60}  # a straight follows: no braking
    drive.tile(2)
    drive.racer.section.length = 100
    used = drive.go(1)
    assert used[0] == 60 and used[-1] in (0, 30)
    assert used.index(0) > 0.6 * len(used)
    drive.tile(3)
    assert drive.racer.throttle() == 30


def test_brakes_later_with_a_smaller_margin(drive):
    shares = []
    for margin in (2.0, 1.0):
        drive = Drive()
        drive.racer.section.speed = 60
        drive.racer.track.sections[1].brake_margin = margin
        drive.go(1)
        drive.tile(2)
        used = drive.go(1)
        shares.append(used.count(60))
    assert shares[1] > shares[0]


def test_slows_down_at_the_curve_even_when_it_comes_early(drive):
    drive.go(1)
    drive.tile(2)
    drive.go(0.8)
    drive.tile(3)
    assert drive.racer.throttle() == 30


def test_reports_clean_passes_and_measures_the_section(drive):
    drive.go(0.9)
    assert drive.tile(2) == 0
    section = drive.racer.track.sections[0]
    assert section.length == pytest.approx(18, abs=1)
    assert section.seconds == pytest.approx(drive.now, abs=0.01)


def test_one_strange_tile_does_not_make_the_car_slow(drive):
    drive.go(1)
    assert drive.tile(9) is None  # the straight, misread
    assert (drive.racer.index, drive.racer.lost) == (1, False)
    assert drive.racer.throttle() == 60
    drive.go(1)
    drive.tile(3)
    assert drive.racer.index == 2
    assert drive.racer.misread == [(0, 9)]


def test_short_misreading_in_the_middle_changes_nothing(drive):
    drive.go(1)
    drive.tile(2)
    drive.go(0.3)
    drive.tile(8)
    drive.tile(2)
    assert drive.racer.index == 1
    assert drive.racer.progress() == pytest.approx(0.3, abs=0.05)


def test_finds_its_place_after_a_missed_section(drive):
    drive.go(1)
    drive.tile(2)
    drive.go(1)
    drive.racer.sent(60, 60, drive.now + 0.4)  # the whole curve, without a tile
    drive.now += 0.4
    drive.tile(2)
    assert drive.racer.index == 3
    assert not drive.racer.lost


def test_lost_after_several_strange_tiles_and_found_before_the_line(drive):
    for tile in (8, 9, 8):
        drive.tile(tile)
    assert drive.racer.lost
    assert drive.racer.throttle() == 20
    drive.tile(3)
    drive.tile(2)
    drive.tile(5)
    assert (drive.racer.index, drive.racer.lost) == (4, False)  # without start/finish


def test_a_misread_tile_changes_a_length_only_a_little(drive):
    drive.go(1)
    drive.tile(2)
    drive.go(0.05)
    drive.tile(3)  # much too early
    assert drive.racer.track.sections[1].length == pytest.approx(40 * 0.8)


def test_overdue_section(drive):
    for _ in range(300):
        drive.now += STEP
        drive.racer.sent(20, 20, drive.now)
    assert not drive.racer.overdue(drive.now)
    for _ in range(100):
        drive.now += STEP
        drive.racer.sent(20, 20, drive.now)
    assert drive.racer.overdue(drive.now)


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


class MisreadingCar(SimCar):
    """Reports a wrong tile, or none, on some of the pieces."""

    def __init__(self, share, **options):
        super().__init__(**options)
        self._random = random.Random(1)
        self._share = share
        self._last = None
        self._wrong = None

    def _notification(self):
        data = bytearray(super()._notification())
        if data[12] != self._last:
            self._last = data[12]
            self._wrong = self._random.choice([0xFF, 4, 8]) if self._random.random() < self._share else None
        if self._wrong is not None and data[12] not in (0xFF, 1):
            data[12] = self._wrong
        return bytes(data)


def test_misread_tiles_do_not_slow_the_car_down(tmp_path):
    """Before, one wrong tile meant: learning throttle until start/finish."""
    sim = Simulation(tmp_path, MisreadingCar(0.05))
    sim.controller.start()
    lost = racing = 0
    for _ in range(3000):
        sim.run(0.1)
        if not sim.controller.driving:
            sim.car.put_back()
            sim.run(1)
            sim.controller.start()
        if sim.controller.driver.racer:
            racing += 1
            lost += sim.controller.driver.racer.lost
    assert racing > 2000
    assert lost < 0.01 * racing


def test_changed_length_is_learned_while_racing(tmp_path):
    """One straight less: the same tiles, so only the length is different."""
    sim = Simulation(tmp_path)
    sim.controller.start()
    sim.run_until_learned()
    sim.run(20)
    sim.controller.stop("stop button")
    before = sim.store.last_used().sections[3].length
    shorter = Simulation(tmp_path, SimCar(track=(*DEMO_TRACK[:6], *DEMO_TRACK[7:])))
    for _ in range(5):
        shorter.car.put_back()
        shorter.run(1)
        shorter.controller.start()
        if not shorter.run(120, until=lambda: not shorter.controller.driving):
            break
    assert shorter.controller.driving
    assert shorter.controller.driver.track.sections[3].length < 0.8 * before
