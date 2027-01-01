import json
from dataclasses import replace

import pytest

from project_hybrid.settings import Training
from project_hybrid.simcar import DEMO_TRACK, LEFT, START, STRAIGHT, Piece, SimCar
from project_hybrid.trackmap import Lap, LapRecorder, Locator, TrackMap, same_layout
from tests.simulation import Simulation, without_limits


def test_lap_recorder_starts_at_the_line():
    recorder = LapRecorder()
    laps = [recorder.on_tile(tile, now) for now, tile in enumerate([3, 2, 1, 2, 3, 1, 2])]
    assert laps == [None, None, None, None, None, Lap((1, 2, 3), (1, 1, 1)), None]


def test_standing_on_the_line_at_the_start_is_no_crossing():
    recorder = LapRecorder()
    assert recorder.on_tile(1, 0) is None
    assert not recorder.lap_started


def test_same_layout():
    lap = Lap((1, 2, 3), (1.0, 2.0, 1.0))
    assert same_layout(lap, lap)
    assert same_layout(lap, Lap((1, 2, 3), (0.5, 1.0, 0.5)))  # twice as fast
    assert same_layout(lap, Lap((1, 2, 3), (1.1, 1.9, 1.0)))
    assert not same_layout(lap, Lap((1, 3, 2), (1.0, 2.0, 1.0)))
    assert not same_layout(lap, Lap((1, 2, 3), (1.0, 3.0, 1.0)))  # one more straight


def test_learns_the_track(tmp_path):
    sim = Simulation(tmp_path)
    sim.controller.start()
    sim.run_until_learned()
    assert 2.9 < sim.car.distance / sim.car.track_length < 3.1  # one to find the line, two to compare
    assert sim.top_throttle == 24  # normal training

    (path,) = tmp_path.glob("car/track_*.json")
    sections = json.loads(path.read_text("utf-8"))["sections"]
    assert [section["tile"] for section in sections] == [1, 2, 3, 2, 5]
    # Identical pieces in a row, counted by timing. The hairpin is one longer piece.
    assert [section["pieces"] for section in sections] == [1, 2, 2, 3, 1]


def learned(folder, car=None):
    sim = Simulation(folder, car)
    sim.controller.start()
    sim.run_until_learned()
    return sim


def test_known_track_needs_no_slow_lap(tmp_path):
    learned(tmp_path)
    again = Simulation(tmp_path)
    again.car.distance = 2.0  # somewhere on the track
    again.controller.start()
    start = again.now
    again.run_until_learned()
    assert again.now - start < 8  # a slow lap takes 14 s
    assert again.controller.driver.racer.section.tile == again.car.piece.tile
    again.run(20)
    assert again.controller.driver.mode == "racing"
    assert len(list(tmp_path.glob("car/*"))) == 1


def sections(*tiles, lengths=None):
    lap = Lap(tiles, lengths or (1.0,) * len(tiles))
    return TrackMap.from_laps(lap, lap, learn_throttle=20).sections


def test_locator_needs_an_unambiguous_place():
    locator = Locator(sections(1, 2, 3, 2, 4))
    assert [locator.on_tile(tile) for tile in (2, 3)] == [None, 2]
    locator = Locator(sections(1, 2, 3, 2, 3))
    assert [locator.on_tile(tile) for tile in (3, 2)] == [None, 3]
    locator = Locator(sections(1, 2, 3, 2, 3))
    assert [locator.on_tile(tile) for tile in (2, 3, 1)] == [None, None, 0]


def test_locator_also_uses_the_lengths():
    """Our own track has the same curves several times, but not equally long."""
    track = sections(1, 4, 3, 2, 4, 3, 2, 4, lengths=(1, 1, 1, 1, 4, 1, 2, 3))  # 1 is 20 units
    locator = Locator(track)
    assert locator.on_tile(3) is None
    assert locator.on_tile(2, distance=9) is None  # started somewhere on the curve
    assert locator.on_tile(4, distance=41) == 7  # the long straight
    locator = Locator(track)
    locator.on_tile(4)
    assert locator.on_tile(3, distance=50) == 5  # only one right curve is that long


def test_locator_notices_another_track():
    locator = Locator(sections(1, 2, 3))
    assert [locator.on_tile(tile) for tile in (2, 4, 5, 6)] == [None] * 4
    assert not locator.failed
    assert locator.on_tile(7) is None
    assert locator.failed


OURS = sections(1, 4, 3, 2, 4, 3, 2, 4, lengths=(1, 1, 1, 1, 4, 1, 2, 3))


def test_locator_copes_with_a_missed_tile():
    """From the log: section 6 was not read. The app said "This is another track" and stopped."""
    locator = Locator(OURS)
    readings = [(4, None), (2, 32), (4, 9), (2, 176), (4, 74), (1, 106)]
    places = [locator.on_tile(tile, way and way * 20 / 36) for tile, way in readings]  # OURS has pieces of 20
    assert not locator.failed
    assert places[-1] == 0
    assert all(place in (None, expected) for place, expected in zip(places, (4, 3, 4, 6, 7, 0)))


@pytest.mark.parametrize("start", range(8))
@pytest.mark.parametrize("wrong", [None, 0, 1, 2])
def test_locator_never_finds_a_wrong_place(start, wrong):
    """The first tile is often old: the car still reports it after it was moved by hand."""
    locator = Locator(OURS)
    for step in range(16):
        index = (start + step) % 8
        tile = 9 if step == wrong and OURS[index].tile != 1 else OURS[index].tile
        distance = None if step == 0 else OURS[index - 1].length * (0.5 if step == 1 else 1)
        found = locator.on_tile(tile, distance)
        if found is not None:
            assert found == index
            return
    pytest.fail("not found")


@pytest.mark.parametrize(
    "track",
    [
        (*DEMO_TRACK[:2], LEFT, *DEMO_TRACK[2:]),  # other tiles
        (*DEMO_TRACK[:3], STRAIGHT, STRAIGHT, *DEMO_TRACK[3:]),  # same tiles, one section is longer
    ],
)
def test_changed_track_is_noticed_and_learned(tmp_path, track):
    learned(tmp_path)
    changed = Simulation(tmp_path, SimCar(track=without_limits(track)))
    changed.controller.start()
    learned_text = "Track learned: two laps match. Race mode starts"
    assert changed.run(200, until=lambda: learned_text in changed.controller.events)
    # Its map has the times of slow laps only.
    lap = changed.controller.driver.track.as_lap().time
    assert lap == pytest.approx(changed.car.track_length / 0.24, rel=0.05)


def test_track_changed_button_learns_first(tmp_path):
    sim = learned(tmp_path)
    sim.controller.track_changed()  # ignored while driving
    sim.run(1)
    assert sim.controller.driver.mode == "racing"
    sim.controller.stop("stop button")
    sim.controller.track_changed()
    sim.controller.start()
    assert sim.controller.driver.mode == "looking for start/finish"
    sim.run_until_learned()
    assert "This track is already known. Race mode starts" in sim.controller.events


def test_damaged_track_file_is_learned_again(tmp_path):
    learned(tmp_path)
    for file in tmp_path.glob("car/*.json"):
        file.write_text("{broken", encoding="utf-8")
    again = learned(tmp_path)
    assert "Track learned: two laps match. Race mode starts" in again.controller.events


def test_leaving_the_track_while_learning_makes_the_next_try_slower(tmp_path):
    narrow = Piece(0x0B, 0.35, max_speed=0.255)  # throttle 25 or less
    sim = Simulation(tmp_path, SimCar(track=(START, STRAIGHT, narrow, STRAIGHT)))
    sim.controller.training = Training(learn_extra=8)
    tries = []
    for _ in range(4):
        sim.car.put_back()
        sim.run(1)
        sim.controller.start()
        tries.append(sim.controller.driver.settings.learn_throttle)
        sim.run(60, until=lambda: not sim.controller.driving or sim.controller.driver.mode == "racing")
        if sim.controller.driving:
            break
    assert tries == [28, 24]


def test_one_wrong_reading_does_not_get_into_the_map(tmp_path):
    sim = Simulation(tmp_path)
    sim.controller.start()
    sim.run(60, until=lambda: sim.car.laps == 1 and sim.car.piece == LEFT)
    good = sim.car._notification

    def wrong():
        sim.car._notification = good
        data = bytearray(good())
        data[12] = 0x0A
        return bytes(data)

    sim.car._notification = wrong
    sim.run_until_learned()
    assert sim.car.laps == 4  # one lap more than without the wrong reading
    assert 0x0A not in [section.tile for section in sim.controller.driver.track.sections]


def test_throttle_rises_for_a_car_that_does_not_move(tmp_path):
    sim = Simulation(tmp_path)
    move = sim.car._move
    sim.car._move = lambda: move() if sim.car._throttle >= 25 else None
    sim.controller.start()
    sim.run_until_learned()
    assert 25 <= sim.top_throttle <= 30
    assert sim.controller.driver.track.learn_throttle == sim.controller.driver._learn_throttle


def test_gaps_between_tiles_do_not_matter(tmp_path):
    """The real car may report "no tile" between two pieces."""
    sim = Simulation(tmp_path)
    good = sim.car._notification

    def with_gaps():
        data = bytearray(good())
        position = sim.car.distance % sim.car.track_length % 0.35
        if position > 0.25:
            data[12] = 0xFF
        return bytes(data)

    sim.car._notification = with_gaps
    sim.controller.start()
    sim.run_until_learned()
    assert [section.tile for section in sim.controller.driver.track.sections] == [1, 2, 3, 2, 5]


def test_gives_up_when_laps_never_match(tmp_path):
    sim = Simulation(tmp_path)
    good, lap_tiles = sim.car._notification, [14, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13]

    def random_tiles():
        data = bytearray(good())
        if sim.car.piece == LEFT:
            data[12] = lap_tiles[sim.car.laps % 12]
        return bytes(data)

    sim.car._notification = random_tiles
    sim.controller.start()
    assert "matched" in sim.run_until_stopped(1000)


def test_throttle_stays_the_same_in_all_learning_laps(tmp_path):
    slow = SimCar(track=tuple(replace(piece, length=piece.length * 2) for piece in DEMO_TRACK))
    sim = Simulation(tmp_path, slow)
    sim.controller.start()
    sim.run(60, until=lambda: sim.controller.driver.mode == "learning")
    throttle = sim.controller.throttle
    seen = set()
    sim.run(40, until=lambda: seen.add(sim.controller.throttle) or sim.controller.driver.mode == "racing")
    assert seen - {sim.controller.throttle} <= {throttle}
