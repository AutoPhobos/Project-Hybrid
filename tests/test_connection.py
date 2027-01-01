import asyncio

import pytest

from project_hybrid import connection
from project_hybrid.connection import BleLink, CarConnection, CarNotFound
from project_hybrid.protocol import build_command, stop_command

DRIVE = build_command(throttle=20)


class FakeLink:
    name = "fake"

    def __init__(self):
        self.sent = []
        self.opened = 0
        self.closed = 0
        self.fail_opens = 0
        self.fail_writes = 0

    async def open(self, on_data, on_closed):
        self.opened += 1
        if self.fail_opens:
            self.fail_opens -= 1
            raise OSError("not in range")
        self.drop = on_closed

    async def write(self, frame):
        if self.fail_writes:
            self.fail_writes -= 1
            raise OSError("write failed")
        self.sent.append(frame)

    async def close(self):
        self.closed += 1


def make(link, **changes):
    options = {
        "next_command": lambda: DRIVE,
        "on_data": lambda data: None,
        "on_lost": lambda: None,
        "on_write_error": lambda error: None,
        "stop_frames": 5,
    }
    return CarConnection(link, **(options | changes))


def test_sends_about_every_45_ms_and_stops_the_car_before_closing():
    async def run():
        link = FakeLink()
        car = make(link)
        await car.connect()
        await asyncio.sleep(0.5)
        assert 8 <= len(link.sent) <= 13
        assert set(link.sent) == {DRIVE}
        await car.disconnect()
        assert link.sent[-5:] == [stop_command()] * 5
        assert (car.state, link.closed) == ("disconnected", 1)

    asyncio.run(run())


def test_reconnects_after_a_drop(monkeypatch):
    monkeypatch.setattr(connection, "RECONNECT_DELAYS", (0.01,))

    async def run():
        link, lost = FakeLink(), []
        car = make(link, on_lost=lambda: lost.append(car.state))
        await car.connect()
        link.fail_opens = 2
        link.drop()
        link.drop()  # a second report of the same drop changes nothing
        assert lost == ["reconnecting"]
        await asyncio.sleep(0.2)
        assert (car.state, link.opened) == ("connected", 4)
        before = len(link.sent)
        await asyncio.sleep(0.1)
        assert len(link.sent) > before
        await car.disconnect()

    asyncio.run(run())


def test_drop_while_disconnecting_does_not_reconnect(monkeypatch):
    monkeypatch.setattr(connection, "RECONNECT_DELAYS", (0.01,))

    async def run():
        link = FakeLink()
        car = make(link)
        await car.connect()
        closing = asyncio.create_task(car.disconnect())
        await asyncio.sleep(0.05)
        link.drop()
        await closing
        await asyncio.sleep(0.05)
        assert (car.state, link.opened) == ("disconnected", 1)

    asyncio.run(run())


def test_write_error_is_reported_and_sending_goes_on():
    async def run():
        link, errors = FakeLink(), []
        link.fail_writes = 1
        car = make(link, on_write_error=errors.append)
        await car.connect()
        await asyncio.sleep(0.2)
        assert len(errors) == 1
        assert link.sent
        await car.disconnect()

    asyncio.run(run())


def test_failed_connect_can_be_tried_again():
    async def run():
        link = FakeLink()
        link.fail_opens = 1
        car = make(link)
        with pytest.raises(OSError):
            await car.connect()
        assert car.state == "disconnected"
        await car.connect()
        await car.disconnect()

    asyncio.run(run())


class FakeBleak:
    """Stands in for bleak's scanner and client, to test BleLink without Bluetooth."""

    def __init__(self, names):
        self.names = names
        self.log = []

    def install(self, monkeypatch):
        fake = self

        class Scanner:
            @staticmethod
            async def find_device_by_filter(is_car, timeout):
                for name in fake.names:
                    device = type("Device", (), {"name": name})()
                    if is_car(device, type("Advertisement", (), {"local_name": name})()):
                        return device

        class Client:
            def __init__(self, device, disconnected_callback):
                fake.device = device

            async def connect(self):
                fake.log.append("connect")

            async def start_notify(self, uuid, callback):
                fake.log.append(("notify", uuid))
                callback(None, bytearray(b"\x01\x02"))

            async def write_gatt_char(self, uuid, data, response):
                fake.log.append(("write", uuid, data, response))

            async def disconnect(self):
                fake.log.append("disconnect")

        monkeypatch.setattr(connection, "BleakScanner", Scanner)
        monkeypatch.setattr(connection, "BleakClient", Client)


def test_ble_link_uses_the_right_car_and_characteristics(monkeypatch):
    bleak = FakeBleak([None, "Headphones", "HYBRID-A"])
    bleak.install(monkeypatch)

    async def run():
        link, received = BleLink(), []
        await link.open(received.append, lambda: None)
        await link.write(DRIVE)
        await link.close()
        assert link.name == "HYBRID-A"
        assert received == [b"\x01\x02"]
        assert bleak.log == [
            "connect",
            ("notify", "6e400003-b5a3-f393-e0a9-e50e24dcca9e"),
            ("write", "6e400002-b5a3-f393-e0a9-e50e24dcca9e", DRIVE, False),
            "disconnect",
        ]
        # After a drop it must not take another car.
        bleak.names = ["HYBRID-B"]
        with pytest.raises(CarNotFound):
            await link.open(received.append, lambda: None)

    asyncio.run(run())
