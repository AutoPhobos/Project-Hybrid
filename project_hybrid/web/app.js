// Shows what the app reports, and sends button presses. All decisions are made in Python.
const $ = (id) => document.getElementById(id);
const IDLE = 'Put the car on the track and press Start.';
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
  const simulated = document.querySelector('[name=source]:checked').value === 'simulated';
  if (socket.readyState === WebSocket.OPEN) socket.send(JSON.stringify({ action, simulated, ...more }));
}
for (const action of ['start', 'stop', 'connect', 'disconnect', 'track_changed', 'reset_speeds']) $(action).onclick = () => send(action);
$('training').onchange = () => send('training', { mode: $('training').value });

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
  const connected = state.connection !== 'disconnected';
  $('start').disabled = state.driving || state.busy;
  $('stop').disabled = false;
  $('connect').disabled = connected || state.busy;
  $('disconnect').disabled = !connected;
  $('reset_speeds').disabled = $('track_changed').disabled = state.driving;
  $('training').disabled = state.driving || state.busy;
  when('training', [state.trainings, state.training], ([names, chosen]) => {
    $('training').replaceChildren(...names.map((name) => new Option(name, name, false, name === chosen)));
  });
  $('source').disabled = connected || state.busy;
  if (connected) document.querySelector(`[value=${state.simulated ? 'simulated' : 'real'}]`).checked = true;

  $('car').textContent = { disconnected: 'Not connected', connected: state.car, connecting: 'Connecting',
    reconnecting: 'Connection lost, reconnecting', disconnecting: 'Disconnecting' }[state.connection];
  $('battery').textContent = connected && state.battery_raw !== null
    ? `Battery about ${state.battery_percent}% (raw ${state.battery_raw})` : '';

  let status = IDLE;
  if (state.driving) status = MODES[state.mode] + (state.mode === 'racing' ? `, throttle ${state.throttle} of ${state.throttle_cap}` : '');
  else if (state.busy) status = state.events.at(-1);
  else if (state.stop_reason && !['dashboard closed', 'disconnect button'].includes(state.stop_reason)) status = `Stopped: ${state.stop_reason}`;
  if ($('status').textContent !== status) $('status').textContent = status;
  $('clock').textContent = state.running_lap === null ? '' : seconds(state.running_lap);

  when('laps', state.lap_times, (laps) => {
    $('no-laps').hidden = laps.length > 0;
    const best = Math.min(...laps);
    fill($('laps'), laps.toReversed(), (item, time, index) => {
      const label = document.createElement('span');
      label.textContent = `Lap ${laps.length - index}`;
      item.append(label, seconds(time));
      item.classList.toggle('best', laps.length > 1 && time === best);
    });
  });
  when('tiles', state.recent_tiles, (tiles) => {
    $('no-tiles').hidden = tiles.length > 0;
    fill($('tiles'), tiles.toReversed(), (item, text) => { item.textContent = text; });
  });
  when('events', state.events, (events) => fill($('events'), events.toReversed(), (item, text) => { item.textContent = text; }));
  $('log-file').textContent = state.log_file ? `Saved in logs/${state.log_file}` : '';

  const sections = state.track?.sections ?? null;
  when('road', sections?.map(({ straight, duration }) => [straight, duration]) ?? null, () => drawRoad(sections));
  when('table', [sections, state.track?.index], () => drawTable(sections, state.track?.index));
  placeCar(state.track);
}

// ---- Track drawing ----
// A loop where every section is as long as the car needed for it. Starts at the top left, clockwise.
const LOOP = 'M 250 50 H 550 A 200 200 0 0 1 550 450 H 250 A 200 200 0 0 1 250 50 Z';
const SVG = 'http://www.w3.org/2000/svg';
let loop, starts = [];   // starts[i]: where section i begins, 0 to 1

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
  const points = Array.from({ length: steps + 1 }, (_, i) => loop.getPointAtLength((from + (to - from) * i / steps) * length));
  return 'M ' + points.map(({ x, y }) => `${x.toFixed(1)} ${y.toFixed(1)}`).join(' L ');
}
// A line across the road.
function across(position, className, width) {
  const { x, y, angle } = at(position), dx = Math.cos(angle) * width / 2, dy = Math.sin(angle) * width / 2;
  draw(`M ${x - dx} ${y - dy} L ${x + dx} ${y + dy}`, className);
}
// Point on the loop, and the direction across the road.
function at(position) {
  const length = loop.getTotalLength(), d = ((position % 1) + 1) % 1 * length;
  const a = loop.getPointAtLength(d), b = loop.getPointAtLength((d + 1) % length);
  return { x: a.x, y: a.y, angle: Math.atan2(b.y - a.y, b.x - a.x) + Math.PI / 2 };
}

function drawRoad(sections) {
  $('road').replaceChildren();
  if (!sections) { loop = draw(LOOP, 'unknown'); return; }
  loop = draw(LOOP, 'verge');
  const total = sections.reduce((sum, section) => sum + section.duration, 0);
  let position = 0;
  starts = sections.map((section) => { const start = position; position += section.duration / total; return start; });
  starts.push(1);
  sections.forEach((section, i) => {
    if (!section.straight) draw(part(starts[i], starts[i + 1]), 'kerb').style.strokeDasharray = '12 12';
  });
  draw(LOOP, 'asphalt');
  draw(LOOP, 'centre');
  starts.slice(1, -1).forEach((start) => across(start, 'joint', 44));
  across(0, 'line', 58);
}

function placeCar(track) {
  const known = track && track.index !== null;
  $('marker').toggleAttribute('hidden', !known);
  if (!known) return;
  const from = starts[track.index], to = starts[track.index + 1];
  const { x, y } = at(from + (to - from) * track.progress);
  $('marker').style.transform = `translate(${x}px, ${y}px)`;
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
