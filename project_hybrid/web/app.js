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

const sendBattle = () => send('battle', { on: document.querySelector('[name=mode]:checked').value === 'battle', laps: Number($('battle-laps').value) });
$('battle-laps').onchange = sendBattle;
for (const radio of document.querySelectorAll('[name=mode]')) radio.onchange = sendBattle;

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
  when('cars', [driving || busy, shownId, state.battle.chosen, cars.map((car) => car.side), cars.map(({ id, selected, ...car }) => [id, selected, carState(car)])],
    () => drawCars(cars, driving || busy, state.battle.chosen));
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
  when('road', sections?.map(({ straight, duration, turn, line }) => [straight, duration, turn, line]) ?? null, () => drawRoad(sections));
  when('best-laps', Object.entries(shown?.track?.best_laps ?? {}), (laps) => {
    $('best-laps').hidden = laps.length === 0;
    $('best-laps').textContent = `Best lap with each line: ${laps.map(([name, time]) => `${name} ${seconds(time)}`).join('; ')}`;
  });
  when('table', [sections, shown?.track?.index], () => drawTable(sections, shown?.track?.index));
  // Only cars on the same layout can be shown on this drawing.
  const tiles = (car) => car.track?.sections.map((section) => section.tile).join();
  placeCars(sections ? cars.filter((car) => car.track && car.track.index !== null && tiles(car) === tiles(shown)) : []);
}

// ---- Battle ----
function showBattle({ battle, cars, driving, busy }) {
  $('mode').disabled = $('battle-laps').disabled = driving || busy;
  document.querySelector(`[name=mode][value=${battle.chosen ? 'battle' : 'training'}]`).checked = true;
  $('laps-label').hidden = $('grid-hint').hidden = !battle.chosen;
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
    const { phase, result, overtakes } = state.battle;
    const passes = `${overtakes} overtaking ${overtakes === 1 ? 'move' : 'moves'}`;
    if (result) return `${result}. ${passes}`;
    if (state.driving) return `${BATTLE[phase]}. ${passes}`;
  }
  if (shown?.mode) {
    const which = state.cars.length > 1 ? `Car ${shown.number}: ` : '';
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
// A loop where every section is as long as the car needed for it. It starts at the top, and goes
// clockwise, or the other way round if the car turns left more than right. So the inside of most
// curves is the inside of the drawing.
const LOOP = 'M 250 50 H 550 A 200 200 0 0 1 550 450 H 250 A 200 200 0 0 1 250 50 Z';
const SVG = 'http://www.w3.org/2000/svg';
const TOP = 300;   // length of the straight at the top
let loop, leftward = false, starts = [];   // starts[i]: where section i begins, 0 to 1

function draw(path, className) {
  const element = document.createElementNS(SVG, 'path');
  element.setAttribute('d', path);
  element.setAttribute('class', className);
  $('road').append(element);
  return element;
}
// One part of the loop, as a list of points.
function part(from, to) {
  const length = loop.getTotalLength(), steps = Math.max(2, Math.ceil((to - from) * length / 5));
  const points = Array.from({ length: steps + 1 }, (_, i) => at(from + (to - from) * i / steps));
  return 'M ' + points.map(({ x, y }) => `${x.toFixed(1)} ${y.toFixed(1)}`).join(' L ');
}
// A line across the road.
function across(position, className, width) {
  const { x, y, angle } = at(position), dx = Math.cos(angle) * width / 2, dy = Math.sin(angle) * width / 2;
  draw(`M ${x - dx} ${y - dy} L ${x + dx} ${y + dy}`, className);
}
// Point on the loop, and the direction across the road.
function at(position) {
  const length = loop.getTotalLength();
  const point = (d) => loop.getPointAtLength((((leftward ? TOP - d : d) % length) + length) % length);
  const a = point(position * length), b = point(position * length + 1);
  return { x: a.x, y: a.y, angle: Math.atan2(b.y - a.y, b.x - a.x) + Math.PI / 2 };
}

function drawRoad(sections) {
  $('road').replaceChildren();
  if (!sections) { loop = draw(LOOP, 'unknown'); return; }
  loop = draw(LOOP, 'verge');
  leftward = sections.reduce((sum, { turn, duration }) => sum + turn * duration, 0) < 0;
  const total = sections.reduce((sum, section) => sum + section.duration, 0);
  let position = 0;
  starts = sections.map((section) => { const start = position; position += section.duration / total; return start; });
  starts.push(1);
  sections.forEach((section, i) => {
    if (!section.straight) draw(part(starts[i], starts[i + 1]), 'kerb').style.strokeDasharray = '12 12';
  });
  draw(LOOP, 'asphalt');
  draw(LOOP, 'centre');
  drawLine(sections);
  starts.slice(1, -1).forEach((start) => across(start, 'joint', 44));
  across(0, 'line', 58);
}

// The planned place in the lane, for every section a list of values from -1 (left) to 1 (right).
const LANE = 13;   // how far from the middle the line is drawn
function drawLine(sections) {
  if (!sections.some((section) => section.line.some((place) => place !== 0))) return;
  const points = sections.flatMap(({ line }, i) => line.map((place, step) => {
    const { x, y, angle } = at(starts[i] + (starts[i + 1] - starts[i]) * step / (line.length - 1));
    return `${(x + Math.cos(angle) * place * LANE).toFixed(1)} ${(y + Math.sin(angle) * place * LANE).toFixed(1)}`;
  }));
  draw(`M ${points.join(' L ')} Z`, 'plan');
}

const markers = {};   // by car id
function placeCars(cars) {
  for (const [id, marker] of Object.entries(markers)) {
    if (!cars.some((car) => car.id === id)) { marker.remove(); delete markers[id]; }
  }
  for (const car of cars) {
    const marker = markers[car.id] ??= makeMarker(car);
    const from = starts[car.track.index], to = starts[car.track.index + 1];
    const { x, y, angle } = at(from + (to - from) * car.track.progress);
    const aside = car.track.place * LANE;
    marker.style.transform = `translate(${x + Math.cos(angle) * aside}px, ${y + Math.sin(angle) * aside}px)`;
    if (!marker.isConnected) $('markers').append(marker);   // only now, or it would fly in from the corner
  }
}
function makeMarker(car) {
  const group = document.createElementNS(SVG, 'g'), circle = document.createElementNS(SVG, 'circle'), text = document.createElementNS(SVG, 'text');
  group.setAttribute('class', 'marker');
  circle.setAttribute('r', 17);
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
