import json
from pathlib import Path

import pytest

from project_hybrid import protocol
from project_hybrid.protocol import build_command, crc8, parse_notification, stop_command

GOLDEN = json.loads((Path(__file__).parent / "data" / "golden_frames.json").read_text("utf-8"))

# Idle packet of the official app, captured by the community (from HybridX test.mjs).
CAPTURED_IDLE = bytes.fromhex("af 00 00 00 00 00 df 00 80 00 60 00 01 00 82 04 00 00 00 33")


def test_frames_match_protocol_js():
    assert len(GOLDEN["frames"]) > 1000
    for throttle, steer, assist, flags, expected in GOLDEN["frames"]:
        frame = build_command(throttle, steer, assist, flags)
        assert frame.hex() == expected, f"{throttle=} {steer=} {assist=:#x} {flags=:#x}"


def test_frame_matches_official_app_capture():
    frame = build_command(assist=0x60, flags=protocol.FREE_MODE | protocol.HEADLIGHTS)
    assert frame == CAPTURED_IDLE


@pytest.mark.parametrize(("flags", "crc"), [(0x80, 0xA4), (0x82, 0x33), (0x83, 0xE0)])
def test_crc_matches_captures(flags, crc):
    body = bytearray(CAPTURED_IDLE[:19])
    body[14] = flags
    assert crc8(body) == crc


def test_default_command_does_not_move_the_car():
    assert build_command()[6] == protocol.THROTTLE_NEUTRAL


@pytest.mark.parametrize("throttle", [-65, -95, -96, -128, -1000])
def test_reverse_never_wraps_into_forward(throttle):
    assert build_command(throttle=throttle)[6] == 0x9F  # 0xDF - 64


@pytest.mark.parametrize("bad", [float("nan"), 12.5, "40", None])
def test_only_whole_numbers_become_throttle_or_steer(bad):
    with pytest.raises(TypeError):
        build_command(throttle=bad)
    with pytest.raises(TypeError):
        build_command(steer=bad)


def test_stop_command():
    frame = stop_command()
    assert frame[6] == protocol.THROTTLE_NEUTRAL
    assert frame[7] == frame[9] == 0
    assert frame[14] & protocol.BRAKE_LIGHT


def test_parse_real_notification():
    # Captured from a real car (from HybridX test.mjs).
    data = bytes.fromhex("af 01 9c 00 00 00 00 00 00 1b 92 a0 04 00 df 00 00 00 47")
    telemetry = parse_notification(data)
    assert telemetry.counter == 0x1B
    assert telemetry.battery_raw == 0x92
    assert telemetry.tile == 0x04
    assert telemetry.raw == data


@pytest.mark.parametrize("code", [0xFF, 0x00])
def test_parse_no_tile(code):
    data = bytearray(20)
    data[12] = code
    assert parse_notification(data).tile is None


def test_parse_motion():
    data = bytearray(19)
    data[1], data[3], data[16] = 20, 0xF5, 58
    telemetry = parse_notification(data)
    assert (telemetry.speed, telemetry.braking, telemetry.sideways) == (58, 20, -11)
    assert parse_notification(data[:14]).speed is None


def test_parse_rejects_short_notification():
    with pytest.raises(ValueError, match="too short"):
        parse_notification(bytes(12))


@pytest.mark.parametrize(("raw", "percent"), [(0, 0), (138, 0), (155, 100), (255, 100)])
def test_battery_percent_like_protocol_js(raw, percent):
    assert protocol.battery_percent(raw) == percent
