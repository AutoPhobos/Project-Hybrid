import json

from project_hybrid.log_report import report
from project_hybrid.recorder import Recorder


def packet(tile):
    data = bytearray(19)
    data[12] = tile
    return bytes(data)


def test_recorder_writes_one_json_object_per_line(tmp_path):
    recorder = Recorder(tmp_path / "logs", "car1")
    recorder.event("Connected")
    recorder.packet(packet(2), throttle=0)
    lines = recorder.path.read_text("utf-8").splitlines()  # readable before close()
    recorder.close()
    assert json.loads(lines[0])["event"] == "Connected"
    assert bytes.fromhex(json.loads(lines[1])["raw"]) == packet(2)


def test_report_shows_tile_order_and_changing_bytes():
    entries = [(0.0, 1), (0.1, 1), (0.5, 2), (1.0, 0xFF)]
    lines = [json.dumps({"t": t, "raw": packet(tile).hex(" "), "throttle": 0}) for t, tile in entries]
    lines.insert(2, json.dumps({"t": 0.2, "event": "hello"}))
    text = report(lines)
    assert text.index("Start/finish") < text.index("* hello") < text.index("Straight") < text.index("no tile")
    assert "Packets: 4" in text
    assert "Byte 12 changes: 01 02 ff" in text


def test_report_of_an_empty_log():
    assert "Packets: 0" in report([])
