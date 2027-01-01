import pytest

from project_hybrid.settings import Settings, load_settings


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
