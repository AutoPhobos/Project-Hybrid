# Project-Hybrid

A Windows app in Python that drives a Carrera HYBRID car by itself over Bluetooth LE. The goal: learn the track layout, then get faster every lap.

> Hobby project, not connected to Carrera or Stadlbauer Marketing + Vertrieb GmbH. "Carrera" and "HYBRID" are their trademarks.

## Status

Nothing here has been tested on a real car yet.

| Phase | What | State |
|---|---|---|
| 1 | Protocol, simulated car, tests | built, simulation only |
| 2 | Listen mode: log packets and tiles, stop button | not started |
| 3 | Learn mode: record the track map | not started |
| 4 | Race mode | not started |
| 5 | Optimiser | not started |
| 6 | Dashboard | not started |

## Setup on Windows

You need Python 3.12 or newer. Run these in PowerShell, in the project folder:

```powershell
py --version
py -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
```

The last command also installs [bleak](https://github.com/hbldh/bleak), the Bluetooth library.

## Try it

Run the tests:

```powershell
.venv\Scripts\python -m pytest
```

Drive two laps with the simulated car:

```powershell
.venv\Scripts\python -m project_hybrid.sim_demo
```

## Layout

```
project_hybrid/protocol.py   build command frames, read notifications
project_hybrid/tiles.py      load the tile names
project_hybrid/simcar.py     the simulated car and track
project_hybrid/sim_demo.py   two laps in the simulation
config/tiles.toml            track tile codes, edit them as you confirm them
tests/                       pytest tests
tools/                       script that makes the reference frames from protocol.js
```

## What is known about the car

Checked on a real car by HybridX, not yet by us:

- lane assist levels, steering byte, and tile `0x01` as start/finish

Unknown:

- all other tile codes
- whether two identical tiles in a row show up as one
- how long the car keeps driving when commands stop
- the battery scale
- the full layout of a notification

The simulated car makes up its speeds, lengths and timings. It takes the worst case where the real behaviour is unknown: it reports identical neighbouring tiles as one, and it keeps driving when commands stop.

## Credits

The protocol knowledge comes from [HybridX](https://github.com/l4ci/HybridX) by Volker Otto (MIT License) and the community reverse engineering behind it. Its licence text is in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
