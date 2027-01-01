"""Hotlap: the plan with made-up times, and the whole mode with a simulated car."""

import asyncio
import random

import pytest

from project_hybrid.garage import Garage
from project_hybrid.hotlap import MOST_STEER, Hotlap, HotlapPlan, Recipe, recipe_of, start_hotlap
from project_hybrid.line import LineChoice, LinePlan
from project_hybrid.optimiser import Optimiser
from project_hybrid.settings import Settings
from project_hybrid.tiles import load_tiles
from project_hybrid.trackmap import HOTLAP, Lap, TrackMap, TrackStore
from tests.test_battle import Arena

TILES = load_tiles()
LAP = Lap((1, 4, 2, 3, 2, 4, 2), (1.0,) * 7)  # three curves, with straights in between
CURVES = (1, 3, 5)


def trained(line="racing line, steering 40", speed=60) -> TrackMap:
    track = TrackMap.from_laps(LAP, LAP, learn_throttle=20)
    track.use_line(line)
    for section in track.sections:
        section.speed = section.clean = section.limit = speed
        section.brake_margin = 1.0
    track.best_lap = 7.0
    return track


class Coach:
    """Drives laps without any car: the test says how long the sections take."""

    def __init__(self, track=None, cap=100):
        self.track = track or trained()
        start_hotlap(self.track)
        self.events = []
        optimiser = Optimiser(self.track, Settings(throttle_cap=cap), TILES, 20)
        self.hotlap = Hotlap(self.track, TILES, optimiser, self.events.append, random.Random(1))

    def drive(self, laps, seconds=lambda index, recipe: 1.0):
        for _ in range(laps):
            for index in range(len(self.track.sections)):
                self.hotlap.passed(index, seconds(index, recipe_of(self.track, index)))

    def until(self, text, seconds=lambda index, recipe: 1.0):
        for _ in range(100):
            self.drive(1, seconds)
            if any(text in event for event in self.events):
                return
        raise AssertionError(self.events)


# ---- Start ----


def test_begins_with_the_best_line_of_the_training():
    track = trained("centre")
    track.use_line("late apex, steering 30")
    track.best_lap = 6.5
    track.sections[1].speed, track.sections[1].clean = 72, 70
    assert "late apex, steering 30" in start_hotlap(track)
    assert track.line == HOTLAP and track.best_lap is None
    assert track.sections[1].speed == 70  # only what has worked
    recipe = recipe_of(track, 1)
    assert (recipe.steer, recipe.entry, recipe.exit) == (30, -1, -1)
    assert recipe.apex == pytest.approx(0.68)


def test_goes_on_where_it_ended_unless_the_training_got_better():
    track = trained()
    start_hotlap(track)
    track.best_lap = 7.5  # the trials cost time at first
    track.recipes[1] = Recipe(steer=55).__dict__
    track.use_line("centre")
    assert "last one ended" in start_hotlap(track)  # or the car would repeat all its mistakes
    assert recipe_of(track, 1).steer == 55
    track.use_line("racing line, steering 40")
    track.best_lap = 6.0
    assert "racing line" in start_hotlap(track)
    assert recipe_of(track, 1).steer == 40


def test_the_line_of_the_training_stays_as_it_was():
    coach = Coach()
    coach.drive(60, lambda index, recipe: 1.0 - recipe.steer / 1000)
    coach.track.use_line("racing line, steering 40")
    assert coach.track.best_lap == 7.0
    assert {section.speed for section in coach.track.sections} == {60}


def test_plan_is_the_same_as_the_normal_line_at_first():
    track = trained()
    normal = LinePlan(track.sections, TILES, LineChoice("racing line", 40))
    start_hotlap(track)
    plan = HotlapPlan(track, TILES)
    for index in range(len(track.sections)):
        for progress in (0, 0.48, 1):
            steer = plan.place(index, progress) * MOST_STEER
            assert steer == pytest.approx(normal.place(index, progress) * 40, abs=0.1)


# ---- Trying things out ----


def test_first_try_is_slower_and_then_with_full_speed():
    coach = Coach()
    coach.until("trying")
    curve, trial = next(iter(coach.hotlap._trials.items()))
    assert trial.careful and coach.track.sections[curve].speed == 55
    coach.drive(1)
    assert not trial.careful and coach.track.sections[curve].speed == 60


def test_what_is_slower_goes_back():
    coach = Coach()
    before = [dict(recipe) for recipe in coach.track.recipes]
    at_first = Recipe(**before[1]).line
    coach.until("goes back", lambda index, recipe: 1.0 if recipe.line == at_first else 1.1)
    coach.hotlap._undo_all()
    assert [Recipe(**r).line for r in coach.track.recipes] == [Recipe(**r).line for r in before]
    assert any(recipe["no_help"] for recipe in coach.track.recipes)  # remembers it
    assert {section.speed for section in coach.track.sections if section.tile != 2} == {60}


def test_what_works_has_to_hold_more_speed_and_then_stays():
    coach = Coach()
    coach.until("holds throttle")
    text = next(event for event in coach.events if "holds throttle" in event)
    assert text.endswith("holds throttle 62 instead of 60")
    assert coach.hotlap.faster >= 1


def test_line_that_does_not_hold_more_speed_goes_back():
    coach = Coach()
    coach.until("now with more speed")
    curve, proof = next(iter(coach.hotlap._proofs.items()))
    new = recipe_of(coach.track, curve).line
    while coach.track.sections[curve].speed == 60:
        coach.drive(1)
    assert coach.hotlap.left_track(curve)
    section, recipe = coach.track.sections[curve], recipe_of(coach.track, curve)
    assert (section.speed, section.limit) == (60, 60)
    assert recipe.line == proof.before.line
    assert new in recipe.too_much


def test_exit_while_trying_a_line_blames_the_line():
    coach = Coach()
    coach.until("trying")
    curve, trial = next(iter(coach.hotlap._trials.items()))
    assert coach.hotlap.left_track(curve)
    assert recipe_of(coach.track, curve).too_much == [trial.after.line]
    assert coach.track.sections[curve].speed == 60


def test_exit_somewhere_else_is_up_to_the_optimiser():
    coach = Coach()
    coach.drive(1)
    assert not coach.hotlap.left_track(1)


def test_never_tries_again_what_was_too_much():
    coach = Coach()
    new = Recipe.from_line(LineChoice("racing line", 55)).line
    for index in range(len(coach.track.sections)):
        coach.track.recipes[index]["too_much"].append(new)
    seen = set()
    coach.drive(150, lambda index, recipe: seen.add(recipe.line) or 1.0)
    assert len(seen) > 3
    assert new not in seen


def test_neighbours_do_not_change_at_the_same_time():
    coach = Coach()
    both = 0
    for _ in range(150):
        coach.drive(1)
        changing = coach.hotlap._trials.keys() | coach.hotlap._proofs.keys()
        assert not {1, 3} <= changing and not {3, 5} <= changing
        both += {1, 5} <= changing
    assert both > 0  # far enough apart


def test_finds_the_line_that_is_faster():
    """Cutting more saves time here, and the car only measures it with an error."""
    coach = Coach(cap=60)  # no more speed is possible, so only the time counts
    noise = random.Random(2)
    coach.drive(400, lambda index, recipe: 1.0 - recipe.steer / 500 + noise.uniform(-0.01, 0.01))
    assert all(recipe_of(coach.track, curve).steer >= 55 for curve in CURVES)


def test_time_with_a_misread_tile_does_not_count():
    coach = Coach()
    for _ in range(50):
        for index in range(7):
            if index in (0, 2, 4, 6):
                coach.hotlap.missed()
            else:
                coach.hotlap.passed(index, 1.0)
    assert not any("trying" in event for event in coach.events)


def test_lines_stay_within_their_limits():
    coach = Coach(cap=60)
    coach.drive(600, lambda index, recipe: random.uniform(0.9, 1.1))
    for curve in CURVES:
        recipe = recipe_of(coach.track, curve)
        assert 0 <= recipe.steer <= MOST_STEER
        assert -1 <= recipe.entry <= 0.5 and -1 <= recipe.exit <= 0.5
        assert 0.3 <= recipe.apex <= 0.75


# ---- Saving ----


def test_only_what_is_proved_gets_saved(tmp_path):
    coach = Coach()
    store = TrackStore(tmp_path, "car", 20)
    coach.until("now with more speed")
    while not any(section.speed > 60 for section in coach.track.sections if section.tile != 2):
        coach.drive(1)
    now = ([dict(r) for r in coach.track.recipes], [s.speed for s in coach.track.sections])
    with coach.hotlap.only_proved():
        store.save(coach.track)
    assert ([dict(r) for r in coach.track.recipes], [s.speed for s in coach.track.sections]) == now
    saved = store.last_used()
    assert [saved.sections[curve].speed for curve in CURVES] == [60, 60, 60]
    assert [recipe_of(saved, curve).steer for curve in CURVES] == [40, 40, 40]
    assert saved.hotlap_from == 7.0


def test_another_car_does_not_get_the_lines(tmp_path):
    track = trained()
    start_hotlap(track)
    TrackStore(tmp_path, "one", 20).save(track)
    copy = TrackStore(tmp_path, "two", 20).last_used()
    assert (copy.recipes, copy.hotlap_from, copy.line) == ([], None, "centre")


# ---- The whole mode ----


@pytest.fixture
def arena(tmp_path, monkeypatch):
    random.seed(1)
    arena = Arena(tmp_path, monkeypatch)
    session = arena.cars[0]
    arena.garage.selected = {session.car.id}
    arena.telemetry()
    asyncio.run(arena.garage._start())
    arena.run(150, [session])
    arena.garage.stop("stop button")
    session.sim_car.put_back()
    return arena


def start(arena):
    for session in arena.cars:
        if session.sim_car.off_track:
            session.sim_car.put_back()
    arena.telemetry()
    asyncio.run(arena.garage._start_hotlap())


def test_hotlap_with_a_simulated_car(arena, monkeypatch):
    session = arena.cars[0]
    for section in (track := session.store.last_used()).sections:
        section.limit = section.speed  # as after a long training
    session.store.save(track)
    before = track.best_lap
    start(arena)
    controller = session.controller
    snapshot = arena.garage.snapshot()["cars"][0]
    assert snapshot["hotlap"] is None  # it does not know its place yet
    arena.run(300, [session])
    while not arena.garage.driving:  # it may leave the track now and then
        start(arena)
        arena.run(60, [session])
    hotlap = arena.garage.snapshot()["cars"][0]["hotlap"]
    assert set(hotlap) == {"trying", "tried", "faster"}
    assert controller.driver.track.line == HOTLAP
    assert any("trying" in event for event in controller.events)
    arena.garage.stop("stop button")
    saved = session.store.last_used()
    assert saved.best_laps()[HOTLAP] < before * 1.1
    assert saved.best_laps()["centre"] == before


def test_hotlap_steers_what_the_plan_says(arena):
    session = arena.cars[0]
    start(arena)
    arena.run(3, [session])
    controller = session.controller
    assert controller.driver.hotlap
    controller.driver.plan.place = lambda index, progress: 1.0
    for _ in range(10):
        controller.next_command()
    assert controller.steer == MOST_STEER


def test_training_after_a_hotlap(arena):
    session = arena.cars[0]
    start(arena)
    arena.run(20, [session])
    arena.garage.stop("stop button")
    arena.telemetry()
    asyncio.run(arena.garage._start())
    arena.run(5, [session])
    assert session.controller.driver.hotlap is None
    assert session.controller.driver.track.line == "centre"


def test_battle_after_a_hotlap_uses_a_line_of_the_training(arena):
    session = arena.cars[0]
    start(arena)
    arena.run(40, [session])
    arena.garage.stop("stop button")
    track = session.store.last_used()
    assert HOTLAP in track.best_laps()
    arena.garage.set_line("late apex", 40)  # never driven
    assert arena.garage._trained_line(session, track) == LineChoice()


def test_another_track_ends_the_hotlap(arena):
    """It can't learn a track with the lines of another one."""
    session = arena.cars[0]
    car = session.sim_car
    car.track = (car.track[0], *reversed(car.track[1:]), car.track[4])
    car.track_length = sum(piece.length for piece in car.track)
    start(arena)
    arena.run(120, [session])
    assert not arena.garage.driving
    assert "Choose Training" in session.controller.stop_reason


def test_what_a_hotlap_needs(tmp_path, monkeypatch):
    arena = Arena(tmp_path, monkeypatch)
    arena.garage.selected = {"sim1", "sim2"}
    with pytest.raises(RuntimeError, match="one car"):
        asyncio.run(arena.garage._start_hotlap())
    arena.garage.selected = {"sim1"}
    with pytest.raises(RuntimeError, match="Training first"):
        asyncio.run(arena.garage._start_hotlap())


def test_start_button_follows_the_mode(tmp_path, monkeypatch):
    garage = Garage(Settings(), TILES, tmp_path)
    started = []
    for mode, name in (("training", "_start"), ("hotlap", "_start_hotlap"), ("battle", "_start_battle")):
        monkeypatch.setattr(garage, name, lambda mode=mode: started.append(mode))
    monkeypatch.setattr(garage, "_begin", lambda work: None)
    for mode in ("training", "hotlap", "battle"):
        garage.set_mode(mode, 5)
        garage.begin_start()
        assert garage.snapshot()["mode"] == mode
    assert started == ["training", "hotlap", "battle"]


def test_reset_begins_with_the_training_again():
    track = trained()
    start_hotlap(track)
    track.recipes, track.best_lap = [], None  # what "Reset speeds and limits" does
    assert "racing line, steering 40" in start_hotlap(track)
    assert recipe_of(track, 1).steer == 40
