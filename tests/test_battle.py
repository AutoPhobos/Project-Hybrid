"""The battle and the steering test, with simulated cars and much faster than real time."""

import asyncio
import random

import pytest

from project_hybrid import garage as garage_module
from project_hybrid.battle import INSIDE, Battle
from project_hybrid.garage import Garage
from project_hybrid.line import LineChoice
from project_hybrid.protocol import ASSIST_HIGH, ASSIST_MEDIUM, SEND_INTERVAL_S
from project_hybrid.settings import Settings
from project_hybrid.simcar import EDGE, REAL_TRACK, START, STEER_TO_THE_EDGE, STRAIGHT, Piece
from project_hybrid.steering_test import SideSteering, load_steering, save_steering
from project_hybrid.tiles import load_tiles
from project_hybrid.traffic import SIDE_SPEED, Position

CAR_LENGTH, CAR_WIDTH = 0.10, 0.045  # m, roughly
RIGHT = Piece(0x04, 0.36, 0.85, turn=1)
LEFT = Piece(0x03, 0.36, 0.85, turn=-1)
OUR_TRACK = (START, RIGHT, LEFT, STRAIGHT, *[RIGHT] * 4, LEFT, STRAIGHT, STRAIGHT, *[RIGHT] * 3)
TURNS = [piece.turn for piece in OUR_TRACK]


class Arena:
    """Two simulated cars in a garage, without connections or real time."""

    def __init__(self, folder, monkeypatch, track=OUR_TRACK, **settings):
        self.now = 1000.0
        monkeypatch.setattr(garage_module, "COUNTDOWN", 0)
        settings = {"throttle_cap": 100, "battle_laps": 6} | settings
        self.garage = Garage(Settings(**settings), load_tiles(), folder)
        self.garage.use_simulation(True)
        self.cars = [self.garage.sessions[name] for name in ("sim1", "sim2")]
        self.touched = 0
        self.biggest_change = 0
        self.beside = 0  # commands during which the cars were next to each other
        self.apart = None  # s after the start until they were not

        async def nothing():
            pass

        for session in self.cars:
            car = session.sim_car
            car.track, car.track_length = track, sum(piece.length for piece in track)
            session.controller._clock = lambda: self.now
            session.connect = session.get_ready = nothing

    def run(self, seconds, cars=None):
        """Until the time is over or the cars have stopped."""
        cars = cars or self.cars
        for session in cars:
            for data in session.sim_car.step(0.1):
                session.controller.on_data(data)
        self.started = start = self.now
        while self.now < start + seconds and self.garage.driving:
            before = [session.controller.throttle for session in cars]
            for session in cars:
                session.sim_car.receive(session.controller.next_command())
            if self.garage.driving and self.now > start + 1:
                changes = [abs(s.controller.throttle - old) for s, old in zip(cars, before)]
                self.biggest_change = max(self.biggest_change, *changes)
            self.now += SEND_INTERVAL_S
            for session in cars:
                for data in session.sim_car.step(SEND_INTERVAL_S):
                    session.controller.on_data(data)
            if len(cars) == 2:
                self._look(*(session.sim_car for session in cars))

    def _look(self, a, b):
        ahead = (a.distance - b.distance + a.track_length / 2) % a.track_length - a.track_length / 2
        if abs(ahead) < CAR_LENGTH:
            self.beside += 1
            self.touched += abs(a.place - b.place) * EDGE < CAR_WIDTH
        elif self.apart is None:
            self.apart = self.now - self.started

    def telemetry(self):
        for session in self.cars:
            for data in session.sim_car.step(0.1):
                session.controller.on_data(data)

    def learn(self, seconds=90):
        """Each car alone, as the README says. Then both get their steering."""
        for session in self.cars:
            self.telemetry()
            self.garage.selected = {session.car.id}
            asyncio.run(self.garage._start())
            self.run(seconds, [session])
            self.garage.stop("stop button")
            session.sim_car.put_back()
            save_steering(session.store.folder, SideSteering(80, ASSIST_HIGH, 3.2))
        self.garage.selected = {session.car.id for session in self.cars}

    def battle(self, seconds=200):
        self.telemetry()
        asyncio.run(self.garage._start_battle())
        self.run(seconds)
        return self.garage.battle


@pytest.fixture
def arena(tmp_path, monkeypatch):
    random.seed(1)
    arena = Arena(tmp_path, monkeypatch)
    arena.learn()
    return arena


# ---- A whole battle ----


def test_cars_overtake_without_touching(arena):
    battle = arena.battle()
    assert battle.winner in (1, 2)
    assert battle.overtakes >= 3
    assert arena.beside > 50  # they really were side by side
    assert arena.touched == 0
    assert arena.biggest_change <= 10  # no abrupt throttle
    assert arena.apart < 5  # s after the start, they are no longer next to each other
    assert not any(session.sim_car.off_track for session in arena.cars)
    # Both show who has won, and why they stopped.
    assert {session.controller.stop_reason for session in arena.cars} == {battle.result}


def test_without_sides_the_same_cars_would_touch(arena, monkeypatch):
    """Makes sure the test above really tests something."""
    monkeypatch.setattr(Battle, "_place", lambda self, number: 0.0)
    arena.battle()
    assert arena.touched > 0


def test_nothing_is_learned_in_a_battle(arena):
    def speeds():
        tracks = [session.store.last_used() for session in arena.cars]
        return [[(s.speed, s.limit, s.length) for s in t.sections] + [t.best_lap] for t in tracks]

    before = speeds()
    arena.battle()
    assert speeds() == before


def test_misread_tiles_do_not_end_a_battle(arena):
    """Only a practising car learns the track again when laps don't fit."""
    notification = arena.cars[0].sim_car._notification

    def misread():
        data = bytearray(notification())
        if arena.cars[0].sim_car.piece_number in (2, 9):
            data[12] = 0x09  # the same two pieces in every lap
        return bytes(data)

    arena.telemetry()
    arena.cars[0].sim_car._notification = misread
    battle = arena.battle()
    assert battle.result.endswith("after 6 laps")
    assert arena.touched == 0


def test_a_car_that_leaves_the_track_loses(arena):
    arena.telemetry()
    asyncio.run(arena.garage._start_battle())
    arena.run(10)
    arena.cars[0].sim_car.off_track = True
    arena.run(5)
    assert not arena.garage.driving
    assert arena.garage.battle.winner == 2
    assert arena.cars[1].controller.stop_reason == "Car 1 left the track, so car 2 wins the battle"
    assert arena.garage._battle_pace == pytest.approx(0.9)  # the next battle is a bit slower


def test_training_works_as_before_after_a_battle(arena):
    arena.battle()
    asyncio.run(arena.garage._start())
    controller = arena.cars[0].controller
    assert controller.orders().practise and controller.orders().place is None
    assert controller.shown_line is None and controller.learns_from_mistakes
    assert arena.garage.snapshot()["battle"]["phase"] is None


def test_what_a_battle_needs(tmp_path, monkeypatch):
    arena = Arena(tmp_path, monkeypatch)
    garage = arena.garage
    with pytest.raises(RuntimeError, match="exactly two"):
        asyncio.run(garage._start_battle())
    garage.selected = {"sim1", "sim2"}
    with pytest.raises(RuntimeError, match="steering test first"):
        asyncio.run(garage._start_battle())
    for session in arena.cars:
        save_steering(session.store.folder, SideSteering(80, ASSIST_HIGH, 3.2))
    with pytest.raises(RuntimeError, match="drive some laps alone"):
        asyncio.run(garage._start_battle())
    assert not garage.driving


def test_stop_during_the_countdown(tmp_path, monkeypatch):
    arena = Arena(tmp_path, monkeypatch)
    arena.learn(80)
    monkeypatch.setattr(garage_module, "COUNTDOWN", 3)
    garage = arena.garage
    garage.set_mode("battle", 5)

    async def start_and_stop():
        garage.begin_start()
        await asyncio.sleep(0.05)
        assert garage.snapshot()["battle"]["countdown"] == 3
        garage.stop("stop button")
        await asyncio.gather(garage._starting, return_exceptions=True)

    asyncio.run(start_and_stop())
    assert not garage.driving
    assert garage.snapshot()["battle"]["countdown"] == 0


def test_choice_is_remembered(tmp_path):
    garage = Garage(Settings(), load_tiles(), tmp_path)
    assert garage.battle_laps == 10
    garage.set_mode("battle", 20)
    for chosen, laps in (("battle", 0), ("battle", 51), ("battle", "5"), (1, 5), ("x", 5), (None, None), ([], 5)):
        garage.set_mode(chosen, laps)
    assert (garage.mode, garage.battle_laps) == ("battle", 20)
    again = Garage(Settings(), load_tiles(), tmp_path)
    assert (again.mode, again.battle_laps) == ("training", 20)  # the app always begins with training


# ---- The plan ----


class Plan:
    """A battle without any cars: the test says where they are."""

    def __init__(self, **options):
        values = {"laps": 10, "ease": 0.08, "braking": 120, "learn_throttle": 20} | options
        self.events = []
        self.battle = Battle(
            (1, 2), TURNS, event=self.events.append, choice=random.Random(1), **values
        )
        self.now = 0.0
        self.learned = {1: 60, 2: 60}

    def always(self, number):
        """Instead of chance: 0 = around the outside and strikes back, 1 = neither."""
        self.battle._random.random = lambda: number

    def orders(self, first, second):
        self.now += 1
        where = {1: first, 2: second}
        positions = {
            number: None if place is None else Position(number, (1,), place % 14, 14, 60, self.learned[number])
            for number, place in where.items()
        }
        return [self.battle.orders(number, positions, self.now) for number in (1, 2)]


def test_start_side_by_side():
    plan = Plan()
    plan.battle._front = 2
    left, right = plan.orders(None, None)
    assert (left.place, right.place) == (-1, 1)
    assert (left.roll, right.roll) == (0, 35)  # car 2 gets away better ...
    assert [o.roll for o in plan.orders(None, None)] == [35, 35]  # ... but only a bit
    assert [o.ceiling for o in plan.orders(0.1, None)] == [35, 35]  # car 1 waits for car 2
    left, right = plan.orders(0.2, 0.1)
    assert (left.place, right.place) == (-1, 1)
    assert left.ceiling is right.ceiling is None
    assert plan.events == ["Go!"]
    assert plan.battle._front == 2


def test_who_is_far_enough_in_front_after_the_start_stays_there():
    plan = Plan()
    plan.battle._front = 2
    plan.orders(1.2, 0.5)
    assert plan.battle._front == 1


def chasing(**options):
    plan = Plan(**options)
    plan.battle._front = 1
    plan.orders(0.2, 0.1)
    plan.orders(1.5, 0.8)
    assert plan.battle.phase == "chase"
    return plan


def test_car_in_front_waits_and_the_one_behind_keeps_its_distance():
    plan = chasing()
    near = plan.orders(3, 2.4)
    far = plan.orders(5, 4.1)
    assert near[0].place is near[1].place is None  # both on the racing line
    assert far[0].pace < near[0].pace < near[1].pace
    assert near[1].ceiling < far[1].ceiling
    assert near[1].ceiling == pytest.approx(60, abs=10)  # about as fast as the car in front


def test_nobody_waits_in_the_last_lap_or_without_ease():
    plan = chasing()
    plan.battle._rest = 999
    plan.battle._cars[1].total += 9 * 14
    plan.battle._cars[2].total += 9 * 14
    first, second = plan.orders(3, 2)
    assert first.pace == second.pace
    plan = chasing()
    plan.battle._ease, plan.battle._rest = 0, 999
    first, second = plan.orders(3, 2)
    assert first.pace == second.pace


def test_faster_car_holds_back():
    plan = chasing()
    _, rear = plan.orders(3, 2.6)
    front, _ = plan.orders(3.1, 2.7)
    plan.learned = {1: 90, 2: 60}
    slower, same = plan.orders(3.2, 2.8)
    assert slower.pace == pytest.approx(front.pace * 60 / 90)
    assert same.pace == rear.pace


def test_attack_on_the_inside_of_a_long_curve():
    plan = chasing()
    plan.always(1)
    plan.battle._rest = 0
    plan.orders(2.6, 1.8)  # the four right curves begin at 4, but car 2 is not close enough yet
    assert plan.battle.phase == "chase"
    plan.orders(2.7, 2.1)
    assert plan.battle.phase == "overtake"
    first, second = plan.orders(2.9, 2.4)
    assert (first.place, second.place) == (-1, 1)
    assert first.pace < second.pace  # gives way
    assert first.curve_speed > 0.8 * second.curve_speed  # but not much
    plan.orders(5, 5.2)
    assert plan.battle.overtakes == 0  # not clear yet
    plan.orders(5.5, 6.5)
    assert (plan.battle.phase, plan.battle.overtakes) == ("chase", 1)
    assert plan.events[-1] == "Car 2 has overtaken car 1 on the inside"


def test_attack_around_the_outside():
    plan = chasing()
    plan.always(1)
    plan.battle._rest = 0
    inside = plan.orders(2.6, 2.1)[0].pace
    plan = chasing()
    plan.always(0)
    plan.battle._rest = 0
    first, second = plan.orders(2.6, 2.1)
    assert (first.place, second.place) == (1, -1)
    assert first.pace < inside  # the attacker has the longer way, so this takes more
    assert plan.battle.attack() == "Car 2 attacks around the outside"


def test_attack_on_the_straight():
    plan = chasing()
    plan.orders(8, 7.3)
    plan.orders(8.6, 8.0)
    plan.battle._rest = 0
    plan.battle._turns = [0 if piece < 11 else turn for piece, turn in enumerate(TURNS)]
    first, second = plan.orders(8.7, 8.1)  # the long curve at 11 is still too far away
    assert plan.battle.attack() == "Car 2 attacks on the straight"
    assert (first.place, second.place) == (-1, 1)  # inside of the curve behind the straight


def test_overtaken_car_can_strike_back_at_once():
    for chance, rest in ((0, [1.0]), (1, None)):
        plan = chasing()
        plan.always(chance)
        plan.battle._rest = 0
        plan.orders(2.6, 2.1)
        plan.orders(5.5, 6.5)
        assert plan.battle.overtakes == 1
        if rest:
            assert plan.battle._rest == 1.0
            plan.orders(7.1, 7.6)
            plan.orders(8.5, 9.1)
            assert plan.battle.attack().startswith("Car 1 attacks")
        else:
            assert 1.0 < plan.battle._rest <= 4.0


@pytest.mark.parametrize("turns", [[0, 1, 0, 1, 1, -1], [0, 1], [0, 0, 0], [0, 1, 1, 1, 1, 1, 1]])
def test_every_track_has_a_place_to_attack(turns):
    battle = Battle((1, 2), turns, 5, 0.08, 120, 20)
    assert any(battle._next_move(place / 10)[0] for place in range(len(turns) * 10))


def test_attack_that_does_not_work_ends():
    plan = chasing()
    plan.battle._rest = 0
    plan.orders(2.6, 2.1)
    for step in range(1, 40):
        plan.orders(2.6 + step / 2, 2.3 + step / 2)  # car 2 never gets past
    first, second = plan.orders(23, 22.8)
    assert second.pace < first.pace  # falls back
    plan.orders(24, 23)
    assert (plan.battle.phase, plan.battle.overtakes) == ("chase", 0)


def test_both_go_slowly_while_one_does_not_know_its_place():
    plan = chasing()
    assert [order.ceiling for order in plan.orders(3, None)] == [20, 20]


def test_winner_and_the_end():
    plan = chasing()
    for step in range(3, 142):
        orders = plan.orders(step, step - 1)
        if step < 140:
            assert orders[0].stop is None and plan.battle.winner is None
    assert plan.battle.winner == 1
    assert orders[0].stop == "Car 1 wins the battle after 10 laps"  # when both have crossed the line


# ---- Steering test ----


def test_steering_test_measures_the_way_to_the_side(tmp_path, monkeypatch):
    arena = Arena(tmp_path, monkeypatch)
    arena.learn(80)
    session = arena.cars[0]
    (session.store.folder / "steering.json").unlink()
    arena.telemetry()
    asyncio.run(arena.garage._start_steering_test(session))
    arena.run(150, [session])
    steering = load_steering(session.store.folder)
    assert "Steering test done" in session.controller.stop_reason
    really = steering.steer / STEER_TO_THE_EDGE[steering.assist] * EDGE * 100
    assert steering.offset == pytest.approx(really, abs=0.5)  # cm
    assert steering.assist == ASSIST_HIGH
    assert arena.garage.snapshot()["cars"][0]["side"] == steering.offset


@pytest.mark.parametrize(("medium", "works"), [(75, True), (2000, False)])
def test_steering_test_with_strong_lane_keeping(tmp_path, monkeypatch, medium, works):
    monkeypatch.setitem(STEER_TO_THE_EDGE, ASSIST_HIGH, 2000)
    monkeypatch.setitem(STEER_TO_THE_EDGE, ASSIST_MEDIUM, medium)
    arena = Arena(tmp_path, monkeypatch)
    arena.learn(80)
    session = arena.cars[0]
    (session.store.folder / "steering.json").unlink()
    arena.telemetry()
    asyncio.run(arena.garage._start_steering_test(session))
    arena.run(400, [session])
    steering = load_steering(session.store.folder)
    if works:
        assert steering.assist == ASSIST_MEDIUM
    else:
        assert steering is None
        assert "too little to overtake" in session.controller.stop_reason


def test_car_that_leaves_the_track_in_the_steering_test(tmp_path, monkeypatch):
    arena = Arena(tmp_path, monkeypatch)
    arena.learn(80)
    session = arena.cars[0]
    (session.store.folder / "steering.json").unlink()
    speeds = [s.speed for s in session.store.last_used().sections]
    arena.telemetry()
    asyncio.run(arena.garage._start_steering_test(session))
    arena.run(15, [session])
    session.sim_car.off_track = True
    arena.run(5, [session])
    assert not arena.garage.driving
    assert "run the test again" in arena.garage.message
    assert load_steering(session.store.folder) is None
    assert [s.speed for s in session.store.last_used().sections] == speeds


def test_damaged_steering_file_counts_as_not_tested(tmp_path):
    for text in ("", "{}", '{"steer": 500, "assist": 34, "offset": 3}', '{"steer": 50, "assist": 98, "offset": 3}'):
        (tmp_path / "steering.json").write_text(text, encoding="utf-8")
        assert load_steering(tmp_path) is None


def test_line_of_the_dashboard_stays_for_the_speeds(arena):
    arena.telemetry()
    asyncio.run(arena.garage._start_battle())
    controller = arena.cars[0].controller
    assert controller.line == LineChoice()  # speeds
    assert controller.shown_line.name == "racing line"  # way through the curves


def test_slow_in_curves_while_side_by_side(arena):
    """Our real car left the track at the side with 56 to 70, but not with 45 to 55."""
    for session in arena.cars:  # as after a long training
        track = session.store.last_used()
        for section in track.sections:
            section.speed = section.clean = 70
        session.store.save(track)
    fastest = {"side": 0, "line": 0}
    look = arena._look

    def measure(*cars):
        look(*cars)
        for car in cars:
            if car.piece.turn:
                where = "side" if abs(car.place) > 0.45 else "line"
                fastest[where] = max(fastest[where], car.speed * 100)

    arena._look = measure
    arena.telemetry()
    asyncio.run(arena.garage._start_battle())
    arena.run(200)
    assert arena.garage.battle.overtakes >= 2
    assert fastest["side"] < SIDE_SPEED * 1.25
    assert fastest["line"] > SIDE_SPEED * 1.25


@pytest.mark.parametrize("pieces", [2.2, 5.2, 12.2])
def test_start_anywhere_on_the_track(arena, pieces):
    arena.telemetry()
    for session in arena.cars:
        car = session.sim_car

        def put_beside(place, car=car):
            car.put_back()
            car.distance, car.place = pieces * 0.36, place

        car.put_beside = put_beside
    asyncio.run(arena.garage._start_battle())
    arena.run(200)
    assert "after 6 laps" in arena.garage.battle.result
    assert arena.garage.battle.overtakes >= 2


def test_battle_uses_a_line_that_the_car_has_really_driven(arena):
    arena.telemetry()
    arena.garage.set_line("late apex", 40)
    asyncio.run(arena.garage._start_battle())
    controller = arena.cars[0].controller
    assert controller.line == LineChoice()
    assert any("no complete lap with late apex" in event for event in controller.events)
    arena.garage.stop("stop button")
    arena.garage._drive_normally(arena.cars[0])
    assert controller.line == LineChoice("late apex", 40)


def test_cars_stay_on_their_sides_if_the_race_ends_side_by_side():
    plan = Plan(laps=1)
    plan.orders(0.2, 0.1)
    assert plan.battle.phase == "overtake"
    first, second = [orders for orders in (plan.orders(6, 5.9), plan.orders(12, 11.9), plan.orders(14.1, 14))][-1]
    assert plan.battle.phase == "finished"
    assert {first.place, second.place} == {-1, 1}


def test_same_steering_on_the_line_as_in_the_training(arena):
    arena.telemetry()
    asyncio.run(arena.garage._start_battle())
    arena.garage.battle.phase = "chase"
    session = arena.cars[0]
    orders = session.controller.orders()
    assert (orders.place, orders.strength, orders.assist) == (None, None, ASSIST_HIGH)


def test_the_whole_way_with_the_simulated_cars_of_the_dashboard(tmp_path, monkeypatch):
    """Training, steering test and battle, with the track that they really get there."""
    arena = Arena(tmp_path, monkeypatch, track=REAL_TRACK)
    arena.learn()
    for session in arena.cars:
        (session.store.folder / "steering.json").unlink()
        arena.telemetry()
        asyncio.run(arena.garage._start_steering_test(session))
        arena.run(200, [session])
        assert load_steering(session.store.folder), session.controller.stop_reason
        session.sim_car.put_back()
    arena.garage.selected = {session.car.id for session in arena.cars}
    assert "after 6 laps" in arena.battle().result
    assert arena.garage.battle.overtakes >= 4


def test_attack_only_from_right_behind():
    """Nobody overtakes from far away: first close up, then make the move."""
    for gap, closest in ((16, 23.2), (30, 37.2)):
        plan = chasing(gap=gap)
        plan.battle._rest = 0
        plan.battle._next_move = lambda place: (INSIDE, 1)
        plan.orders(2.6, 2.6 - (closest + 1) / 36)
        assert plan.battle.phase == "chase"
        plan.orders(2.7, 2.7 - (closest - 1) / 36)
        assert plan.battle.phase == "overtake"


def test_back_to_the_line_without_full_speed():
    """Our real cars left the track when they accelerated and steered back at the same time."""
    plan = chasing()
    plan.battle._since = plan.now + 0.9  # the move has just ended
    assert all(order.curve_speed for order in plan.orders(3, 2.5))
    assert not any(order.curve_speed for order in plan.orders(3.5, 3))


def test_exit_on_the_racing_line_lowers_the_speed_there(arena):
    """Our real car left the track in the same curve in two battles, always with throttle 95."""
    arena.telemetry()
    asyncio.run(arena.garage._start_battle())
    arena.garage.battle._rest = 999  # no attacks, so both are on the racing line
    session = arena.cars[0]
    while not (session.controller._on_line and session.sim_car.piece_number % 14 == 6):
        arena.run(0.05)
    before = [(s.speed, s.limit) for s in session.store.last_used().sections]
    session.sim_car.off_track = True
    arena.run(5)
    after = [(s.speed, s.limit) for s in session.store.last_used().sections]
    assert after != before
    assert all(new[0] <= old[0] for new, old in zip(after, before))


def test_exit_at_the_side_says_nothing_about_the_racing_line(arena):
    arena.telemetry()
    asyncio.run(arena.garage._start_battle())
    session = arena.cars[0]
    while arena.garage.battle.phase != "overtake":
        arena.run(0.05)
    before = [(s.speed, s.limit) for s in session.store.last_used().sections]
    session.sim_car.off_track = True
    arena.run(5)
    assert [(s.speed, s.limit) for s in session.store.last_used().sections] == before


def test_steering_stays_at_the_side_when_the_speed_jumps(arena):
    """On the real car it swung back and forth, because the measured speed is not exact."""
    arena.telemetry()
    asyncio.run(arena.garage._start_battle())
    session = arena.cars[0]
    controller = session.controller
    arena.garage.battle._overtake = lambda *cars: None  # this move never ends
    while not (arena.garage.battle.phase == "overtake" and abs(controller.steer) == 80):
        arena.run(0.05)
    controller.driver.racer.too_fast_for_the_side = lambda: True
    controller.next_command()
    assert abs(controller.steer) == 80


def test_start_at_the_line_needs_two_tiles_only(arena):
    arena.telemetry()
    asyncio.run(arena.garage._start_battle())
    while arena.garage.battle.phase == "start":
        arena.run(0.05)
    assert all(session.sim_car.distance < 3 * 0.36 for session in arena.cars)


def test_gap_in_the_settings():
    assert Settings().battle_gap == 16
    with pytest.raises(ValueError, match="battle_gap"):
        Settings(battle_gap=5)
