import pytest

from project_hybrid import protocol
from project_hybrid.protocol import SEND_INTERVAL_S, build_command, crc8, parse_notification, stop_command
from project_hybrid.simcar import LEFT, SPEED_UNIT, START, STRAIGHT, SimCar


def drive(car, command, seconds):
    """Send the command at the normal rate. Returns the decoded notifications."""
    telemetry = []
    for _ in range(round(seconds / SEND_INTERVAL_S)):
        car.receive(command)
        telemetry += [parse_notification(data) for data in car.step(SEND_INTERVAL_S)]
    return telemetry


def tile_changes(telemetry):
    changes = []
    for item in telemetry:
        if not changes or changes[-1] != item.tile:
            changes.append(item.tile)
    return changes


def test_zero_throttle_stands_still_but_sends_telemetry():
    car = SimCar()
    telemetry = drive(car, build_command(), 1.8)
    assert car.distance == 0
    assert len(telemetry) == 36  # one every 0.05 s
    assert [item.counter for item in telemetry] == list(range(1, 37))
    assert {item.tile for item in telemetry} == {0x01}


def test_very_short_time_steps_add_up():
    car = SimCar()
    notifications = [data for _ in range(1000) for data in car.step(0.001)]
    assert len(notifications) == 20


def test_lap_reports_tiles_in_order_and_merges_identical_neighbours():
    car = SimCar()
    changes = tile_changes(drive(car, build_command(throttle=25), 17))
    assert car.laps == 1
    # Nine pieces, but only five readings per lap.
    assert changes[:6] == [0x01, 0x02, 0x03, 0x02, 0x05, 0x01]


def test_stop_command_stops_the_car():
    car = SimCar()
    drive(car, build_command(throttle=25), 2)
    assert car.speed > 0.2
    drive(car, stop_command(), 2)
    assert car.speed == pytest.approx(0, abs=0.001)


def test_silence_does_not_stop_the_car_by_default():
    car = SimCar()
    drive(car, build_command(throttle=25), 2)
    car.step(5)
    assert car.speed > 0.2


def test_command_timeout_can_be_simulated():
    car = SimCar(command_timeout=0.5)
    drive(car, build_command(throttle=25), 2)
    car.step(3)
    assert car.speed == pytest.approx(0, abs=0.001)


def test_too_fast_in_a_curve_leaves_the_track():
    car = SimCar(track=(START, STRAIGHT, STRAIGHT, LEFT))
    drive(car, build_command(throttle=50), 0.5)
    telemetry = drive(car, build_command(throttle=80), 3)
    assert car.off_track
    assert car.piece == LEFT
    assert car.speed == 0
    assert telemetry[-1].tile is None

    car.put_back()
    assert not car.off_track
    assert car.piece == START


def test_throttle_below_the_limit_is_full_forward():
    # build_command() cannot make this frame. The simulated car must still punish it.
    body = bytearray(build_command()[:19])
    body[6] = (protocol.THROTTLE_NEUTRAL - 96) & 0xFF
    car = SimCar(track=(STRAIGHT,))
    telemetry = drive(car, bytes(body) + bytes([crc8(body)]), 0.1)
    assert telemetry[-1].speed > 50


def test_reverse_drives_backwards():
    car = SimCar()
    drive(car, build_command(throttle=-20), 1)
    assert car.distance < 0
    assert car.piece == car.track[-1]


def test_no_tiles_in_free_mode():
    telemetry = drive(SimCar(), build_command(flags=protocol.FREE_MODE), 0.5)
    assert {item.tile for item in telemetry} == {None}


@pytest.mark.parametrize("position", [0, 6, 19])
def test_damaged_frame_is_ignored(position):
    frame = bytearray(build_command(throttle=25))
    frame[position] ^= 0x01
    car = SimCar()
    car.receive(bytes(frame))
    car.step(1)
    assert car.distance == 0
    assert car.rejected_frames == 1


def test_reports_the_speed_like_the_real_car():
    """About the same number as the throttle, and about 36 units of distance per piece."""
    car = SimCar(track=(STRAIGHT,))
    assert drive(car, build_command(throttle=58), 1)[-1].speed == pytest.approx(58, abs=1)
    assert STRAIGHT.length / SPEED_UNIT == pytest.approx(36, abs=2)


@pytest.mark.parametrize(("before", "after", "slides"), [(37, 88, False), (24, 102, True), (34, 118, True)])
def test_a_throttle_jump_makes_the_car_slide_like_the_real_one(before, after, slides):
    """These three jumps are from the log of our car."""
    car = SimCar(track=(STRAIGHT,))
    drive(car, build_command(throttle=before), 2)
    drive(car, build_command(throttle=after), 0.3)
    assert car.off_track == slides
