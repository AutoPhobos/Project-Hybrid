"""The dashboard server. It listens on 127.0.0.1 only, so nobody else can reach the car."""

import asyncio
import contextlib
from pathlib import Path

import uvicorn
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.staticfiles import StaticFiles

from project_hybrid.session import Session

HOST = "127.0.0.1"
WEB_FOLDER = Path(__file__).parent / "web"
UPDATE_SECONDS = 0.1


class FreshFiles(StaticFiles):
    """Makes the browser ask for changed files, so an update of the app shows at once."""

    def file_response(self, *args, **kwargs):
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"
        return response


def create_app(session: Session, port: int) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    allowed_origins = {f"http://{HOST}:{port}", f"http://localhost:{port}"}

    def handle(message: dict) -> None:
        simulated = message.get("simulated") is True
        match message.get("action"):
            case "stop":
                session.stop("stop button")
            case "start":
                session.begin_start(simulated)
            case "connect":
                session.begin_connect(simulated)
            case "training":
                session.set_training(message.get("mode"))
            case "track_changed":
                session.controller.track_changed()
            case "reset_speeds":
                session.controller.reset_speeds()
            case "disconnect":
                session.begin_disconnect()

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
                await websocket.send_json(session.snapshot())
                await asyncio.sleep(UPDATE_SECONDS)

        updates = asyncio.create_task(send_updates())
        try:
            while True:
                handle(await websocket.receive_json())
        except WebSocketDisconnect:
            pass
        finally:
            # First thing, whatever the reason: page closed, reloaded, or an error above.
            session.stop("dashboard closed")
            updates.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await updates

    app.mount("/", FreshFiles(directory=WEB_FOLDER, html=True))
    return app


class CarServer(uvicorn.Server):
    """A web server that stops the car first when it shuts down (Ctrl+C)."""

    def __init__(self, session: Session, port: int):
        config = uvicorn.Config(
            create_app(session, port),
            host=HOST,
            port=port,
            log_level="warning",
            timeout_graceful_shutdown=2,
        )
        super().__init__(config)
        self._session = session

    async def shutdown(self, sockets=None):
        await self._session.disconnect("app closed")
        await super().shutdown(sockets)
