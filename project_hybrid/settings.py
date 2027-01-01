"""Load config/settings.toml and config/training.toml."""

import tomllib
from dataclasses import dataclass, fields, replace
from pathlib import Path

from project_hybrid.protocol import MAX_THROTTLE

CONFIG_FOLDER = Path(__file__).parent.parent / "config"
DEFAULT_PATH = CONFIG_FOLDER / "settings.toml"
TRAINING_PATH = CONFIG_FOLDER / "training.toml"
DEFAULT_TRAINING = "normal"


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
    acceleration: int = 100
    braking: int = 120
    straight_step: int = 2
    curve_step: int = 1
    step_back: int = 3
    min_gap_seconds: float = 1.5  # between two cars on the same track
    battle_laps: int = 10
    battle_ease: int = 8  # percent
    battle_rest: float = 4.0  # pieces of track
    battle_gap: int = 16  # cm, from the middle of one car to the middle of the other
    port: int = 8000

    def __post_init__(self):
        for field in fields(self):
            value = getattr(self, field.name)
            allowed = int if field.type is int else (int, float)
            lowest = 0 if field.name == "battle_ease" else 1e-9
            if isinstance(value, bool) or not isinstance(value, allowed) or not value >= lowest:
                raise ValueError(f"{field.name} must be a positive number, not {value!r}")
        if self.battle_ease > 30:
            raise ValueError("battle_ease must be at most 30")
        if self.battle_gap < 12:
            raise ValueError("battle_gap must be at least 12, or the cars touch")
        if self.throttle_cap > MAX_THROTTLE:
            raise ValueError(f"throttle_cap must be at most {MAX_THROTTLE}")
        if not self.learn_throttle <= self.learn_throttle_max <= self.throttle_cap:
            raise ValueError("learn_throttle <= learn_throttle_max <= throttle_cap must be true")


def load_settings(path: Path = DEFAULT_PATH) -> Settings:
    with open(path, "rb") as file:
        values = tomllib.load(file)
    for old in ("brake_share", "response_seconds"):  # from older versions, not needed any more
        values.pop(old, None)
    unknown = values.keys() - {field.name for field in fields(Settings)}
    if unknown:
        raise ValueError(f"{path}: unknown setting {', '.join(sorted(unknown))}")
    try:
        return Settings(**values)
    except ValueError as error:
        raise ValueError(f"{path}: {error}") from None


@dataclass(frozen=True)
class Training:
    """How fast the car learns: changes some of the settings."""

    learn_extra: int = 0
    step_factor: int = 1

    def __post_init__(self):
        for field in fields(self):
            value = getattr(self, field.name)
            if type(value) is not int or value < 0:
                raise ValueError(f"{field.name} must be a whole number, 0 or more, not {value!r}")
        if self.step_factor < 1:
            raise ValueError("step_factor must be at least 1")

    def apply(self, settings: Settings) -> Settings:
        cap = settings.throttle_cap
        return replace(
            settings,
            learn_throttle=min(settings.learn_throttle + self.learn_extra, cap),
            learn_throttle_max=min(settings.learn_throttle_max + self.learn_extra, cap),
            straight_step=settings.straight_step * self.step_factor,
            curve_step=settings.curve_step * self.step_factor,
        )


def load_training(path: Path = TRAINING_PATH) -> dict[str, Training]:
    """The training modes by name, in the order of the file."""
    with open(path, "rb") as file:
        modes = tomllib.load(file)
    if DEFAULT_TRAINING not in modes:
        raise ValueError(f"{path}: the mode [{DEFAULT_TRAINING}] is missing")
    try:
        return {name: Training(**values) for name, values in modes.items()}
    except (TypeError, ValueError) as error:
        raise ValueError(f"{path}: {error}") from None
