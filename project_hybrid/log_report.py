"""Summarise a log file, to check the tile codes against the real track.

Run: python -m project_hybrid.log_report             (the newest log)
     python -m project_hybrid.log_report logs/x.jsonl
"""

import json
import sys
from pathlib import Path

from project_hybrid.protocol import parse_notification
from project_hybrid.tiles import describe_tile, load_tiles

LOG_FOLDER = Path(__file__).parent.parent / "logs"


def report(lines: list[str]) -> str:
    tiles = load_tiles()
    rows = []  # (start time, text)
    packets = []  # (time, raw bytes)
    current, since = "", 0.0

    for line in lines:
        entry = json.loads(line)
        if "event" in entry:
            if not entry["event"].startswith("Tile:"):  # the packets show the tiles already
                rows.append((entry["t"], f"{entry['t']:8.2f} s           * {entry['event']}"))
            continue
        data = bytes.fromhex(entry["raw"])
        packets.append((entry["t"], data))
        try:
            tile = describe_tile(parse_notification(data).tile, tiles)
        except ValueError:
            tile = f"unreadable packet: {entry['raw']}"
        if tile != current:
            if current:
                rows.append((since, f"{since:8.2f} s  {entry['t'] - since:6.2f} s  {current}"))
            current, since = tile, entry["t"]
    if current:
        rows.append((since, f"{since:8.2f} s  {packets[-1][0] - since:6.2f} s  {current}"))

    out = ["Tiles in the order they were read (time, how long, tile):"]
    out += [text for _, text in sorted(rows, key=lambda row: row[0])]
    out.append("")
    out.append(f"Packets: {len(packets)}")
    if len(packets) > 1:
        gaps = sorted(b[0] - a[0] for a, b in zip(packets, packets[1:]))
        out.append(f"Time between packets: usually {gaps[len(gaps) // 2]:.3f} s, longest {gaps[-1]:.3f} s")
        lengths = sorted({len(data) for _, data in packets})
        out.append(f"Packet lengths: {lengths}")
        for position in range(lengths[0]):
            values = sorted({data[position] for _, data in packets})
            if 1 < len(values):
                shown = " ".join(f"{value:02x}" for value in values[:16])
                out.append(f"Byte {position:2} changes: {shown}{' ...' if len(values) > 16 else ''}")
    return "\n".join(out)


def main() -> None:
    if len(sys.argv) > 1:
        path = Path(sys.argv[1])
    else:
        logs = sorted(LOG_FOLDER.glob("*.jsonl"))
        if not logs:
            sys.exit("No logs yet. Connect to the car in the app first.")
        path = logs[-1]
    print(path)
    print(report(path.read_text(encoding="utf-8").splitlines()))


if __name__ == "__main__":
    main()
