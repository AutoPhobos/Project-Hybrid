import json
from dataclasses import replace

import pytest

from project_hybrid import protocol
from project_hybrid.garage import Garage
from project_hybrid.line import (
    LINES,
    MAX_LINE_STEER,
    MAX_STEER_CHANGE,
    LineChoice,
    LinePlan,
    limit_change,
)
from project_hybrid.settings import Settings
from project_hybrid.simcar import DEMO_TRACK, LEFT, Piece, SimCar
from project_hybrid.tiles import load_tiles
from project_hybrid.trackmap import Lap, TrackMap
from tests.simulation import Simulation

RIGHT = Piece(0x04, 0.35, max_speed=0.56)


def plan(name, *tiles):
    lap = Lap(tiles, (1.0,) * len(tiles))
    sections = TrackMap.from_laps(lap, lap, learn_throttle=20).sections
    return LinePlan(sections, load_tiles(), LineChoice(name))


def test_directions_come_from_the_names():
    turns = {code: tile.turn for code, tile in load_tiles().items()}
    assert [code for code, turn in turns.items() if turn == -1] == [3, 5, 8, 11]
    assert [code for code, turn in turns.items() if turn == 1] == [4, 6, 9, 12]
    assert replace(load_tiles()[3], name="Right curve").turn == 1  # corrected in tiles.toml


def test_racing_line_is_outside_then_inside_then_outside():
    line = plan("racing line", 1, 2, 3, 2)  # a left curve
    assert line.place(1, 0.4) == 0  # middle of the straight
    assert line.place(1, 0.95) == 1  # wide: on the right
    assert line.place(2, 0.0) == 1
    assert line.place(2, 0.5) == -1  # apex: on the left
    assert line.place(2, 1.0) == 1
    assert line.place(3, 0.5) == 0
    assert plan("racing line", 1, 2, 4, 2).place(2, 0.5) == 1  # a right curve: the other way round


def test_late_apex_is_later():
    early, late = plan("racing line", 1, 3), plan("late apex", 1, 3)
    assert early.place(1, 0.4) == -1 < late.place(1, 0.4)
    assert late.place(1, 0.7) == -1


def test_two_curves_in_a_row():
    same = plan("racing line", 1, 3, 5, 2)
    assert [same.place(1, 1), same.place(2, 0)] == [-1, -1]  # one long left curve: stay inside
    other = plan("racing line", 1, 3, 4, 2)
    assert [other.place(1, 1), other.place(2, 0)] == [-1, -1]  # left is outside for the right curve


def test_centre_and_unknown_curves_do_not_steer():
    for line in (plan("centre", 1, 3, 2, 4), plan("racing line", 1, 0x0A, 2, 0x33)):
        assert {line.place(index, step / 10) for index in range(4) for step in range(11)} == {0}


@pytest.mark.parametrize("name", LINES)
def test_places_stay_in_the_lane_and_never_jump(name):
    line = plan(name, 1, 3, 4, 4, 2, 5, 0x0A, 6, 9)
    places = [line.place(index, step / 100) for index in range(9) for step in range(101)]
    assert max(map(abs, places)) <= 1
    assert all(abs(a - b) < 0.15 for a, b in zip(places, places[1:] + places[:1]))


def test_steering_changes_slowly_and_has_a_hard_limit():
    steer, seen = 0, []
    for _ in range(20):
        steer = limit_change(steer, 127)
        seen.append(steer)
    assert seen[0] == MAX_STEER_CHANGE
    assert seen[-1] == MAX_LINE_STEER


@pytest.mark.parametrize("steer", [0, 61, 127, 20.0, True, None])
def test_impossible_steering_values(steer):
    with pytest.raises(ValueError):
        LineChoice("racing line", steer)


def driven(tmp_path, name, track=(*DEMO_TRACK[:4], RIGHT, *DEMO_TRACK[5:])):
    """Races for a while. Returns the simulation and (tile, place, steering byte) of every command."""
    sim = Simulation(tmp_path, SimCar(track=track))
    sim.controller.line = LineChoice(name, 40)
    sim.controller.start()
    frames, command = [], sim.controller.next_command

    def next_command():
        frame = command()
        frames.append((sim.controller.driver.mode, sim.car.piece.tile, sim.car.place, frame[7], frame[10]))
        return frame

    sim.controller.next_command = next_command
    sim.run_until_learned()
    sim.run(15)
    return sim, frames


def test_the_simulated_car_drives_the_line(tmp_path):
    sim, frames = driven(tmp_path, "racing line")
    assert sim.controller.driving
    learning = [frame for frame in frames if frame[0] != "racing"]
    racing = [frame for frame in frames if frame[0] == "racing"]
    assert {steer for _, _, _, steer, _ in learning[:-1]} == {0}  # only steers on a known track
    left = [place for _, tile, place, *_ in racing if tile == LEFT.tile]
    right = [place for _, tile, place, *_ in racing if tile == RIGHT.tile]
    assert min(left) < -0.15 and max(right) > 0.15  # inside
    assert max(left) > 0.15  # outside at the entry
    assert max(abs(frame[2]) for frame in racing) < 0.7  # never near the edge
    assert {assist for *_, assist in frames} == {protocol.ASSIST_HIGH}  # lane keeping stays on


def test_centre_never_steers(tmp_path):
    _, frames = driven(tmp_path, "centre")
    assert {steer for _, _, _, steer, _ in frames} == {0}


def test_no_steering_after_a_stop_or_when_lost(tmp_path):
    sim, _ = driven(tmp_path, "racing line")
    sim.run(20, until=lambda: sim.controller.steer != 0)
    assert sim.controller.steer != 0
    sim.controller.driver.racer.lost = True
    assert sim.controller.driver.place() == 0
    sim.controller.stop("stop button")
    assert sim.controller.steer == 0
    assert sim.controller.next_command() == protocol.stop_command()


def test_line_from_its_key():
    for line in (LineChoice("racing line", 40), LineChoice()):
        assert LineChoice.from_key(line.key) == line
    for key in ("", "zigzag, steering 20", "inside, steering x", "inside, steering 100"):
        with pytest.raises(ValueError):
            LineChoice.from_key(key)


def test_every_line_has_its_own_limits(tmp_path):
    lap = Lap((1, 3, 2), (1.0, 1.0, 1.0))
    track = TrackMap.from_laps(lap, lap, learn_throttle=20)
    curve = track.sections[1]
    curve.speed = curve.clean = curve.limit = 40
    track.best_lap = 5.0

    line = LineChoice("racing line", 30).key
    track.use_line(line)
    assert (curve.speed, curve.limit) == (32, None)  # a bit slower, and it may find new limits
    curve.speed = 50
    track.best_lap = 4.5
    assert track.best_laps() == {"centre": 5.0, line: 4.5}

    track.use_line("centre")
    assert (curve.speed, curve.limit, track.best_lap) == (40, 40, 5.0)
    track.use_line(line)
    assert curve.speed == 50


def test_lines_are_saved_with_the_track(tmp_path):
    sim, _ = driven(tmp_path, "racing line")
    sim.controller.stop("stop button")
    track = sim.store.last_used()
    assert track.line == "racing line, steering 40"
    assert "centre" in track.other_lines


def test_choice_in_the_dashboard(tmp_path):
    garage = Garage(Settings(), load_tiles(), tmp_path)
    garage.use_simulation(True)
    assert garage.snapshot()["line"] == "centre"  # steering is off until it is asked for
    garage.set_line("racing line", 35)
    garage.set_throttle_cap(60)
    assert all(s.controller.line == LineChoice("racing line", 35) for s in garage.sessions.values())
    for name, steer in (("fastest", 30), (None, 30), ([], 30), ("centre", 200), ("centre", "30")):
        garage.set_line(name, steer)
    again = Garage(Settings(), load_tiles(), tmp_path)
    assert again.line == LineChoice("racing line", 35)
    assert again.settings.throttle_cap == 60
    (tmp_path / "dashboard.json").write_text(json.dumps({"line": "x", "throttle_cap": 50}), encoding="utf-8")
    again = Garage(Settings(), load_tiles(), tmp_path)
    assert (again.line, again.settings.throttle_cap) == (LineChoice(), 50)
