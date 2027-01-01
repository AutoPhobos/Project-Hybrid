"""Write everything the car sends to a file in logs/, one JSON object per line.

The files contain no Bluetooth address. They still stay out of git (.gitignore).
"""

import json
import time
from datetime import datetime
from pathlib import Path


class Recorder:
    def __init__(self, folder: Path, label: str):
        folder.mkdir(parents=True, exist_ok=True)
        self.path = folder / f"{datetime.now():%Y-%m-%d_%H-%M-%S}_{label}.jsonl"
        self._file = open(self.path, "a", encoding="utf-8", buffering=1)  # 1 = write every line at once
        self._start = time.monotonic()

    def packet(self, data: bytes, throttle: int, steer: int = 0) -> None:
        """One raw notification, with the throttle and steering the car was getting at that moment."""
        self._write({"raw": data.hex(" "), "throttle": throttle, "steer": steer})

    def event(self, text: str) -> None:
        self._write({"event": text})

    def close(self) -> None:
        self._file.close()

    def _write(self, entry: dict):
        seconds = round(time.monotonic() - self._start, 3)
        self._file.write(json.dumps({"t": seconds} | entry) + "\n")
