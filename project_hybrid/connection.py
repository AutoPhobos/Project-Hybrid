"""The connection to a car: a real one over Bluetooth, or the simulated one.

A "link" moves bytes (BleLink or SimLink). CarConnection uses a link to send a
command every 45 ms, and it reconnects when the link drops. It knows nothing
about driving: it asks next_command() what to send.
"""

import asyncio
import hashlib
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from bleak import BleakClient, BleakScanner

from project_hybrid import protocol
from project_hybrid.simcar import SimCar

FIND_SECONDS = 4  # s; the whole time is used, because there may be another car
SCAN_SECONDS = 10  # s; at most, when looking for one particular car
WRITE_TIMEOUT = 0.5
NOT_FOUND = (
    "No car found. Switch the car on, close the Carrera app on your phone and check that Bluetooth is on."
)
RECONNECT_DELAYS = (0.5, 1, 2, 4)  # s; the last one repeats


class CarNotFound(Exception):
    pass


@dataclass(frozen=True)
class Car:
    id: str  # names the folder with its speeds; contains no Bluetooth address
    name: str
    address: str | None  # None = simulated


async def find_cars() -> list[Car]:
    """All cars that are switched on and not connected to anything."""
    found = await BleakScanner.discover(timeout=FIND_SECONDS, return_adv=True)
    cars = []
    for device, advertisement in found.values():
        name = advertisement.local_name or device.name or ""
        if name.startswith(protocol.DEVICE_NAME_PREFIX):
            car_id = hashlib.sha256(device.address.upper().encode()).hexdigest()[:8]
            cars.append(Car(car_id, name, device.address))
    if not cars:
        raise CarNotFound(NOT_FOUND)
    return sorted(cars, key=lambda car: (car.name, car.id))


class Link(Protocol):
    async def open(self, on_data: Callable[[bytes], None], on_closed: Callable[[], None]) -> None: ...
    async def write(self, frame: bytes) -> None: ...
    async def close(self) -> None: ...


class BleLink:
    """A real car."""

    def __init__(self, address: str):
        self._address = address
        self._client: BleakClient | None = None

    async def open(self, on_data, on_closed):
        device = await BleakScanner.find_device_by_address(self._address, timeout=SCAN_SECONDS)
        if device is None:
            raise CarNotFound(NOT_FOUND)
        client = BleakClient(device, disconnected_callback=lambda _: on_closed())
        try:
            await client.connect()
            await client.start_notify(protocol.NOTIFY_UUID, lambda _, data: on_data(bytes(data)))
        except BaseException:
            await client.disconnect()
            raise
        self._client = client

    async def write(self, frame):
        await self._client.write_gatt_char(protocol.WRITE_UUID, frame, response=False)

    async def close(self):
        if self._client:
            await self._client.disconnect()
            self._client = None


class SimLink:
    """The simulated car, running in real time."""

    def __init__(self, car: SimCar):
        self.car = car
        self._task: asyncio.Task | None = None

    async def open(self, on_data, on_closed):
        self._task = asyncio.create_task(self._run(on_data))

    async def _run(self, on_data):
        loop = asyncio.get_running_loop()
        last = loop.time()
        while True:
            await asyncio.sleep(0.02)
            now = loop.time()
            for data in self.car.step(min(now - last, 0.5)):
                on_data(data)
            last = now

    async def write(self, frame):
        self.car.receive(frame)

    async def close(self):
        if self._task:
            self._task.cancel()
            self._task = None


class CarConnection:
    """Keeps one car connected and supplied with commands.

    state: "disconnected", "connecting", "connected", "reconnecting" or "disconnecting"
    next_command() must always return a frame and never raise.
    on_lost() is called at once when the link drops, before reconnecting starts.
    """

    def __init__(
        self,
        link: Link,
        next_command: Callable[[], bytes],
        on_data: Callable[[bytes], None],
        on_lost: Callable[[], None],
        on_write_error: Callable[[Exception], None],
        stop_frames: int,
    ):
        self.link = link
        self.state = "disconnected"
        self._next_command = next_command
        self._on_data = on_data
        self._on_lost = on_lost
        self._on_write_error = on_write_error
        self._stop_frames = stop_frames
        self._attempt = 0  # number of the current open(); callbacks of older ones are ignored
        self._dropped = False
        self._sender: asyncio.Task | None = None
        self._reconnector: asyncio.Task | None = None

    async def connect(self) -> None:
        if self.state != "disconnected":
            return
        self.state = "connecting"
        try:
            await self._open()
        except BaseException:  # also when the user cancels
            self.state = "disconnected"
            raise

    async def disconnect(self) -> None:
        """Stop the car, then close the link."""
        self.state = "disconnecting"  # from here on, a dropped link is not a surprise
        if self._reconnector:
            self._reconnector.cancel()
            await asyncio.gather(self._reconnector, return_exceptions=True)
            self._reconnector = None
        if self._sender:
            self._sender.cancel()
            await asyncio.gather(self._sender, return_exceptions=True)
            self._sender = None
            for _ in range(self._stop_frames):
                await self._write(protocol.stop_command())
                await asyncio.sleep(protocol.SEND_INTERVAL_S)
        self._attempt += 1
        self.state = "disconnected"
        await self.link.close()

    async def _open(self):
        self._attempt += 1
        attempt = self._attempt
        self._dropped = False
        await self.link.open(self._on_data, lambda: self._closed(attempt))
        if self._dropped:
            raise ConnectionError("The car closed the connection.")
        self.state = "connected"
        self._sender = asyncio.create_task(self._send_loop())

    def _closed(self, attempt: int):
        if attempt != self._attempt:
            return
        self._dropped = True
        if self.state != "connected":
            return
        self.state = "reconnecting"
        self._sender.cancel()
        self._sender = None
        self._on_lost()
        # Get back quickly: a car that is still rolling needs its stop command.
        self._reconnector = asyncio.create_task(self._reconnect())

    async def _reconnect(self):
        tries = 0
        while True:
            await asyncio.sleep(RECONNECT_DELAYS[min(tries, len(RECONNECT_DELAYS) - 1)])
            tries += 1
            try:
                await self._open()
                return
            except Exception:
                continue  # the car may be out of range for a while

    async def _send_loop(self):
        loop = asyncio.get_running_loop()
        due = loop.time()
        while True:
            await self._write(self._next_command())
            due = max(due + protocol.SEND_INTERVAL_S, loop.time())
            await asyncio.sleep(due - loop.time())

    async def _write(self, frame: bytes):
        try:
            async with asyncio.timeout(WRITE_TIMEOUT):
                await self.link.write(frame)
        except Exception as error:
            self._on_write_error(error)
