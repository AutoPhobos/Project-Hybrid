import asyncio
import json
import os
import signal
import socket
import subprocess
import sys
import time

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from websockets.sync.client import connect

from project_hybrid.connection import SimLink
from project_hybrid.server import create_app
from project_hybrid.session import Session
from project_hybrid.settings import Settings
from project_hybrid.tiles import load_tiles

PORT = 8000


@pytest.fixture
def session(tmp_path):
    return Session(Settings(stop_frames=2), load_tiles(), tmp_path)


@pytest.fixture
def client(session):
    with TestClient(create_app(session, PORT)) as client:
        yield client


def wait_for(receive, condition, seconds=5):
    """Read dashboard updates until one fits."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        state = receive()
        if condition(state):
            return state
    raise AssertionError(f"timeout, last state: {state}")


def test_page_is_served_and_never_from_an_old_cache(client):
    response = client.get("/")
    assert "Project Hybrid" in response.text
    assert response.headers["cache-control"] == "no-cache"


def test_connect_listen_and_disconnect(client, tmp_path):
    with client.websocket_connect("/ws") as socket:
        socket.send_json({"action": "connect", "simulated": True})
        state = wait_for(socket.receive_json, lambda s: s["tile"])
        assert state["connection"] == "connected"
        assert state["simulated"]
        assert state["throttle"] == 0
        socket.send_json({"action": "disconnect"})
        wait_for(socket.receive_json, lambda s: s["connection"] == "disconnected" and not s["busy"])
    (log,) = (tmp_path / "logs").glob("*.jsonl")
    assert '"raw"' in log.read_text("utf-8")


def test_start_button_connects_and_drives_and_stop_button_stops(client):
    with client.websocket_connect("/ws") as socket:
        socket.send_json({"action": "start", "simulated": True})
        state = wait_for(socket.receive_json, lambda s: s["throttle"] > 0)
        assert state["driving"]
        # The other car needs a disconnect first. Trying it must not go unnoticed.
        socket.send_json({"action": "stop"})
        wait_for(socket.receive_json, lambda s: not s["driving"] and s["throttle"] == 0)
        socket.send_json({"action": "start", "simulated": False})
        state = wait_for(socket.receive_json, lambda s: "disconnect first" in s["events"][-1])
        assert not state["driving"]


def test_simulated_tracks_stay_away_from_the_real_car(client, session, tmp_path):
    assert session.controller.store.folder == tmp_path / "tracks" / "real"
    with client.websocket_connect("/ws") as socket:
        socket.send_json({"action": "connect", "simulated": True})
        wait_for(socket.receive_json, lambda s: s["connection"] == "connected")
        assert session.controller.store.folder == tmp_path / "tracks" / "simulated"


def test_stop_while_connecting_cancels_the_start(client, session, monkeypatch):
    async def slow_open(self, on_data, on_closed):
        await asyncio.sleep(0.5)

    monkeypatch.setattr(SimLink, "open", slow_open)
    with client.websocket_connect("/ws") as socket:
        socket.send_json({"action": "start", "simulated": True})
        wait_for(socket.receive_json, lambda s: s["connection"] == "connecting")
        socket.send_json({"action": "stop"})
        state = wait_for(socket.receive_json, lambda s: not s["busy"])
        assert state["connection"] == "disconnected"
        time.sleep(0.6)
        assert not session.controller.driving


def test_closing_the_dashboard_stops_the_car(client, session):
    with client.websocket_connect("/ws") as socket:
        socket.send_json({"action": "start", "simulated": True})
        wait_for(socket.receive_json, lambda s: s["driving"])
    assert not session.controller.driving
    assert session.snapshot()["events"][-1] == "Stopped: dashboard closed"


def test_nonsense_from_the_dashboard_stops_the_car(client, session):
    with pytest.raises(Exception), client.websocket_connect("/ws") as socket:  # noqa: B017, PT011
        socket.send_text("not json")
        while True:
            socket.receive_json()
    assert session.snapshot()["events"][-1] == "Stopped: dashboard closed"


def test_other_websites_cannot_control_the_car(client):
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/ws", headers={"origin": "http://evil.example"}) as socket:
            socket.receive_json()
    with client.websocket_connect("/ws", headers={"origin": f"http://127.0.0.1:{PORT}"}) as socket:
        assert socket.receive_json()["connection"] == "disconnected"


def start_app(tmp_path):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    command = [sys.executable, "-m", "project_hybrid", "--no-browser"]
    command += ["--port", str(port), "--data-folder", str(tmp_path)]
    flags = subprocess.CREATE_NEW_PROCESS_GROUP if sys.platform == "win32" else 0
    process = subprocess.Popen(command, creationflags=flags)
    for _ in range(100):
        with socket.socket() as probe:
            if probe.connect_ex(("127.0.0.1", port)) == 0:
                return process, f"ws://127.0.0.1:{port}/ws"
        time.sleep(0.1)
    process.kill()
    raise AssertionError("the app did not start")


def test_ctrl_c_stops_the_car_and_ends_the_app(tmp_path):
    process, url = start_app(tmp_path)
    try:
        with connect(url) as dashboard:
            dashboard.send(json.dumps({"action": "connect", "simulated": True}))
            wait_for(lambda: json.loads(dashboard.recv(5)), lambda s: s["connection"] == "connected")
            os.kill(process.pid, signal.CTRL_BREAK_EVENT if sys.platform == "win32" else signal.SIGINT)
            process.wait(10)
    finally:
        process.kill()
    (log,) = (tmp_path / "logs").glob("*.jsonl")
    events = [json.loads(line).get("event") for line in log.read_text("utf-8").splitlines()]
    events = [event for event in events if event]
    assert "Stopped: app closed" in events
    assert events[-1] == "Disconnected"
