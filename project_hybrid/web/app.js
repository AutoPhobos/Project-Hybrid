// Shows what the app reports, and sends button presses. All decisions are made in Python.
const $ = (id) => document.getElementById(id);
const IDLE = 'Put the car on the track and press Start.';
const COLOURS = ['#ffc61a', '#4fb3f0', '#7ed083', '#f59bc0', '#f4f7f8', '#c3a6f0'];   // by car number
const colourOf = (car) => COLOURS[(car.number - 1) % COLOURS.length];
let shownId = null;   // the car whose laps, tiles, log and speeds are on the page
const MODES = {
  'looking for start/finish': 'Driving slowly to find start/finish',
  'finding its place': 'Finding its place on the known track',
  learning: 'Learning the track with slow laps',
  racing: 'Racing',
};

// ---- Connection to the app ----
let socket;
function open() {
  socket = new WebSocket(`ws://${location.host}/ws`);
  socket.onmessage = (message) => show(JSON.parse(message.data));
  socket.onclose = () => {
    $('status').textContent = 'The app is not running. Start it again with start.bat.';
    $('clock').textContent = '';
    for (const button of document.querySelectorAll('button')) button.disabled = true;
    setTimeout(open, 1000);
  };
}
function send(action, more = {}) {
  if (socket.readyState === WebSocket.OPEN) socket.send(JSON.stringify({ action, car: shownId, ...more }));
}
for (const action of ['start', 'stop', 'find', 'connect', 'disconnect', 'track_changed', 'reset_speeds']) $(action).onclick = () => send(action);
for (const radio of document.querySelectorAll('[name=source]')) {
  radio.onchange = () => send('source', { simulated: radio.value === 'simulated' });
}
$('cap').oninput = () => { $('cap-value').textContent = $('cap').value; };
$('cap').onchange = () => send('throttle_cap', { value: Number($('cap').value) });
$('training').onchange = () => send('training', { mode: $('training').value });

const sendMode = () => send('mode', { mode: document.querySelector('[name=mode]:checked').value, laps: Number($('battle-laps').value) });
$('battle-laps').onchange = sendMode;
for (const radio of document.querySelectorAll('[name=mode]')) radio.onchange = sendMode;

const sendLine = () => send('line', { name: $('line').value, steer: Number($('line-steer').value) });
$('line-steer').oninput = () => { $('line-steer-value').textContent = $('line-steer').value; };
$('line').onchange = $('line-steer').onchange = sendLine;

// Space always stops. It must never press the focused button, so both events are swallowed.
for (const type of ['keydown', 'keyup']) {
  addEventListener(type, (event) => {
    if (event.code !== 'Space') return;
    event.preventDefault();
    if (type === 'keydown') send('stop');
  }, { capture: true });
}

// ---- Page ----
const seconds = (value) => value.toFixed(2);
const changed = {};
// Runs draw() only if the value is new. Otherwise lists would jump while you scroll or select.
function when(name, value, draw) {
  const text = JSON.stringify(value);
  if (changed[name] === text) return;
  changed[name] = text;
  draw(value);
}
function fill(list, items, make) {
  list.replaceChildren(...items.map((item, index) => {
    const element = document.createElement('li');
    make(element, item, index);
    return element;
  }));
}

function show(state) {
  const { cars, driving, busy } = state;
  const connected = cars.some((car) => car.connection !== 'disconnected');
  const shown = cars.find((car) => car.id === shownId) ?? cars.find((car) => car.selected) ?? cars[0] ?? null;
  shownId = shown?.id ?? null;

  $('start').disabled = driving || busy;
  $('stop').disabled = false;
  $('find').disabled = driving || busy;
  $('find').hidden = state.simulated;
  $('connect').disabled = driving || busy;
  $('disconnect').disabled = !connected;
  $('reset_speeds').disabled = $('track_changed').disabled = driving;
  $('training').disabled = driving || busy;
  when('training', [state.trainings, state.training], ([names, chosen]) => {
    $('training').replaceChildren(...names.map((name) => new Option(name, name, false, name === chosen)));
  });
  $('cap').disabled = driving || busy;
  when('cap', [state.throttle_cap_range, state.throttle_cap], ([[min, max], value]) => {
    Object.assign($('cap'), { min, max, value });
    $('cap-value').textContent = value;
  });
  $('line').disabled = $('line-steer').disabled = driving || busy;
  when('line', [state.lines, state.line, state.line_steer_range, state.line_steer], ([names, chosen, [min, max], value]) => {
    $('line').replaceChildren(...names.map((name) => new Option(name, name, false, name === chosen)));
    Object.assign($('line-steer'), { min, max, value });
    $('line-steer-value').textContent = value;
    $('line-steer-label').hidden = chosen === 'centre';
  });
  $('source').disabled = connected || busy;
  document.querySelector(`[value=${state.simulated ? 'simulated' : 'real'}]`).checked = true;

  showBattle(state);
  const status = statusOf(state, shown);
  if ($('status').textContent !== status) $('status').textContent = status;
  $('clock').textContent = typeof shown?.running_lap === 'number' ? seconds(shown.running_lap) : '';

  $('no-cars').hidden = cars.length > 0;
  const battle = state.mode === 'battle';
  when('cars', [driving || busy, shownId, battle, cars.map((car) => car.side), cars.map(({ id, selected, ...car }) => [id, selected, carState(car)])],
    () => drawCars(cars, driving || busy, battle));
  for (const label of document.querySelectorAll('.whose')) label.textContent = cars.length > 1 ? ` of car ${shown.number}` : '';

  when('laps', shown?.lap_times ?? [], (laps) => {
    $('no-laps').hidden = laps.length > 0;
    const best = Math.min(...laps);
    fill($('laps'), laps.toReversed(), (item, time, index) => {
      const label = document.createElement('span');
      label.textContent = `Lap ${laps.length - index}`;
      item.append(label, seconds(time));
      item.classList.toggle('best', laps.length > 1 && time === best);
    });
  });
  when('tiles', shown?.recent_tiles ?? [], (tiles) => {
    $('no-tiles').hidden = tiles.length > 0;
    fill($('tiles'), tiles.toReversed(), (item, text) => { item.textContent = text; });
  });
  when('events', shown?.events ?? [], (events) => fill($('events'), events.toReversed(), (item, text) => { item.textContent = text; }));
  $('log-file').textContent = shown?.log_file ? `Saved in logs/${shown.log_file}` : '';

  const sections = shown?.track?.sections ?? null;
  const map = shown?.map ?? null;
  when('road', [map && { ...map, place: null }, sections?.map(({ line }) => line)], () => drawRoad(map, shown?.track));
  const legend = describe(map, shown?.driving);
  if ($('legend').textContent !== legend) $('legend').textContent = legend;
  when('best-laps', Object.entries(shown?.track?.best_laps ?? {}), (laps) => {
    $('best-laps').hidden = laps.length === 0;
    $('best-laps').textContent = `Best lap with each line: ${laps.map(([name, time]) => `${name} ${seconds(time)}`).join('; ')}`;
  });
  when('table', [sections, shown?.track?.index], () => drawTable(sections, shown?.track?.index));
  // Only cars with the same pieces can be shown on this drawing.
  placeCars(map ? cars.filter((car) => car.map?.place && car.map.tiles.join() === map.tiles.join()) : []);
}

// ---- Battle ----
function showBattle({ mode, battle, cars, driving, busy }) {
  $('mode').disabled = $('battle-laps').disabled = driving || busy;
  document.querySelector(`[name=mode][value=${mode}]`).checked = true;
  $('laps-label').hidden = $('grid-hint').hidden = mode !== 'battle';
  $('hotlap-hint').hidden = mode !== 'hotlap';
  $('line-choice').hidden = mode === 'hotlap';   // it finds its own lines
  when('battle-laps', [battle.laps, battle.max_laps], ([value, max]) => Object.assign($('battle-laps'), { value, max }));
  const grid = cars.filter((car) => car.selected).sort((a, b) => a.number - b.number);
  const text = grid.length === 2 ? `car ${grid[0].number} on the left, car ${grid[1].number} on the right` : 'the lower number on the left';
  if ($('grid').textContent !== text) $('grid').textContent = text;

  $('lights').hidden = !battle.countdown;
  [...$('lights').children].forEach((light, i) => light.classList.toggle('on', i < battle.countdown));

  const racing = battle.standings.length > 0 && !battle.countdown;
  $('standings').hidden = !racing;
  // Two numbers a second are enough to read.
  when('standings', racing ? [battle.standings.map(({ number, lap }) => [number, lap]), battle.overtakes, Math.floor(Date.now() / 500)] : [], () => {
    fill($('standings'), battle.standings, (item, { number, lap, gap }, place) => {
      const badge = Object.assign(document.createElement('span'), { className: 'number', textContent: number });
      badge.style.background = colourOf({ number });
      item.append(badge, place === 0 ? `lap ${lap} of ${battle.laps}` : `${gap} cm behind`);
    });
  });
}

const BATTLE = { start: 'Rolling to start/finish', overtake: 'Side by side', chase: 'Chasing', finished: 'Finished' };
function statusOf(state, shown) {
  if (state.message) return state.message;
  if (state.battle.phase) {
    const { phase, attack, result, overtakes } = state.battle;
    const passes = `${overtakes} overtaking ${overtakes === 1 ? 'move' : 'moves'}`;
    if (result) return `${result}. ${passes}`;
    if (state.driving) return `${attack ?? BATTLE[phase]}. ${passes}`;
  }
  if (shown?.mode) {
    const which = state.cars.length > 1 ? `Car ${shown.number}: ` : '';
    if (shown.hotlap) {
      const { trying, tried, faster } = shown.hotlap;
      const now = trying.length ? `trying ${trying.join(' and ')}` : 'driving some laps to compare with';
      return `${which}Hotlap, ${now}. ${tried} ${tried === 1 ? 'line' : 'lines'} tried, ${faster} better`;
    }
    return which + MODES[shown.mode] + (shown.mode === 'racing' ? `, throttle ${shown.throttle} of ${shown.throttle_cap}` : '');
  }
  const reason = shown?.stop_reason;
  return reason && !['dashboard closed', 'disconnect button'].includes(reason) ? `Stopped: ${reason}` : IDLE;
}

// ---- List of cars ----
function carState(car) {
  const parts = [{ disconnected: 'Not connected', connected: car.driving ? 'Driving' : 'Connected', connecting: 'Connecting',
    reconnecting: 'Connection lost, reconnecting', disconnecting: 'Disconnecting' }[car.connection]];
  if (car.battery_raw !== null && car.connection === 'connected') parts.push(`battery about ${car.battery_percent}%`);
  if (car.lap_times.length) parts.push(`best lap ${seconds(Math.min(...car.lap_times))}`);
  return parts.join(', ');
}
function drawCars(cars, locked, battle) {
  fill($('cars'), cars, (item, car) => {
    const tick = Object.assign(document.createElement('input'), { type: 'checkbox', checked: car.selected, disabled: locked });
    tick.setAttribute('aria-label', `${car.name} drives`);
    tick.onchange = () => send('select', { car: car.id, selected: tick.checked });
    const number = Object.assign(document.createElement('span'), { className: 'number', textContent: car.number });
    number.style.background = colourOf(car);
    const name = Object.assign(document.createElement('button'), { textContent: car.name, title: 'Show the laps, log and speeds of this car' });
    name.onclick = () => { shownId = car.id; };
    const state = Object.assign(document.createElement('small'), { textContent: carState(car) });
    item.append(tick, number, name, state);
    if (battle) {
      const text = car.side === null ? 'Steering test' : `Steering test again (${car.side.toFixed(1)} cm)`;
      const test = Object.assign(document.createElement('button'), { className: 'test', textContent: text, disabled: locked });
      test.onclick = () => send('steering_test', { car: car.id });
      item.append(test);
    }
    item.classList.toggle('shown', car.id === shownId && cars.length > 1);
  });
}

// ---- Track drawing ----
// The app sends the middle of the road as points in cm, for every section. Here they only get
// turned and scaled, so that the track fills the drawing.
const SVG = 'http://www.w3.org/2000/svg';
const WIDTH = 800, HEIGHT = 460, MARGIN = 45;
const ROAD = 15;   // cm; how wide the road is drawn. The real width is not measured
const LARGEST = 3;   // pixels per cm, or the first piece would fill the page
let paths = [], scale = 1;   // paths[i]: the points of section i in the drawing

function draw(d, className, width) {
  const element = document.createElementNS(SVG, 'path');
  element.setAttribute('d', d);
  element.setAttribute('class', className);
  if (width) element.style.strokeWidth = width;
  $('road').append(element);
  return element;
}
const through = (points) => `M ${points.map(({ x, y }) => `${x.toFixed(1)} ${y.toFixed(1)}`).join(' L ')}`;

function fit(sections) {
  // A tall track is turned by 90 degrees, because the drawing is wide.
  const all = sections.flatMap(({ path }) => path), size = (axis) => Math.max(...all.map((p) => p[axis])) - Math.min(...all.map((p) => p[axis]));
  const turned = size(1) > size(0) ? ([x, y]) => [-y, x] : (point) => point;
  const points = sections.map(({ path }) => path.map(turned)), flat = points.flat();
  const [left, top] = [0, 1].map((axis) => Math.min(...flat.map((p) => p[axis]))), [right, bottom] = [0, 1].map((axis) => Math.max(...flat.map((p) => p[axis])));
  scale = Math.min(LARGEST, (WIDTH - 2 * MARGIN) / (right - left || 1), (HEIGHT - 2 * MARGIN) / (bottom - top || 1));
  paths = points.map((path) => path.map(([x, y]) => ({ x: WIDTH / 2 + (x - (left + right) / 2) * scale, y: HEIGHT / 2 + (y - (top + bottom) / 2) * scale })));
}
// A point of section i, and the direction to the right of the driving direction. progress: 0 to 1
function at(i, progress) {
  const path = paths[i], exact = progress * (path.length - 1), step = Math.min(Math.floor(exact), path.length - 2), rest = exact - step;
  const a = path[step], b = path[step + 1];
  return { x: a.x + (b.x - a.x) * rest, y: a.y + (b.y - a.y) * rest, angle: Math.atan2(b.y - a.y, b.x - a.x) + Math.PI / 2 };
}
function aside(i, progress, distance) {
  const { x, y, angle } = at(i, progress);
  return { x: x + Math.cos(angle) * distance, y: y + Math.sin(angle) * distance };
}
const across = (i, progress, className, width) => draw(through([aside(i, progress, -width / 2), aside(i, progress, width / 2)]), className);

function drawRoad(map, track) {
  $('road').replaceChildren();
  if (!map) { paths = []; return; }
  fit(map.sections);
  const road = ROAD * scale, edge = road + 12, end = map.closed ? ' Z' : '';
  const middle = through(paths.flat()) + end;
  draw(middle, 'verge', edge);
  map.sections.forEach((section, i) => { if (section.turn) draw(through(paths[i]), 'kerb', edge).style.strokeDasharray = '10 10'; });
  draw(middle, 'asphalt', road);
  map.sections.forEach(({ pieces }, i) => {
    for (let piece = 0; piece < pieces; piece++) across(i, piece / pieces, 'joint', road);
  });
  if (map.kind !== 'live' && track) drawLine(track.sections, road);
  map.sections.forEach((section, i) => {
    if (!section.start) return;
    across(i, 0, 'line', edge);
    const tip = aside(i, 0.62, 0), back = [aside(i, 0.38, -road * 0.2), aside(i, 0.38, road * 0.2)];   // where the cars go
    draw(through([back[0], tip, back[1]]), 'arrow');
  });
}

// The planned place in the lane, for every section a list of values from -1 (left) to 1 (right).
const lane = (road) => road * 0.28;   // how far from the middle the line is drawn
function drawLine(sections, road) {
  if (!sections.some((section) => section.line.some((place) => place !== 0))) return;
  const points = sections.flatMap(({ line }, i) => line.map((place, step) => aside(i, step / (line.length - 1), place * lane(road))));
  draw(`${through(points)} Z`, 'plan');
}

const LEGEND = {
  live: (pieces, map) => map.closed ? `Track found: ${pieces} pieces. One more lap to be sure` : `Live: ${pieces} ${pieces === 1 ? 'piece' : 'pieces'} found so far`,
  learned: (pieces, map, driving) => `The track ${driving ? 'being' : 'just'} driven: ${pieces} pieces`,
  last: (pieces) => `The last track: ${pieces} pieces. If you have rebuilt it, press "I changed the track"`,
};
function describe(map, driving) {
  if (!map) return 'The track shows up here piece by piece as soon as a car drives.';
  const pieces = map.sections.reduce((sum, section) => sum + section.pieces, 0);
  // cm; the app pulls the ends together, but then something is not exactly as it thinks
  const note = map.gap > 15 ? '. The ends did not meet exactly, so a curve may look a bit different' : '';
  return LEGEND[map.kind](pieces, map, driving) + note;
}

const markers = {};   // by car id
function placeCars(cars) {
  for (const [id, marker] of Object.entries(markers)) {
    if (!cars.some((car) => car.id === id)) { marker.remove(); delete markers[id]; }
  }
  for (const car of cars) {
    const marker = markers[car.id] ??= makeMarker(car);
    const { index, progress } = car.map.place;
    const { x, y } = aside(index, progress, (car.track?.place ?? 0) * lane(ROAD * scale));
    marker.style.transform = `translate(${x}px, ${y}px)`;
    if (!marker.isConnected) $('markers').append(marker);   // only now, or it would fly in from the corner
  }
}
function makeMarker(car) {
  const group = document.createElementNS(SVG, 'g'), circle = document.createElementNS(SVG, 'circle'), text = document.createElementNS(SVG, 'text');
  group.setAttribute('class', 'marker');
  circle.setAttribute('r', 15);
  circle.style.fill = colourOf(car);
  text.textContent = car.number;
  group.append(circle, text);
  return group;
}

function drawTable(sections, here) {
  $('sections').hidden = !sections;
  $('rows').replaceChildren(...(sections ?? []).map((section, i) => {
    const row = document.createElement('tr');
    row.classList.toggle('here', i === here);
    for (const value of [i + 1, section.tile, section.pieces, section.speed, section.limit ?? 'none yet']) {
      row.insertCell().textContent = value;
    }
    return row;
  }));
}

drawRoad(null);
open();
