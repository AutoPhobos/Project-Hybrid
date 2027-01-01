# Project-Hybrid

A Windows app in Python that drives a Carrera HYBRID car by itself over Bluetooth LE. The goal: learn the track layout, then get faster every lap.

> Hobby project, not connected to Carrera or Stadlbauer Marketing + Vertrieb GmbH. "Carrera" and "HYBRID" are their trademarks.

## Status

Nothing here has been tested on a real car yet.

| Phase | What | State |
|---|---|---|
| 1 | Protocol, simulated car, tests | built, simulation only |
| 2 | Listen mode: log packets and tiles, stop button | built, simulation only |
| 3 | Learn mode: record the track map | built, simulation only |
| 4 | Race mode: fast on straights, slow before curves | built, simulation only |
| 5 | Optimiser: faster every clean lap, remembers limits | built, simulation only |
| 6 | Dashboard and one-button start | built, simulation only |

## Start

Double-click `start.bat`. The first time, it sets everything up and offers to install Python if it is missing. Then the dashboard opens in your browser.

Try **Simulation** first: choose it at the top and press **Start**. It learns the track, races, and soon leaves the track on purpose, because that is how it finds the limit. Press Start again to continue.

## The first drive with the real car

1. Close the Carrera app and switch the car on. Only one Bluetooth connection is possible at a time.
2. Clear the floor around the track and put the car on it, pointing in the driving direction.
3. Choose **Real car** and press **Start**. Keep a hand on the spacebar, which stops the car.
4. **Test the stop button and the spacebar in the first lap.**
5. Find out what happens without commands: while the car drives slowly in its learning laps, switch Bluetooth off in Windows. Be ready to catch the car. Nobody knows yet whether it stops by itself.

What happens after Start:

1. The car drives slowly until it finds start/finish.
2. It learns the track until two laps match.
3. It races and gets a little faster every clean lap.
4. When it leaves the track, the app stops it and remembers to be slower there. Put the car back and press Start.

Press Stop before you lift the car off. Otherwise the app thinks it left the track. "Reset speeds and limits" below the track undoes that.

The car also stops when you close the dashboard, reload the page, press Ctrl+C or close the black window.

## Settings

`config/settings.toml` holds the throttle cap, the learning speed, the timeouts and the step sizes. If the car is too fast or too slow in the first laps, change `learn_throttle`.

## Check the tile codes

1. Close the Carrera app, switch the car on and put it on the track.
2. In the dashboard, press Connect and listen. Then push the car slowly around the track by hand, one lap or more.
3. Press Disconnect and print the summary of the log:

```powershell
.venv\Scripts\python -m project_hybrid.log_report
```

4. Compare the tile order with your track. Correct the name and kind in `config/tiles.toml` and set `confirmed = true` for every code you have checked.

## Tests

Run `start.bat` once, then in PowerShell, in the project folder:

```powershell
.venv\Scripts\python -m pip install -e ".[dev]"
```

```powershell
.venv\Scripts\python -m pytest
```

## Layout

```
project_hybrid/protocol.py   build command frames, read notifications
project_hybrid/tiles.py      load the tile names
project_hybrid/simcar.py     the simulated car and track
project_hybrid/sim_demo.py   two laps in the simulation
project_hybrid/connection.py Bluetooth link, simulated link, 45 ms command stream
project_hybrid/controller.py decides what the car gets
project_hybrid/safety.py     the watchdog: when must the car stop
project_hybrid/trackmap.py   laps, sections, the learned track as a file in tracks/
project_hybrid/racer.py      race mode: where is the car, when to slow down
project_hybrid/optimiser.py  raises the speed per section, remembers the limits
project_hybrid/driver.py     learns first, then races
project_hybrid/session.py    ties connection, controller and log file together
project_hybrid/server.py     dashboard server, project_hybrid/web/ is the page
project_hybrid/recorder.py   writes logs/, log_report.py summarises a log
config/settings.toml         throttle cap, safety timeouts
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
