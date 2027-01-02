import asyncio
import json
import os
import re
import signal
import socket
import subprocess
import sys
import time

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from websockets.sync.client import connect

from project_hybrid.connection import Car, SimLink
from project_hybrid.garage import Garage
from project_hybrid.server import WEB_FOLDER, create_app
from project_hybrid.settings import Settings
from project_hybrid.tiles import load_tiles
from project_hybrid.trackmap import Lap, TrackMap, TrackStore

PORT = 8000


@pytest.fixture
def garage(tmp_path):
    return Garage(Settings(stop_frames=2), load_tiles(), tmp_path)


@pytest.fixture
def client(garage):
    with TestClient(create_app(garage, PORT)) as client:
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


def test_every_file_of_the_page_is_served_with_a_type_the_browser_accepts(client):
    types = {".js": "text/javascript", ".css": "text/css", ".json": "application/json", ".webp": "image/webp", ".html": "text/html", ".txt": "text/plain"}
    for path in (path for path in WEB_FOLDER.rglob("*") if path.is_file()):
        response = client.get("/" + path.relative_to(WEB_FOLDER).as_posix())
        assert response.status_code == 200
        assert response.headers["content-type"].startswith(types[path.suffix]), path


def test_scripts_only_use_files_that_come_with_the_app():
    """The dashboard has to work without internet, at the track."""
    used = re.compile(r"""(?:from |import\(|src=|href=)['"]([^'"]+)['"]|load\('([^']+)'\)|image\('([^']+)'\)""")
    for path in [*WEB_FOLDER.glob("*.js"), *WEB_FOLDER.glob("*.html")]:
        for file, *model in used.findall(path.read_text(encoding="utf-8")):
            if file != "data:,":
                assert (WEB_FOLDER / (file or f"model/{''.join(model)}")).is_file(), (path.name, file or model)


def simulate(socket):
    """Choose the simulation. Returns functions to send an action and to wait for a state."""

    def send(action, **more):
        socket.send_json({"action": action, **more})

    def wait(condition):
        return wait_for(socket.receive_json, condition)

    send("source", simulated=True)
    state = wait(lambda s: s["simulated"])
    assert [car["selected"] for car in state["cars"]] == [True, False, False]
    return send, wait


def test_connect_listen_and_disconnect(client, tmp_path):
    with client.websocket_connect("/ws") as socket:
        send, wait = simulate(socket)
        send("connect")
        car = wait(lambda s: s["cars"][0]["tile"])["cars"][0]
        assert (car["connection"], car["throttle"]) == ("connected", 0)
        send("disconnect")
        wait(lambda s: s["cars"][0]["connection"] == "disconnected" and not s["busy"])
    (log,) = (tmp_path / "logs").glob("*.jsonl")
    assert '"raw"' in log.read_text("utf-8")


def test_start_button_connects_and_drives_and_stop_button_stops(client):
    with client.websocket_connect("/ws") as socket:
        send, wait = simulate(socket)
        send("start")
        state = wait(lambda s: s["cars"][0]["throttle"] > 0)
        assert state["driving"]
        assert state["cars"][1]["connection"] == "disconnected"
        send("source", simulated=False)  # never change to real cars by mistake
        assert wait(lambda s: s["message"])["simulated"]
        send("stop")
        state = wait(lambda s: not s["driving"])
        assert state["cars"][0]["throttle"] == 0


def save_demo_track(folder):
    lap = Lap((1, 2, 3, 2, 5), (1.0, 2.0, 2.0, 3.0, 1.5))
    TrackStore(folder, "sim1", slowest=20).save(TrackMap.from_laps(lap, lap, learn_throttle=24))


def test_several_cars_start_and_stop_together(client, tmp_path):
    with client.websocket_connect("/ws") as socket:
        send, wait = simulate(socket)
        for car in ("sim2", "sim3"):
            send("select", car=car, selected=True)
        send("start")  # nobody knows the track yet
        state = wait(lambda s: s["message"] and "learn it alone" in s["message"])
        assert not state["driving"]
        save_demo_track(tmp_path / "tracks" / "simulated")
        send("start")
        wait(lambda s: all(car["throttle"] > 0 for car in s["cars"]))
        send("stop")
        state = wait(lambda s: not s["driving"])
        assert [car["throttle"] for car in state["cars"]] == [0, 0, 0]
    assert len(list((tmp_path / "logs").glob("*.jsonl"))) == 3


def test_start_without_a_ticked_car_explains_what_to_do(client):
    with client.websocket_connect("/ws") as socket:
        send, wait = simulate(socket)
        send("select", car="sim1", selected=False)
        send("start")
        assert "Tick the cars" in wait(lambda s: s["message"])["message"]


def test_simulated_and_real_tracks_have_separate_folders(garage, tmp_path):
    garage._add(Car("abc", "HYBRID", "A1"))
    assert garage.sessions["abc"].controller.store.folder == tmp_path / "tracks" / "real" / "abc"
    garage.use_simulation(True)
    assert garage.sessions["sim1"].controller.store.folder == tmp_path / "tracks" / "simulated" / "sim1"


def test_stop_while_connecting_cancels_the_start(client, garage, monkeypatch):
    async def slow_open(self, on_data, on_closed):
        await asyncio.sleep(0.5)

    monkeypatch.setattr(SimLink, "open", slow_open)
    with client.websocket_connect("/ws") as socket:
        send, wait = simulate(socket)
        send("start")
        wait(lambda s: s["cars"][0]["connection"] == "connecting")
        send("stop")
        state = wait(lambda s: not s["busy"])
        assert state["cars"][0]["connection"] == "disconnected"
        time.sleep(0.6)
        assert not garage.driving


def test_closing_the_dashboard_stops_the_cars(client, garage):
    with client.websocket_connect("/ws") as socket:
        send, wait = simulate(socket)
        send("start")
        wait(lambda s: s["driving"])
    assert not garage.driving
    assert garage.sessions["sim1"].controller.events[-1] == "Stopped: dashboard closed"


def test_nonsense_from_the_dashboard_stops_the_cars(client, garage):
    with pytest.raises(Exception), client.websocket_connect("/ws") as socket:  # noqa: B017, PT011
        send, wait = simulate(socket)
        send("start")
        wait(lambda s: s["driving"])
        socket.send_text("not json")
        while True:
            socket.receive_json()
    assert not garage.driving


def test_other_websites_cannot_control_the_car(client):
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/ws", headers={"origin": "http://evil.example"}) as socket:
            socket.receive_json()
    with client.websocket_connect("/ws", headers={"origin": f"http://127.0.0.1:{PORT}"}) as socket:
        assert socket.receive_json()["cars"] == []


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
            dashboard.send(json.dumps({"action": "source", "simulated": True}))
            dashboard.send(json.dumps({"action": "start"}))
            wait_for(lambda: json.loads(dashboard.recv(5)), lambda s: s["driving"])
            os.kill(process.pid, signal.CTRL_BREAK_EVENT if sys.platform == "win32" else signal.SIGINT)
            process.wait(10)
    finally:
        process.kill()
    (log,) = (tmp_path / "logs").glob("*.jsonl")
    events = [json.loads(line).get("event") for line in log.read_text("utf-8").splitlines()]
    events = [event for event in events if event]
    assert "Stopped: app closed" in events
    assert events[-1] == "Disconnected"
