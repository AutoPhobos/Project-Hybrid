import json

from project_hybrid.driver import Driver
from project_hybrid.settings import Settings
from project_hybrid.tiles import load_tiles
from project_hybrid.trackmap import TrackStore


def test_maps_from_the_version_before_still_work(tmp_path):
    """Their straights may have a limit that was really the fault of the curve behind them."""
    sections = [
        {"tile": tile, "duration": 2.0, "pieces": 1, "speed": 30, "measured_duration": 1.0,
         "measured_throttle": 30, "limit": 30, "clean": 30}
        for tile in (1, 2, 3)
    ]
    data = {"sections": sections, "learn_throttle": 20, "file_name": "track_x.json", "best_lap": 3.0}
    (tmp_path / "car").mkdir()
    (tmp_path / "car" / "track_x.json").write_text(json.dumps(data), encoding="utf-8")
    store = TrackStore(tmp_path, "car", slowest=20)
    track = store.last_used()
    assert track.version == 1
    assert [section.length for section in track.sections] == [30, 30, 30]

    driver = Driver(Settings(), load_tiles(), store, 0.0, print, slowest=20, known_track=track)
    driver.on_tile(1, 0.0)
    driver.on_tile(2, 1.0)
    assert driver.mode == "racing"
    assert [section.limit for section in track.sections] == [None, None, 30]
    driver.save()
    assert store.last_used().version == 2
