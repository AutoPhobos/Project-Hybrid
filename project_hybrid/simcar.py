"""A simulated car on a simulated track, so everything can run without hardware.

It speaks the real protocol: it takes command frames and returns notifications.
It has no clock of its own. The caller moves time forward with step(), so tests
are fast and always give the same result.

Top speed, piece length, acceleration and the reported values come from the log of one
real car. How fast a curve can be driven is invented. Where the real car's behaviour is
unknown, the simulation takes the worst case. Passing a test here says nothing about the
real car.
"""

import math
from dataclasses import dataclass, replace

from project_hybrid import protocol

TOP_SPEED = 1.27  # m/s at throttle 127: the real car reports about its throttle as its speed
SPEED_UNIT = 0.01  # m/s; what the car reports
WHEEL_TIME = 0.04  # s; the wheels follow the throttle almost at once ...
# ... but the car itself can't be faster than the grip of the tyres allows:
ACCELERATION = 1.4  # m/s2
BRAKING = 2.2  # m/s2
# With wheels so much faster than the car (m/s), it slides off. The real car did at 0.65 and more.
MAX_SPIN = 0.55
# Steering while the lane keeping pulls the car back to the middle (all invented): the steering
# value that would push the car to the edge of its lane, for each assist level.
# With the strongest level, 40 hardly moved the real car, so the values are high.
STEER_TO_THE_EDGE = {0x22: 150, 0x42: 75, 0x52: 30, 0x62: 5}
EDGE = 0.06  # m from the middle; further out and the car leaves the track
# At the side of the track, the car leaves it at a lower speed. Steering 80 (about 3 cm) went wrong
# on the real car at 55 to 70, while it took the same curves at 90 in the middle. A rough fit.
SIDE_LOSS = 1.4  # share of the speed, at the edge (for smaller places: times place squared)
SIDEWAYS_TIME = 0.35  # s; how slowly the car moves across the lane
TIME_STEP = 0.005  # s; the simulation advances in steps of this size


@dataclass(frozen=True)
class Piece:
    """One piece of track."""

    tile: int
    length: float  # m
    max_speed: float = math.inf  # m/s; faster than this and the car leaves the track
    turn: int = 0  # -1 for a left curve, 1 for a right curve


START = Piece(0x01, 0.35)
STRAIGHT = Piece(0x02, 0.35)
LEFT = Piece(0x03, 0.35, max_speed=0.56, turn=-1)
HAIRPIN_LEFT = Piece(0x05, 0.50, max_speed=0.35, turn=-1)
RADIUS = 0.34  # m, of all curves, in the middle of the track

RIGHT = Piece(0x04, 0.35, max_speed=0.56, turn=1)

# Identical pieces in a row are there on purpose: this car reports
# them as one long tile, which is what the real car may do too.
DEMO_TRACK = (START, STRAIGHT, STRAIGHT, LEFT, LEFT, STRAIGHT, STRAIGHT, STRAIGHT, HAIRPIN_LEFT)

# The layout of our own real track. Unlike the one above, its ends really meet. Our car has taken
# its curves cleanly at up to about 0.95 m/s.
_R, _L = replace(RIGHT, max_speed=0.95), replace(LEFT, max_speed=0.95)
REAL_TRACK = (START, _R, _L, STRAIGHT, *[_R] * 4, _L, STRAIGHT, STRAIGHT, *[_R] * 3)


class SimCar:
    def __init__(
        self,
        track: tuple[Piece, ...] = DEMO_TRACK,
        command_timeout: float | None = None,
        notify_interval: float = 0.05,
        top_speed: float = TOP_SPEED,
        start: float = 0.0,
    ):
        """
        command_timeout: seconds without a command until the car stops by itself.
            None = it never does. Unknown on the real car, so the worst case is the default.
        notify_interval: seconds between two notifications (invented).
        top_speed: m/s at throttle 127.
        start: where the car stands at first, in m from the beginning of start/finish.
        """
        self.track = track
        self.track_length = sum(piece.length for piece in track)
        self.command_timeout = command_timeout
        self.notify_interval = notify_interval
        self.top_speed = top_speed

        self.speed = 0.0  # m/s, negative = backwards
        self.wheel_speed = 0.0  # m/s; different when the wheels spin or slide
        self.start = start
        # m along the middle of the track, from the beginning of the start/finish piece in the first lap
        self.distance = start
        self.pieces = 0  # counts the pieces of track, like the real car
        self.place = 0.0  # across the lane: -1 is the left edge, 1 the right edge
        self.off_track = False
        self.battery_raw = 155
        self.rejected_frames = 0

        self._throttle = 0
        self._steer_byte = 0
        self._assist = protocol.ASSIST_HIGH
        self._track_mode = False
        self._counter = 0
        self._since_command = 0.0
        self._since_notify = 0.0
        self._pending_time = 0.0  # time passed to step() that is shorter than TIME_STEP

    @property
    def laps(self) -> int:
        return math.floor(self.distance / self.track_length)

    @property
    def piece(self) -> Piece:
        """The piece the car is on."""
        return self.track[self.piece_number]

    @property
    def piece_number(self) -> int:
        position = self.distance % self.track_length
        for number, piece in enumerate(self.track):
            if position < piece.length:
                return number
            position -= piece.length
        return len(self.track) - 1  # only reached through floating point rounding

    def receive(self, frame: bytes) -> None:
        """Take one command frame, as if it had arrived over Bluetooth."""
        if (
            len(frame) != protocol.FRAME_LENGTH
            or frame[0] != protocol.FRAME_HEADER
            or frame[19] != protocol.crc8(frame[:19])
        ):
            self.rejected_frames += 1
            return
        self._throttle = _decode_throttle(frame[6])
        self._steer_byte = frame[7]
        self._assist = frame[10]
        self._track_mode = bool(frame[14] & protocol.TRACK_MODE)
        self._since_command = 0.0

    def step(self, seconds: float) -> list[bytes]:
        """Move time forward. Returns the notifications the car sent meanwhile."""
        notifications = []
        self._pending_time += seconds
        while self._pending_time >= TIME_STEP - 1e-9:
            self._pending_time -= TIME_STEP
            self._move()
            self._since_notify += TIME_STEP
            if self._since_notify >= self.notify_interval - 1e-9:
                self._since_notify = 0.0
                notifications.append(self._notification())
        return notifications

    def put_back(self) -> None:
        """Put the car back where it stood at first, as you would by hand."""
        self.distance = self.start
        self.speed = self.wheel_speed = 0.0
        self.place = 0.0
        self.off_track = False

    def put_beside(self, place: float, before_line: float = 0.15) -> None:
        """Put the car just before start/finish, on one side of the track, for a battle."""
        self.put_back()
        self.distance = -before_line
        self.place = place

    def _move(self) -> None:
        self._since_command += TIME_STEP
        if self.command_timeout is not None and self._since_command > self.command_timeout:
            self._throttle = 0
        target = self._throttle / protocol.MAX_THROTTLE * self.top_speed
        self.wheel_speed += (target - self.wheel_speed) * TIME_STEP / WHEEL_TIME
        if self.off_track:
            return  # but the wheels keep turning

        spin = self.wheel_speed - self.speed
        slower = spin * self.speed < 0
        grip = (BRAKING if slower else ACCELERATION) * TIME_STEP
        self.speed += max(-grip, min(grip, spin))
        # From a standstill, the real car was only tried with a small throttle.
        slides = spin > MAX_SPIN and self.speed > 0.15
        # On the inside of a curve the way is shorter, so the car gets further.
        before = self.piece_number
        self.distance += self.speed * TIME_STEP / (1 - self.track[before].turn * self.place * EDGE / RADIUS)
        if self.piece_number != before:
            self.pieces += 1
        # A place at the side is never better here. So the simulation can show that a line gets
        # steered, but not that it is faster.
        steer = (self._steer_byte + 128) % 256 - 128
        wanted = steer / STEER_TO_THE_EDGE.get(self._assist, 5)
        if self.speed > 0.05:
            self.place += (wanted - self.place) * TIME_STEP / SIDEWAYS_TIME
        highest = self.piece.max_speed * max(0.3, 1 - SIDE_LOSS * self.place**2)
        if abs(self.speed) > highest or abs(self.place) > 1 or slides:
            self.off_track = True
            self.speed = 0.0

    def _notification(self) -> bytes:
        self._counter = (self._counter + 1) & 0xFF
        # Start from a notification captured from a real car (see HybridX test.mjs)
        # and change only the bytes we understand.
        data = bytearray.fromhex("af 01 00 00 00 00 00 00 00 00 00 a0 ff 00 df 00 00 00 47")
        data[2] = 0x9C  # gravity: -1 g
        sideways = self.piece.turn * self.speed**2 / RADIUS / 9.81 * 100
        data[3] = round(max(-127, min(127, -sideways))) % 256
        data[9] = self._counter
        data[10] = self.battery_raw
        data[11] = self.pieces % 256
        data[16] = min(255, round(abs(self.wheel_speed) / SPEED_UNIT))
        if self._track_mode:
            data[12] = protocol.OFF_TRACK_TILE if self.off_track else self.piece.tile
        return bytes(data)


def _decode_throttle(byte: int) -> int:
    """Byte 6 back to a throttle value, including the dangerous wrap-around."""
    throttle = (byte - protocol.THROTTLE_NEUTRAL + 128) % 256 - 128
    if throttle < protocol.MIN_THROTTLE:
        return protocol.MAX_THROTTLE  # worst case: too much reverse is full forward
    return throttle
