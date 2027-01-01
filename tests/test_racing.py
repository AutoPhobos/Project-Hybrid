import random

import pytest

from project_hybrid.racer import Racer
from project_hybrid.safety import Watchdog
from project_hybrid.settings import Settings
from project_hybrid.simcar import DEMO_TRACK, LEFT, STRAIGHT, SimCar
from project_hybrid.trackmap import Lap, TrackMap
from tests.simulation import Simulation, without_limits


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
            used.append(self.racer.throttle(self.now))
            self.racer.sent(used[-1], used[-1], self.now)
            self.racer.moved(used[-1], self.now)  # the car follows at once
        return used

    def tile(self, tile):
        return self.racer.on_tile(tile, self.now)


@pytest.fixture
def drive():
    return Drive()


def test_speeds_up_and_slows_down_gradually(drive):
    """Our car slid off whenever the throttle jumped by 65 or more."""
    used = []
    for tile in (2, 3, 2, 5, 1, 2, 3, 2, 5, 1):
        used += drive.go(1)
        drive.tile(tile)
    steps = [b - a for a, b in zip(used, used[1:])]
    assert max(steps) <= 2 and min(steps) >= -3  # in 0.01 s
    assert min(used) >= 20  # never 0 just to brake
    assert max(used) > 45


def test_reaches_full_speed_on_a_long_straight_and_is_slow_at_its_end(drive):
    drive.go(1)
    drive.tile(2)
    drive.racer.section.length = 150
    used = drive.go(1)
    assert used.count(60) > 0.6 * len(used)
    assert used[-1] == 30
    drive.tile(3)
    assert drive.racer.throttle(drive.now) == 30


def test_hardly_speeds_up_on_a_short_piece_between_two_curves():
    """Start/finish is like that on our track."""
    drive = Drive()
    for section, speed in zip(drive.racer.track.sections, (118, 37, 37, 37, 58)):
        section.speed = speed
    drive.racer.index = 4
    drive.go(1)
    drive.tile(1)
    assert max(drive.go(1)) < 75


def test_looks_further_than_the_next_section(drive):
    """A short piece can be too short to brake."""
    sections = drive.racer.track.sections
    sections[0].speed, sections[1].speed, sections[2].speed = 110, 100, 25
    sections[1].length = 10
    sections[0].length = 300
    used = drive.go(1)
    assert max(used) == 110
    assert used[-1] < 60


def test_brakes_later_with_a_smaller_margin(drive):
    shares = []
    for margin in (2.0, 1.0):
        drive = Drive()
        drive.racer.track.sections[1].brake_margin = margin
        drive.go(1)
        drive.tile(2)
        drive.racer.section.length = 150
        shares.append(drive.go(1).count(60))
    assert shares[1] > shares[0]


def test_slows_down_when_the_curve_comes_early(drive):
    drive.racer.track.sections[1].length = 100
    drive.go(1)
    drive.tile(2)
    drive.go(0.6)
    drive.tile(3)
    drive.go(0.7)
    assert drive.racer.throttle(drive.now) == 30


def test_reports_clean_passes_and_measures_the_section(drive):
    drive.go(0.9)
    assert drive.tile(2) == 0
    section = drive.racer.track.sections[0]
    assert section.length == pytest.approx(20 - 0.4 * 2, abs=0.3)
    assert section.seconds == pytest.approx(drive.now, abs=0.01)


def test_one_strange_tile_does_not_make_the_car_slow(drive):
    drive.go(1)
    assert drive.tile(9) is None  # the straight, misread
    assert (drive.racer.index, drive.racer.lost) == (1, False)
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
    drive.now += 0.6  # the whole curve, without a tile
    drive.racer.moved(35, drive.now)
    drive.tile(2)
    assert drive.racer.index == 3
    assert not drive.racer.lost


def test_lost_after_several_strange_tiles_and_found_before_the_line(drive):
    for tile in (8, 9, 8):
        drive.tile(tile)
    assert drive.racer.lost
    assert drive.racer.throttle(drive.now) == 20
    drive.tile(3)
    drive.now += 1
    drive.racer.moved(20, drive.now)
    drive.tile(2)
    assert (drive.racer.index, drive.racer.lost) == (3, False)  # without start/finish


def test_a_misread_tile_changes_a_length_only_a_little(drive):
    drive.go(1)
    drive.tile(2)
    drive.go(0.05)
    drive.tile(3)  # much too early
    assert drive.racer.track.sections[1].length == pytest.approx(40 - 40 * 0.2 * 0.4)


def test_overdue_section(drive):
    for seconds, overdue in ((2, False), (2, True)):
        for _ in range(round(seconds / STEP)):
            drive.now += STEP
            drive.racer.moved(20, drive.now)
        assert drive.racer.overdue(drive.now) == overdue


def test_notices_quickly_when_there_is_no_track_any_more(drive):
    drive.go(0.5)
    drive.racer.seen(drive.now)
    left = drive.now
    while not drive.racer.missing(drive.now):
        drive.now += STEP
        drive.racer.moved(60, drive.now)
    assert 0.5 < drive.now - left < 1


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
    sim.car.track = without_limits((*DEMO_TRACK[:3], LEFT, STRAIGHT, *DEMO_TRACK[3:]))
    sim.car.track_length = sum(piece.length for piece in sim.car.track)
    sim.run(90, until=lambda: sim.controller.driver.mode == "learning")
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
    sim = Simulation(tmp_path, SimCar(track=without_limits(DEMO_TRACK)))
    sim.controller.start()
    sim.run_until_learned()
    sim.run(20)
    sim.controller.stop("stop button")
    before = sim.store.last_used().sections[3].length
    shorter = Simulation(tmp_path, SimCar(track=without_limits((*DEMO_TRACK[:6], *DEMO_TRACK[7:]))))
    for _ in range(5):
        shorter.car.put_back()
        shorter.run(1)
        shorter.controller.start()
        if not shorter.run(120, until=lambda: not shorter.controller.driving):
            break
    assert shorter.controller.driving
    assert shorter.controller.driver.track.sections[3].length < 0.8 * before


# ---- The car counts the pieces of track ----


def counting(drive, pieces, speed=20):
    """Drives one piece of 20 after the other. The count goes up at the end of each."""
    for _ in range(pieces):
        drive.now += 20 / speed
        drive.count = getattr(drive, "count", 254) + 1
        drive.racer.moved(speed, drive.now, drive.count % 256)


def test_counting_corrects_the_place_in_a_long_section(drive):
    drive.racer.moved(20, drive.now, 254)
    counting(drive, 1)
    drive.tile(2)
    drive.racer.section.pieces, drive.racer.section.length = 4, 90.0  # really 80
    counting(drive, 2)
    assert drive.racer.progress() == pytest.approx(0.5)
    assert drive.racer.place() == pytest.approx(1 + 2)


def test_wrong_tile_in_the_middle_of_a_section_changes_nothing(drive):
    drive.racer.moved(20, drive.now, 254)
    counting(drive, 1)
    drive.tile(2)
    drive.racer.section.pieces, drive.racer.section.length = 4, 80.0
    counting(drive, 2)
    drive.tile(3)  # the next section has this tile, but there are two more pieces before it
    assert drive.racer.index == 1
    drive.tile(2)
    counting(drive, 2)
    drive.tile(3)
    assert drive.racer.index == 2


def test_number_of_pieces_is_learned(tmp_path):
    sim = Simulation(tmp_path, SimCar(track=without_limits(DEMO_TRACK)))
    sim.controller.start()
    sim.run_until_learned()
    sections = sim.controller.driver.track.sections
    sections[3].pieces = 5  # a wrong estimate
    sim.run(40)
    assert [section.pieces for section in sections] == [1, 2, 2, 3, 1]


def test_no_tile_since_the_start_is_not_leaving_the_track():
    """It may stand beside the track. Then there is nothing to learn from it."""
    watchdog = Watchdog(Settings(), 0.0)
    for step in range(61):
        watchdog.on_telemetry(None, step * 0.05)
    assert watchdog.problem(3.0) is None
    watchdog.on_telemetry(None, 3.1)
    problem = watchdog.problem(3.1)
    assert "after the start" in problem.text and not problem.left_track
    watchdog.on_telemetry(1, 3.2)
    watchdog.on_telemetry(None, 6.3)
    assert watchdog.problem(6.3).left_track
