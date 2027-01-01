import json

from project_hybrid.trackmap import VERSION, TrackStore


def test_maps_from_the_version_before_still_work(tmp_path):
    """Their limits came from a throttle that jumped, so they don't count any more."""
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
    assert track.version == VERSION
    assert [section.length for section in track.sections] == [40, 40, 40]
    assert [section.limit for section in track.sections] == [None, None, None]
    assert [section.speed for section in track.sections] == [30, 30, 30]
    store.save(track)
    assert store.last_used() == track
