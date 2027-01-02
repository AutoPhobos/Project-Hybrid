# Project-Hybrid

A Windows app in Python that drives a Carrera HYBRID car by itself over Bluetooth LE. The goal: learn the track layout, then get faster every lap.

> Hobby project, not connected to Carrera or Stadlbauer Marketing + Vertrieb GmbH. "Carrera" and "HYBRID" are their trademarks.

![The dashboard: the track in 3D, with two simulated cars in a battle](docs/dashboard.png)

*A battle between two simulated cars, on the layout of our real track.*

## Status

**Tested on one real car so far:** connecting, learning the track, finding its place and racing. The first races ended beside the track, because the throttle jumped and the wheels spun. The smooth throttle that should fix this has only been tested in the simulation and against the log of that drive.

- One button: connect, learn the track with slow laps, race, get faster every clean lap
- Speeds up and brakes smoothly, brakes as late as it has learned to, and remembers how fast each curve can be taken
- Keeps going when a tile is misread: it finds its place again without a slow lap
- Racing lines: outside before the curve, inside at the apex, and out again
- Several cars at once, each with its own speeds, keeping their distance
- Stop button, spacebar and automatic stops when something goes wrong
- Live dashboard with the track in 3D, five cameras, lap times, battery and log
- Simulated car, so you can try it all without hardware

## Download

You need Windows 10 or 11, Bluetooth, and [Git](https://git-scm.com/download/win). In PowerShell:

```powershell
git clone https://github.com/AutoPhobos/Project-Hybrid.git
```

Without Git: on the GitHub page, choose Code, then Download ZIP, and unpack it.

## Start

Open the `Project-Hybrid` folder and double-click `start.bat`. The first time, it sets everything up and offers to install Python if it is missing. Then the dashboard opens in your browser.

Try **Simulation** first: choose it at the top and press **Start**. The car learns the track, then gets faster until it leaves the track. That is normal: it is how the app finds the limit. Press Start again to continue.

To update later, run this in the project folder:

```powershell
git pull
```

## The first drive with the real car

1. Close the Carrera app and switch the car on. Only one Bluetooth connection is possible at a time.
2. Clear the floor around the track and put the car on it, pointing in the driving direction.
3. Choose **Real cars** and press **Start**. It looks for cars for a few seconds and then drives. Keep a hand on the spacebar, which stops the car.
4. **Test the stop button and the spacebar in the first lap.**
5. Find out what happens without commands: while the car drives slowly in its learning laps, switch Bluetooth off in Windows. Be ready to catch the car. Nobody knows yet whether it stops by itself.

What happens after Start:

1. On a new track, the car drives slowly until it finds start/finish, and learns until two laps match.
2. On a track it knows, it finds its place after a few tiles and races. The first lap is gentle: it begins with 70 % of the learned speeds and ends with all of it.
3. It gets faster all around the lap: every section gets more throttle right after the car has passed it cleanly.
4. When it leaves the track, the app stops it and remembers why: the curve was too fast, or the car braked too late. A straight is never made slower because of the curve behind it. Put the car back and press Start.
5. If it flies off again and again without completing a lap, the whole track gets 20 % slower each time, not only the curve where it happened. It gets faster again as soon as it completes laps.

Press Stop before you lift the car off. Otherwise the app thinks it left the track. "Reset speeds and limits" below the table of sections undoes that.

The car also stops when you close the dashboard, reload the page or press Ctrl+C. Closing the black window should stop it too, but that is not tested yet.

It stops by itself when the car sends no data for 1 second, reads no track tile for 3 seconds, or stays in one section much too long. In a race it also stops when it has driven a bit more than one piece of track without reading any.

## Several cars

1. Let **one car learn the track alone** first. On a new track, the app refuses to start several cars. Another car can use this map, but starts with only 60 % of the speeds and finds its own limits. Two cars can hold very different speeds in curves.
2. Press Stop, put all cars on the track, in the same direction and well apart, and switch them on.
3. Press **Find cars**, tick the ones that should drive, and press Start.

- All cars start together. **Whatever stops one car stops all of them**, because it may be in the way.
- Every car has its own speeds and limits. A car that is new on a known track starts a bit slower than the one that learned it.
- A car that gets too close to another one slows down little by little. This works with estimated places, so it avoids most collisions, not all. To change the distance, add for example `min_gap_seconds = 2.0` to `config/settings.toml` (normally 1.5).
- A section in which a car was held up does not count as practice. Cars train best alone.
- Click the name of a car to see its laps, log and speeds.

## Hotlap

One car alone tries to find the fastest way around your track. In training, the whole track is driven with one line. In a hotlap, **every curve gets its own line**. This is **only tested in the simulation so far**.

1. Let the car train first, until it does not get much faster any more. The hotlap begins with the line and the speeds of its best lap.
2. Take all other cars off the track and tick only this one.
3. Choose **Hotlap** at the top and press Start. Let it drive for some minutes.
4. When it leaves the track, put it back and press Start. It goes on where it ended.

What it does, curve by curve:

- It tries one change: more or less corner cutting, an earlier or later apex, a wider or tighter entry or exit. The first time, it drives there a bit slower.
- It measures the time from the section before the curve to the one behind it, for three laps. What is slower goes back.
- What is not slower has to prove that it holds more speed. If it does, it stays. If the car flies off, it goes back to the line and the speed that worked before, and never tries this line there again.
- Meanwhile the speeds in all other sections get faster as in training.

The dashboard shows what it is trying, and the yellow line shows the line in every curve. "Best lap with each line" below the table of sections compares it with your training laps. Training and battles keep their own speeds and lines, so you can't lose anything.

Don't expect wonders: while it is trying something, a lap is often slower than the best one. In the simulation, after a training with the racing line, the best lap after 10 minutes was 1 to 1.5 % faster than with 10 more minutes of training. After a training with the centre line it was about the same. And the car left the track about 7 times instead of 3 or 4. The simulation does not know how your real car behaves on a different line, so there it may be more or less.

## Battle

Two cars start side by side, chase each other and overtake. On the real track they have overtaken each other up to seven times in one battle, but they slowed down a lot for it, attacked from far away, and sometimes left the track. The changes against that are **only tested in the simulation so far**.

1. **Training:** let each car drive alone for some minutes, until it has got faster.
2. Choose **Battle** at the top. Put one car alone on the track and press **Steering test** next to its name. It takes two to three minutes. Do the same with the other car. You need this only once per car.
3. Tick both cars and choose the number of laps. Put them side by side, just before start/finish: the lower number on the left.
4. Press Start. The lights go out, and one car gets away half a second earlier than the other one. Which one is different every time. So they don't drive side by side for long.

**How they overtake.** The car behind first closes up, until it is about half a car length behind the other one. Only then it attacks, as soon as the track allows it. It goes to one side, the other car keeps to the other side and gives way a bit, and then both go back to the racing line. From so close it does not take much to get past, so both cars stay fast. The dashboard shows which move it is:

- **On the inside** of a long curve, the shorter way
- **Around the outside** of a long curve. Every second attack in a curve
- **On the straight**

Often the car that was overtaken strikes back at once. In the simulation there are about 10 overtaking moves in 6 laps. For longer chases between them, raise `battle_rest` in `config/settings.toml`. How close the car behind follows is `battle_gap`: 16 cm from the middle of one car to the middle of the other. If they touch, raise it to 20.

Good to know:

- While the cars are side by side, they take curves with 47 at most. At the side of the track a car holds much less speed than in the middle: our car left the track there at 56 to 70, but not at 45 to 55.
- A car only drives a line that it has completed laps with. If you choose another one, it takes its fastest line, and the log says so. So let each car train the line first that you want to see in the battle.
- The car in front drives a bit slower, so that there is always something to see. In the last lap nobody waits any more. For a race without waiting, set `battle_ease = 0` in `config/settings.toml`.
- If one car has learned higher speeds, it holds back, except in the last lap.
- In a battle the cars use 95 % of their learned speeds, and don't get faster. But if a car leaves the track while it is on the racing line, the speed in that curve is lowered for good, as in training. Whoever leaves the track loses, both cars stop, and the next battle is 5 % slower until you restart the app.

**What the steering test does.** Two cars only fit next to each other if each one keeps to its side. But a car does not report where it is across the track. So it drives one lap steering to the right and one to the left. On the inside of a curve the way is shorter, and that shows how many centimetres it has moved. The app raises the steering until it is about 2.5 cm, and tries a weaker lane keeping if needed.

## Top throttle

The car's maximum is 127. The app starts with a limit of 40, to be on the safe side. Change it with **Top throttle** under Settings while the car stands still. The app remembers it.

**If the car is slow on the straights, look here first.** At 40 it gets less than a third of its throttle, and it can't go faster, however long it trains. When the straights have reached the limit, the log says so.

The car does not jump to the new value: it still gets faster step by step. With a higher limit it will leave the track more often, and at a higher speed. Go up in steps, for example 60, then 80.

## Racing line

Choose **Line** under Settings while the car stands still:

| Line | What the car should do |
|---|---|
| centre | stay in the middle of its lane, no steering (normal) |
| racing line | outside before the curve, inside in the middle of it (the apex), outside at the exit |
| late apex | the same, but it gets to the inside later |
| inside | the shortest way, close to the inside all through the curve |

**Steering** sets how far it goes to the side. The yellow line on the track shows the plan.

**This is an experiment.** The car does not report where it is in its lane, so the app steers without seeing the result. Lane keeping stays fully on and pulls the car back to the middle. In the log of our second car, steering 30 and 40 moved it by about 1 cm at most. The steering test (see Battle) measures it.

Try it like this:

1. Let the car drive some good laps with **centre** first.
2. Choose **racing line** with steering 25 and watch the car from behind. Does it move to the outside before a curve?
3. If you see nothing, raise the steering by 5 or 10. If it touches the edge or gets restless, lower it.
4. Compare "Best lap with each line" below the table of sections. Every line, and every steering value, has its own speeds and limits. Changing back loses nothing.

Left and right come from the names in `config/tiles.toml`. Only names with "left" or "right" get a line. If the car goes to the wrong side in a curve, the name of that tile is wrong: correct it there.

## Train faster

Choose **Learning** under Settings:

| Mode | Learning laps | Steps per clean pass |
|---|---|---|
| careful | throttle 20 | 8 % on straights, 4 % in curves |
| normal | throttle 24 | twice as big |
| fast | throttle 28 | four times as big |

Once the car has left the track somewhere, the steps there get smaller near the limit. The values are in `config/training.toml`.

More tips:

- Put the car just before start/finish when it has to learn a new track. That saves almost a lap.
- If you have rebuilt the track, press "I changed the track". The app usually notices by itself, but only after driving one or two laps with the old speeds.

## Settings

`config/settings.toml` holds the throttle cap (used until you choose one in the dashboard), the learning speed, the timeouts and the step sizes. If the car is too fast or too slow in the first laps, change `learn_throttle`.

## If something does not work

| Problem | What to do |
|---|---|
| One of several cars is not found | Switch it off and on, wait a moment and press Find cars again |
| "No car found" | Switch the car on, close the Carrera app on your phone, switch Bluetooth on in Windows |
| The car does not move | Raise `learn_throttle` and `learn_throttle_max` in `config/settings.toml` |
| It is too fast in the first laps | Lower `learn_throttle` |
| The wheels spin or the car swerves when it speeds up | Lower `acceleration` in `config/settings.toml`, for example to 70 |
| It swerves when it brakes, or brakes too late before curves | Lower `braking`, for example to 90. Then it brakes earlier and more gently |
| It speeds up too gently on long straights | Raise `acceleration` a little. At about 140 the wheels of our car started to spin |
| It is slow on straights | Raise **Top throttle**, see above |
| The log often says "tiles that did not fit" | Clean the track and the car's sensor underneath. The app copes with single ones |
| It never finishes learning | Look at the log: a tile may be read differently in every lap |
| The track is a flat drawing, not 3D | The browser can't use the graphics card. Switch on hardware (graphics) acceleration in its settings, or try another browser. Driving works the same |
| "Port 8000 is in use" | The app is already running. Close the other black window |
| Python is missing and can't be installed | Install [Python 3.13](https://www.python.org/downloads/windows/), then start `start.bat` again |

Every drive is saved in `logs/`. This prints a summary of the newest one:

```powershell
.venv\Scripts\python -m project_hybrid.log_report
```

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
project_hybrid/hotlap.py     the hotlap: tries a different line in every curve, and keeps what is better
project_hybrid/battle.py     the battle: who attacks when and where, who has won
project_hybrid/steering_test.py  how much steering moves a car to the side
project_hybrid/trackmap.py   laps, sections, the learned track as a file in tracks/
project_hybrid/racer.py      race mode: where is the car, when to brake
project_hybrid/optimiser.py  raises the speed per section, learns limits and braking points
project_hybrid/driver.py     learns first, then races
project_hybrid/session.py    one car: connection, controller and log file
project_hybrid/garage.py     all cars: find, start together, stop together
project_hybrid/line.py       racing lines: where in the lane, how much steering
project_hybrid/layout.py     the shape of the track for the map, live from the pieces driven over
project_hybrid/traffic.py    keeps the cars apart
project_hybrid/server.py     dashboard server, project_hybrid/web/ is the page
  web/app.js                 the page: Start, Stop, all lists and settings
  web/scene.js               the 3D view: cameras, light, where the cars are
  web/track3d.js, car3d.js   build the track and the cars for it
  web/scenery.js             everything around the track, and the sky
  web/smooth.js              rounds the planned line for the picture
  web/drawing.js             the flat drawing, if 3D does not work
  web/model/, web/vendor/    the car model, and three.js for the 3D view
project_hybrid/recorder.py   writes logs/, log_report.py summarises a log
config/settings.toml         throttle cap, safety timeouts
config/training.toml         training modes
config/tiles.toml            track tile codes, edit them as you confirm them
tests/                       pytest tests
tools/                       scripts that made the reference frames, the car model (with Blender) and three.js
docs/                        the screenshot
```

## The track in 3D

The dashboard shows the track that is really there, and it grows piece by piece while a car finds it. The white arrow behind start/finish shows the driving direction.

| View | What you see |
|---|---|
| Overview | the whole track. Scroll to zoom, drag to turn |
| Top | straight from above, as a map |
| Follow | from behind one car |
| Onboard | from the cockpit, over the bonnet |
| Trackside | from cameras beside the track, always the nearest one |

Click a car, or its number, to choose which one to watch. The laps, the log and the table of sections are from this car, too. **Show the planned line** under Settings hides the yellow line.

**How exact is it?** The car only reports when it reads a tile. Between two tiles, the app estimates where it is from the speed. How far to the side it drives is only what the app plans: the car does not report it. The line is drawn rounder than the app plans it, which has no effect on the cars. So watch the real cars, not the picture. A car in the car park has not been seen on the track yet, and a car that has stopped stays where it was seen last.

What is drawn:

- **Live:** while the car learns or looks for its place, you see only what it has driven over since the start
- **The track being driven:** the learned track, as soon as two laps match
- If the saved track does not fit what the car reads, the live map comes back until the new one is learned. If you know that you have rebuilt the track, press "I changed the track" first, that is faster

The normal curves (`0x03`, `0x04`) turn by 60 degrees per piece. With that, the pieces from the log of our own track close to a loop without a gap. The app has to measure other curves, from how hard the car is pushed to the side, and it needs some fast laps for that. If one looks wrong, add `angle = 30` (or what fits) to that tile in `config/tiles.toml`. How wide the road is drawn is not measured. Bridges are not shown.

Everything around the road is decoration: grass, gravel, barriers, stands, trees and hills. The app places them where there is space, so they fit every track. The stands and the pit building appear when the track is complete.

The car is our own model, not a copy of a real one. `tools/car_model/` shows how it was made. Everything comes with the app, so the dashboard works without internet. If the computer can't show 3D, you get a flat drawing instead. If it is slow, the picture gets simpler by itself: less sharp, and later without spectators, fences and half of the trees. Start, Stop and the spacebar don't need the 3D view.

## What is known about the car

Found in the log of our first real drive:

- A notification contains the **speed** of the wheels (byte 16), in about the same number as the throttle: at throttle 58 it reports about 57
- It also contains the acceleration in three directions, in 0.01 g: byte 1 forwards, byte 2 up and down, byte 3 sideways. In right curves byte 3 is negative, in left curves positive
- Tile code `0x00` means: no track here. The car reported it after every time it left the track
- One piece of track is about 36 long in "speed x seconds", so one unit of speed is about 0.01 m/s
- The car follows the throttle at once. When it jumps by about 65 or more, the wheels spin and the car slides off. It survived jumps of 51
- Identical pieces in a row show up as one long tile. But byte 11 goes up by one with every piece, so they can be counted
- In about 90 laps, the second car took all curves cleanly at up to about 85, and misread no tile while racing. At the start, after it was put on the track by hand, it did
- Right and left curves (`0x04`, `0x03`) and straights (`0x02`) fit the sideways acceleration

Checked on a real car by HybridX, not yet by us:

- lane assist levels, steering byte, and tile `0x01` as start/finish (we have seen that one, too)

Unknown:

- all other tile codes
- how long the car keeps driving when commands stop
- how often it misreads tiles
- how far a steering value moves the car in its lane while lane keeping is on, and whether a racing line makes it faster
- the battery scale
- the rest of a notification: byte 15 is 8 for about a second after start/finish

The simulated car uses the top speed, the length of a piece, the grip and the sliding from that log. How fast a curve can be driven is made up. Otherwise it takes the worst case where the real behaviour is unknown: it reports identical neighbouring tiles as one, and it keeps driving when commands stop. In the simulation a racing line is not faster, except that the way on the inside of a curve is shorter. Simulated cars drive through each other: the tests check that they never touch.

## Credits

The protocol knowledge comes from [HybridX](https://github.com/l4ci/HybridX) by Volker Otto (MIT License) and the community reverse engineering behind it. Its licence text is in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
