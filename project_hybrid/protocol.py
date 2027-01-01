"""The Carrera HYBRID Bluetooth protocol: build command frames, read notifications.

Pure functions only: no Bluetooth, no timers, no files. That makes them easy to test.

Ported from protocol.js in HybridX (https://github.com/l4ci/HybridX),
Copyright (c) 2026 Volker Otto, MIT License. See THIRD_PARTY_NOTICES.md.
"""

from dataclasses import dataclass
from operator import index

DEVICE_NAME_PREFIX = "HYBRID"
SERVICE_UUID = "6e400001-b5a3-f393-e0a9-e50e24dcca9e"  # Nordic UART service
WRITE_UUID = "6e400002-b5a3-f393-e0a9-e50e24dcca9e"  # app -> car
NOTIFY_UUID = "6e400003-b5a3-f393-e0a9-e50e24dcca9e"  # car -> app

SEND_INTERVAL_S = 0.045  # the car expects a steady stream of frames

# Flags (byte 14). Combine them with |, for example TRACK_MODE | HEADLIGHTS.
BRAKE_LIGHT = 0x01
HEADLIGHTS = 0x02
BLINKER = 0x04
TRACK_MODE = 0x20  # read the track codes and keep the lane
FREE_MODE = 0x80  # drive without a track

# Driving assist (byte 10)
ASSIST_HIGH = 0x22  # strongest lane keeping
ASSIST_MEDIUM = 0x42
ASSIST_LOW = 0x52
ASSIST_OFF = 0x62

# Hard limits of the protocol, not driving settings.
# Reverse below -64 is not safe: far enough down, the byte wraps into full FORWARD.
MIN_THROTTLE = -64
MAX_THROTTLE = 127
MAX_STEER = 127

FRAME_LENGTH = 20
FRAME_HEADER = 0xAF
THROTTLE_NEUTRAL = 0xDF

NO_TILE = 0xFF  # nothing read yet
OFF_TRACK_TILE = 0x00  # the car reads no track any more; seen whenever our car had left it

# Raw battery values for empty and full. An estimate from HybridX, not measured by us.
BATTERY_EMPTY = 138
BATTERY_FULL = 155


def crc8(data: bytes) -> int:
    """Checksum of a frame: polynomial 0x31, start value 0xFF."""
    crc = 0xFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            if crc & 0x80:
                crc = ((crc << 1) ^ 0x31) & 0xFF
            else:
                crc = (crc << 1) & 0xFF
    return crc


def _clamp(value: int, low: int, high: int) -> int:
    # index() raises TypeError for anything but a whole number. A NaN from a
    # calculation mistake must never turn into a throttle byte.
    return max(low, min(high, index(value)))


def build_command(
    throttle: int = 0,
    steer: int = 0,
    assist: int = ASSIST_HIGH,
    flags: int = TRACK_MODE | HEADLIGHTS,
) -> bytes:
    """Build one 20-byte command frame.

    throttle: -64 (reverse) to 127 (full forward); 0 is stop. Clamped.
    steer: -127 (left) to 127 (right). Clamped.
    """
    throttle = _clamp(throttle, MIN_THROTTLE, MAX_THROTTLE)
    steer_byte = _clamp(steer, -MAX_STEER, MAX_STEER) & 0xFF  # two's complement: -1 -> 0xFF

    body = bytes(
        [
            FRAME_HEADER, 0, 0, 0, 0, 0,
            (THROTTLE_NEUTRAL + throttle) & 0xFF,  # byte 6
            steer_byte,  # byte 7
            0x80,
            steer_byte,  # byte 9
            assist,  # byte 10
            0x00, 0x01, 0x00,
            flags,  # byte 14
            0x04, 0x00, 0x00, 0x00,
        ]
    )  # fmt: skip
    return body + bytes([crc8(body)])


def stop_command() -> bytes:
    """Zero throttle, wheels straight, brake light on.

    Send it several times to stop the car: a single frame can get lost.
    """
    return build_command(throttle=0, steer=0, flags=TRACK_MODE | HEADLIGHTS | BRAKE_LIGHT)


def battery_percent(raw: int) -> int:
    """Rough estimate, see BATTERY_EMPTY."""
    share = (raw - BATTERY_EMPTY) / (BATTERY_FULL - BATTERY_EMPTY)
    return round(100 * max(0.0, min(1.0, share)))


@dataclass(frozen=True)
class Telemetry:
    """The notification fields we understand, plus all raw bytes for the log."""

    counter: int  # goes up by one with every notification
    battery_raw: int  # unknown scale
    tile: int | None  # track tile code, None = no tile
    raw: bytes
    # Found in the logs of our own cars. All of them are None if the notification is too short.
    speed: int | None = None  # of the wheels, in the same unit as the throttle: about 0.01 m/s
    braking: int | None = None  # in 0.01 g, negative when it accelerates
    sideways: int | None = None  # in 0.01 g, negative in right curves, positive in left curves
    # Goes up by one with every piece of track, also between two identical ones. 0 comes after 255.
    pieces: int | None = None


def parse_notification(data: bytes) -> Telemetry:
    """Decode one notification from the car.

    The full length is not checked: the only real capture we have is 19 bytes, and
    the meaning of its last byte is unknown.
    """
    if len(data) < 13:
        raise ValueError(f"notification too short: {len(data)} bytes ({data.hex(' ')})")
    complete = len(data) >= 18
    return Telemetry(
        counter=data[9],
        battery_raw=data[10],
        tile=None if data[12] in (NO_TILE, OFF_TRACK_TILE) else data[12],
        raw=bytes(data),
        speed=data[16] if complete else None,
        braking=_signed(data[1]) if complete else None,
        sideways=_signed(data[3]) if complete else None,
        pieces=data[11] if complete else None,
    )


def _signed(byte: int) -> int:
    return (byte + 128) % 256 - 128
