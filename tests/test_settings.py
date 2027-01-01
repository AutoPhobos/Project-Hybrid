import pytest

from project_hybrid.settings import Settings, Training, load_settings, load_training


def test_shipped_config_matches_the_defaults():
    assert load_settings() == Settings()
    assert Settings().throttle_cap == 40


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("throttle_cap = 128", "at most 127"),
        ("throttle_cap = 0", "positive"),
        ("throttle_cap = 20.5", "positive number"),
        ("throttle_cap = true", "positive number"),
        ("no_tile_seconds = nan", "positive"),
        ("learn_throttle = 50", "learn_throttle_max"),
        ("throtle_cap = 40", "unknown setting throtle_cap"),
    ],
)
def test_mistakes_are_explained(tmp_path, text, message):
    path = tmp_path / "settings.toml"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        load_settings(path)


def test_old_config_file_still_works(tmp_path):
    path = tmp_path / "settings.toml"
    path.write_text("brake_share = 0.4\nresponse_seconds = 0.25\nthrottle_cap = 50", encoding="utf-8")
    assert load_settings(path).throttle_cap == 50


def test_training_modes():
    modes = load_training()
    assert list(modes) == ["careful", "normal", "fast"]
    assert modes["careful"].apply(Settings()) == Settings()
    fast = modes["fast"].apply(Settings())
    assert (fast.learn_throttle, fast.straight_step, fast.curve_step) == (28, 8, 4)
    assert fast.throttle_cap == 40


def test_training_never_goes_above_the_cap():
    settings = Settings(throttle_cap=25, learn_throttle=20, learn_throttle_max=24)
    fast = Training(learn_extra=30).apply(settings)
    assert fast.learn_throttle == fast.learn_throttle_max == 25


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("[fast]\nstep_factor = 4", "normal"),
        ("[normal]\nstep_factor = 0", "at least 1"),
        ("[normal]\nlearn_extra = -1", "0 or more"),
        ("[normal]\nspeed = 1", "speed"),
    ],
)
def test_training_mistakes_are_explained(tmp_path, text, message):
    path = tmp_path / "training.toml"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        load_training(path)
