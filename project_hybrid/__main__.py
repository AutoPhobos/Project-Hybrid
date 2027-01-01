"""Start the app: python -m project_hybrid"""

import argparse
import importlib.metadata
import socket
import sys
import threading
import webbrowser
from pathlib import Path

from project_hybrid.server import HOST, CarServer
from project_hybrid.session import Session
from project_hybrid.settings import load_settings, load_training
from project_hybrid.tiles import load_tiles

PROJECT_FOLDER = Path(__file__).parent.parent


def main() -> None:
    parser = argparse.ArgumentParser(prog="project_hybrid")
    parser.add_argument("--port", type=int, help="port of the dashboard")
    parser.add_argument("--no-browser", action="store_true", help="do not open the browser")
    parser.add_argument("--data-folder", type=Path, default=PROJECT_FOLDER, help="where logs go")
    parser.add_argument("--check", action="store_true", help="only check the installation, then exit")
    args = parser.parse_args()

    try:
        settings = load_settings()
        tiles = load_tiles()
        load_training()
    except (OSError, ValueError) as error:  # also broken TOML
        sys.exit(f"Problem in the config: {error}")

    if args.check:
        print(f"Python {sys.version.split()[0]}, bleak {importlib.metadata.version('bleak')}: ready.")
        return

    port = args.port or settings.port
    url = f"http://{HOST}:{port}"
    with socket.socket() as probe:
        if probe.connect_ex((HOST, port)) == 0:
            sys.exit(f"Port {port} is in use. Is the app already running? Try {url}")

    server = CarServer(Session(settings, tiles, args.data_folder), port)
    finished = threading.Event()
    if sys.platform == "win32":
        _stop_car_when_window_closes(server, finished)
    print(f"Dashboard: {url}")
    print("Keep this window open. Ctrl+C stops the car and quits.", flush=True)
    if not args.no_browser:
        threading.Timer(1, webbrowser.open, [url]).start()
    try:
        server.run()
    except KeyboardInterrupt:
        pass  # uvicorn has already stopped the car and shut down
    finally:
        finished.set()


def _stop_car_when_window_closes(server: CarServer, finished: threading.Event) -> None:
    """Closing the console window kills Python. Windows gives us about 5 seconds first."""
    import ctypes

    window_events = {2, 5, 6}  # close, log off, shut down

    @ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_uint)
    def handler(event):
        if event not in window_events:
            return 0
        server.should_exit = True
        finished.wait(4)
        return 1

    ctypes.windll.kernel32.SetConsoleCtrlHandler(handler, 1)
    server.console_handler = handler  # keep a reference, or Python deletes it


if __name__ == "__main__":
    main()
