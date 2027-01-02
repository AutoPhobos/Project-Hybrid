"""The dashboard server. It listens on 127.0.0.1 only, so nobody else can reach the cars."""

import asyncio
import contextlib
import mimetypes
from pathlib import Path

import uvicorn
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.staticfiles import StaticFiles

from project_hybrid.garage import Garage

HOST = "127.0.0.1"
WEB_FOLDER = Path(__file__).parent / "web"
UPDATE_SECONDS = 0.1

# Windows lets other programs change these types, and then the browser refuses the scripts.
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("text/css", ".css")
mimetypes.add_type("application/json", ".json")
mimetypes.add_type("image/webp", ".webp")


class FreshFiles(StaticFiles):
    """Makes the browser ask for changed files, so an update of the app shows at once."""

    def file_response(self, *args, **kwargs):
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"
        return response


def create_app(garage: Garage, port: int) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    allowed_origins = {f"http://{HOST}:{port}", f"http://localhost:{port}"}

    def handle(message: dict) -> None:
        car = str(message.get("car"))
        match message.get("action"):
            case "stop":
                garage.stop("stop button")
            case "start":
                garage.begin_start()
            case "connect":
                garage.begin_connect()
            case "find":
                garage.begin_find()
            case "disconnect":
                garage.begin_disconnect()
            case "source":
                garage.use_simulation(message.get("simulated") is True)
            case "select":
                garage.select(car, message.get("selected") is True)
            case "training":
                garage.set_training(message.get("mode"))
            case "throttle_cap":
                garage.set_throttle_cap(message.get("value"))
            case "line":
                garage.set_line(message.get("name"), message.get("steer"))
            case "mode":
                garage.set_mode(message.get("mode"), message.get("laps"))
            case "steering_test":
                garage.begin_steering_test(car)
            case "track_changed":
                garage.track_changed()
            case "reset_speeds":
                garage.reset_speeds(car)

    @app.websocket("/ws")
    async def dashboard(websocket: WebSocket):
        # Without this check, any website open in the browser could drive the car.
        origin = websocket.headers.get("origin")
        if origin is not None and origin not in allowed_origins:
            await websocket.close(code=1008)
            return
        await websocket.accept()

        async def send_updates():
            while True:
                await websocket.send_json(garage.snapshot())
                await asyncio.sleep(UPDATE_SECONDS)

        updates = asyncio.create_task(send_updates())
        try:
            while True:
                handle(await websocket.receive_json())
        except WebSocketDisconnect:
            pass
        finally:
            # First thing, whatever the reason: page closed, reloaded, or an error above.
            garage.stop("dashboard closed")
            updates.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await updates

    app.mount("/", FreshFiles(directory=WEB_FOLDER, html=True))
    return app


class CarServer(uvicorn.Server):
    """A web server that stops the cars first when it shuts down (Ctrl+C)."""

    def __init__(self, garage: Garage, port: int):
        config = uvicorn.Config(
            create_app(garage, port),
            host=HOST,
            port=port,
            log_level="warning",
            timeout_graceful_shutdown=2,
        )
        super().__init__(config)
        self._garage = garage

    async def shutdown(self, sockets=None):
        await self._garage.disconnect("app closed")
        await super().shutdown(sockets)
