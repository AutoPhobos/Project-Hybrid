"""The map of the track: its shape, and how it grows while the car drives."""

import math
from dataclasses import replace

import pytest

from project_hybrid.layout import LiveMap, Shape, draw, piece_angle
from project_hybrid.simcar import DEMO_TRACK, LEFT, REAL_TRACK, RIGHT, START, STRAIGHT, Piece, SimCar
from project_hybrid.tiles import load_tiles
from project_hybrid.trackmap import TrackStore
from tests.simulation import Simulation

TILES = load_tiles()
CODES = [piece.tile for piece in REAL_TRACK]


def shapes(codes):
    return [Shape(piece_angle(code, TILES, {}), 36) for code in codes]


def test_straights_and_curves():
    (straight, right, left), _ = draw(shapes([2, 4, 3]), closed=False)
    assert straight[0] == (0, 0) and straight[-1] == (36, 0)
    radius = 36 / math.radians(60)
    x, y = 36 + radius * math.sin(math.radians(60)), radius * (1 - math.cos(math.radians(60)))
    assert right[-1] == pytest.approx((x, y), abs=0.1)  # down on the screen is right of the car
    assert left[0] == right[-1]  # no holes
    assert left[-1][1] == pytest.approx(2 * y, abs=0.1)  # and straight ahead again


def test_our_real_track_closes_without_a_gap():
    paths, gap = draw(shapes(CODES), closed=True)
    assert gap == 0
    assert paths[-1][-1] == paths[0][0] == (0, 0)


@pytest.mark.parametrize(
    "codes",
    [
        [piece.tile for piece in DEMO_TRACK],  # turns too little
        [1, 2, 4, 4, 2, 2, 4, 4, 4],  # one end is longer
        [1, 4, 4, 4, 4, 2, 3, 3, 3, 3],  # an 8
        [1, 2],
    ],
)
def test_ends_meet_even_if_the_pieces_do_not_fit(codes):
    paths, _ = draw(shapes(codes), closed=True)
    assert paths[-1][-1] == pytest.approx(paths[0][0], abs=0.1)
    points = [point for path in paths for point in path]
    assert all(math.isfinite(value) for point in points for value in point)


def test_angle_of_a_piece():
    assert [piece_angle(code, TILES, {}) for code in (1, 2, 3, 4, 0x77)] == [0, 0, -60, 60, 0]
    measured = {3: -80, 5: -120, 0x77: 30}
    assert piece_angle(3, TILES, measured) == -60  # the closed loop is better than a measurement
    assert piece_angle(5, TILES, measured) == -120
    assert piece_angle(0x77, TILES, measured) == 30
    chosen = TILES | {5: replace(TILES[5], angle=180)}  # in tiles.toml
    assert piece_angle(5, chosen, measured) == -180


# ---- Live ----


def test_map_grows_piece_by_piece(tmp_path):
    sim = Simulation(tmp_path, SimCar(track=REAL_TRACK, start=0.1))
    assert sim.controller.snapshot()["map"] is None
    sim.controller.start()
    seen = []
    while not (seen and seen[-1]["closed"]):
        assert sim.run(5, until=lambda: sim.controller.snapshot()["map"] not in [None, *seen[-1:]])
        seen.append(sim.controller.snapshot()["map"])
        assert len(seen) < 3000
    lengths = [len(state["sections"]) for state in seen]
    assert {1, 5, 13} <= set(lengths)
    assert seen[-2]["kind"] == "live"
    assert seen[-1]["tiles"] == CODES
    # The car is at the end of what it has found.
    assert all(state["place"]["index"] == len(state["sections"]) - 1 for state in seen[:-1])

    sim.run_until_learned()
    learned = sim.controller.snapshot()["map"]
    assert learned["kind"] == "learned"
    assert sum(section["pieces"] for section in learned["sections"]) == len(CODES)
    assert learned["gap"] == 0


def test_last_track_is_shown_before_the_next_drive(tmp_path):
    sim = Simulation(tmp_path, SimCar(track=REAL_TRACK))
    sim.controller.start()
    sim.run_until_learned()
    sim.controller.stop("stop button")
    again = Simulation(tmp_path, SimCar(track=REAL_TRACK))
    state = again.controller.snapshot()["map"]
    assert (state["kind"], state["place"]) == ("last", None)
    again.controller.track_changed()
    assert again.controller.snapshot()["map"] is None


def test_rebuilt_track_is_shown_instead_of_the_saved_one(tmp_path):
    sim = Simulation(tmp_path, SimCar(track=REAL_TRACK))
    sim.controller.start()
    sim.run_until_learned()
    sim.controller.stop("stop button")
    new = (START, STRAIGHT, *[LEFT] * 3, STRAIGHT, STRAIGHT, *[LEFT] * 3)
    other = Simulation(tmp_path, SimCar(track=new))
    other.controller.start()
    codes = [piece.tile for piece in new]
    assert other.run(120, until=lambda: (other.controller.snapshot()["map"] or {}).get("tiles") == codes)
    other.run_until_learned()
    assert other.run(60, until=lambda: other.controller.snapshot()["map"]["kind"] == "learned")
    assert sum(s["pieces"] for s in other.controller.snapshot()["map"]["sections"]) == len(new)


def test_different_lap_replaces_the_old_one():
    live = LiveMap(TILES)
    for code in (2, 1, 4, 2, 1, 4, 2):
        live._next_piece(code)
    assert live.lap == [1, 4, 2]
    assert live.place()[0] == 2
    live._next_piece(3)  # longer now
    assert (live.lap, live.pieces()) == (None, [1, 4, 2, 3])
    live._next_piece(1)
    assert live.lap == [1, 4, 2, 3]


def test_angle_of_an_unknown_curve_is_measured_and_saved(tmp_path):
    """A piece with a code that is not in tiles.toml: 0.35 m with a radius of 0.34 m, so 59 degrees."""
    strange = Piece(0x77, 0.35, max_speed=0.7, turn=-1)
    track = (START, STRAIGHT, strange, strange, STRAIGHT, strange, RIGHT, strange)
    sim = Simulation(tmp_path, SimCar(track=track), learn_throttle=40, learn_throttle_max=40)
    sim.controller.start()
    sim.run(40)
    assert sim.controller._live.angles[0x77] == -60
    sim.controller.stop("stop button")
    store = TrackStore(tmp_path, "car", slowest=20)
    assert store.last_used().angles[0x77] == -60
