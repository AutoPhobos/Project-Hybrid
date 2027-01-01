"""Load config/settings.toml."""

import tomllib
from dataclasses import dataclass, fields
from pathlib import Path

from project_hybrid.protocol import MAX_THROTTLE

DEFAULT_PATH = Path(__file__).parent.parent / "config" / "settings.toml"


@dataclass(frozen=True)
class Settings:
    """All settings with their defaults. The config file explains each one."""

    throttle_cap: int = 40
    no_telemetry_seconds: float = 1.0
    no_tile_seconds: float = 3.0
    stuck_seconds: float = 10.0
    stop_frames: int = 10
    learn_throttle: int = 20
    learn_throttle_max: int = 30
    race_straight_extra: int = 6
    brake_share: float = 0.4
    straight_step: int = 2
    curve_step: int = 1
    step_back: int = 3
    port: int = 8000

    def __post_init__(self):
        for field in fields(self):
            value = getattr(self, field.name)
            allowed = int if field.type is int else (int, float)
            if isinstance(value, bool) or not isinstance(value, allowed) or not value > 0:
                raise ValueError(f"{field.name} must be a positive number, not {value!r}")
        if self.throttle_cap > MAX_THROTTLE:
            raise ValueError(f"throttle_cap must be at most {MAX_THROTTLE}")
        if self.brake_share >= 1:
            raise ValueError("brake_share must be below 1")
        if not self.learn_throttle <= self.learn_throttle_max <= self.throttle_cap:
            raise ValueError("learn_throttle <= learn_throttle_max <= throttle_cap must be true")


def load_settings(path: Path = DEFAULT_PATH) -> Settings:
    with open(path, "rb") as file:
        values = tomllib.load(file)
    unknown = values.keys() - {field.name for field in fields(Settings)}
    if unknown:
        raise ValueError(f"{path}: unknown setting {', '.join(sorted(unknown))}")
    try:
        return Settings(**values)
    except ValueError as error:
        raise ValueError(f"{path}: {error}") from None
