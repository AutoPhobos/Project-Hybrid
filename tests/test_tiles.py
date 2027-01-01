import pytest

from project_hybrid.tiles import TileType, describe_tile, load_tiles


def write(tmp_path, text):
    path = tmp_path / "tiles.toml"
    path.write_text(text, encoding="utf-8")
    return path


def test_shipped_config_loads_and_start_finish_is_confirmed():
    assert load_tiles()[0x01].confirmed


def test_edited_config(tmp_path):
    path = write(tmp_path, '[0x0A]\nname = "My tile"\nconfirmed = true\n')
    assert load_tiles(path) == {0x0A: TileType(0x0A, "My tile", True)}


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ('[start]\nname = "A"\nconfirmed = true', "not a hex code"),
        ('[0xFF]\nname = "A"\nconfirmed = true', "between 0x00 and 0xFE"),
        ('[0x1]\nname = "A"\nconfirmed = true\n[0x01]\nname = "B"\nconfirmed = true', "twice"),
        ("[0x01]\nconfirmed = true", "needs a name"),
        ('[0x01]\nname = "A"', "needs confirmed"),
        ('[0x01]\nname = "A"\nconfirmed = "no"', "needs confirmed"),
    ],
)
def test_mistakes_in_the_config_are_explained(tmp_path, text, message):
    with pytest.raises(ValueError, match=message):
        load_tiles(write(tmp_path, text))


def test_describe_tile():
    tiles = {1: TileType(1, "Start/finish", True), 2: TileType(2, "Straight", False)}
    assert describe_tile(1, tiles) == "0x01 Start/finish"
    assert describe_tile(2, tiles) == "0x02 Straight (unconfirmed)"
    assert describe_tile(0x0D, tiles) == "0x0D unknown"
    assert describe_tile(None, tiles) == "no tile"
