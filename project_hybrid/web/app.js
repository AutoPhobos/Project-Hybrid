// Shows what the app reports, and sends button presses. All decisions are made in Python.
const $ = (id) => document.getElementById(id);
const IDLE = 'Put the car on the track and press Start.';
const COLOURS = ['#f4a800', '#105cbe', '#1f8a4c', '#d9468c', '#e6e8ea', '#6b4bb0'];   // by car number
const DARK = ['#105cbe', '#1f8a4c', '#6b4bb0'];   // these need white letters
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
    $('clock').textContent = '-';
    for (const button of document.querySelectorAll('header button, main button:not(#tools button)')) button.disabled = true;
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

// ---- The track: in 3D, or as a flat drawing if this computer can't show it ----
// Nothing above needs this part: Start, Stop and the spacebar work without it.
const HINTS = { overview: 'Scroll to zoom, drag to turn', top: 'Scroll to zoom, drag to move', follow: 'Scroll to zoom, drag to turn', onboard: 'Drag to look around', trackside: 'Scroll to zoom' };
let track = null;   // the 3D view or the drawing, as soon as it is ready
let camera = 'overview';
const portraits = {};   // pictures of the cars, by number

async function open3d() {
  const { createScene } = await import('./scene.js');
  $('scene').hidden = false;
  const scene = await createScene($('scene'), {
    onPick: (id) => { shownId = id; },
    onView: (name) => { camera = name; showTools(); },
    onLost: () => openDrawing('The graphics card has stopped the 3D view. Reload the page to get it back'),
  });
  if (track) return;
  track = scene;
  $('tools').hidden = false;
  showTools();
  redraw();
}
async function openDrawing(reason) {
  const { createDrawing } = await import('./drawing.js');
  $('scene').hidden = $('tools').hidden = true;
  $('drawing').removeAttribute('hidden');
  $('view-hint').textContent = reason;
  track = createDrawing($('drawing'));
  redraw();
}
function redraw() {   // show everything again with the next report
  for (const name of ['road', 'cars', 'lights']) delete changed[name];
  track.setPlan($('show-plan').checked);
}
function showTools() {
  $('view-hint').textContent = HINTS[camera];
  for (const button of document.querySelectorAll('[data-view]')) button.setAttribute('aria-pressed', button.dataset.view === camera);
}
// A mistake in the 3D view must never stop the rest of the page.
function onTrack(what) {
  if (!track) return;
  try { what(track); } catch (problem) {
    console.error(problem);
    if (track.setView) { track = null; openDrawing('The 3D view had a problem. Reload the page to get it back'); }
  }
}
for (const button of document.querySelectorAll('[data-view]')) button.onclick = () => onTrack((view) => view.setView(button.dataset.view));
$('zoom-in').onclick = () => onTrack((view) => view.zoom(1.3));
$('zoom-out').onclick = () => onTrack((view) => view.zoom(1 / 1.3));
$('zoom-reset').onclick = () => onTrack((view) => view.setView(camera));
$('show-plan').onchange = () => onTrack((view) => view.setPlan($('show-plan').checked));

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
  $('connect').hidden = connected;
  $('disconnect').hidden = !connected;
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
  const laps = shown?.lap_times ?? [];
  $('clock').textContent = typeof shown?.running_lap === 'number' ? seconds(shown.running_lap) : '-';
  $('lap').textContent = typeof shown?.running_lap === 'number' ? laps.length + 1 : '-';
  $('best').textContent = laps.length ? seconds(Math.min(...laps)) : '-';

  $('no-cars').hidden = cars.length > 0;
  const battle = state.mode === 'battle';
  when('cars', [driving || busy, shownId, battle, cars.map((car) => car.side), cars.map(({ id, selected, ...car }) => [id, selected, carState(car)])],
    () => drawCars(cars, driving || busy, battle));
  for (const label of document.querySelectorAll('.whose')) label.textContent = cars.length > 1 ? ` of car ${shown.number}` : '';

  when('laps', laps, () => {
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
  const lines = map && map.kind !== 'live' && sections ? sections.map(({ line }) => line) : null;
  if (track) when('road', [map && { ...map, place: null }, lines], () => onTrack((view) => view.setTrack(map, lines)));
  const legend = describe(map, shown?.driving);
  if ($('legend').textContent !== legend) $('legend').textContent = legend;
  when('best-laps', Object.entries(shown?.track?.best_laps ?? {}), (laps) => {
    $('best-laps').hidden = laps.length === 0;
    $('best-laps').textContent = `Best lap with each line: ${laps.map(([name, time]) => `${name} ${seconds(time)}`).join('; ')}`;
  });
  when('table', [sections, shown?.track?.index, state.throttle_cap_range[1]], () => drawTable(sections, shown?.track?.index, state.throttle_cap_range[1]));
  // Only cars with the same pieces have a place on this track.
  const fits = (car) => map && car.map?.place && car.map.tiles.join() === map.tiles.join();
  onTrack((view) => view.setCars(cars.map((car) => ({ id: car.id, number: car.number, colour: colourOf(car), place: fits(car) ? car.map.place : null, lane: car.track?.place ?? 0 }))));
  onTrack((view) => view.watch?.(shownId));
  when('lights', state.battle.countdown, (on) => onTrack((view) => view.setLights?.(on)));
  when('watch', [cars.length > 1, shownId, cars.map(({ id, number }) => [id, number])], () => {
    $('watch').hidden = cars.length < 2;
    $('watch').replaceChildren(...cars.map((car) => {
      const button = Object.assign(document.createElement('button'), { textContent: `Car ${car.number}`, onclick: () => { shownId = car.id; } });
      button.setAttribute('aria-pressed', car.id === shownId);
      return button;
    }));
  });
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
      item.append(badge({ number }), place === 0 ? `lap ${lap} of ${battle.laps}` : `${gap} cm behind`);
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
function badge(car) {
  const element = Object.assign(document.createElement('span'), { className: 'number', textContent: car.number }), colour = colourOf(car);
  Object.assign(element.style, { background: colour, color: DARK.includes(colour) ? '#fff' : '#15181c' });
  return element;
}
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
    const plate = Object.assign(document.createElement('div'), { className: 'plate' });
    onTrack((view) => { if (view.portrait) portraits[car.number] ??= view.portrait(car.number, colourOf(car)); });
    if (portraits[car.number]) plate.append(Object.assign(document.createElement('img'), { src: portraits[car.number], alt: '' }));
    const about = document.createElement('div');
    const name = Object.assign(document.createElement('button'), { className: 'name', title: 'Show the laps, log and speeds of this car' });
    name.append(badge(car), car.name);
    name.onclick = () => { shownId = car.id; };
    about.append(name, Object.assign(document.createElement('small'), { textContent: carState(car) }));
    if (battle) {
      const text = car.side === null ? 'Steering test' : `Steering test again (${car.side.toFixed(1)} cm)`;
      const test = Object.assign(document.createElement('button'), { className: 'test', textContent: text, disabled: locked });
      test.onclick = () => send('steering_test', { car: car.id });
      about.append(test);
    }
    item.append(tick, plate, about);
    item.classList.toggle('shown', car.id === shownId && cars.length > 1);
  });
}

// ---- Text about the track ----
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

function drawTable(sections, here, most) {
  $('sections').hidden = !sections;
  $('rows').replaceChildren(...(sections ?? []).map(({ tile, pieces, speed, limit }, i) => {
    const row = document.createElement('tr'), head = Object.assign(document.createElement('th'), { scope: 'row', textContent: i + 1 });
    row.classList.toggle('here', i === here);
    row.append(head);
    for (const value of [tile, pieces]) row.insertCell().textContent = value;
    const box = document.createElement('div'), bar = document.createElement('span'), part = (value) => `${Math.min(100, value / most * 100)}%`;
    box.className = 'throttle'; bar.className = 'bar';
    bar.append(document.createElement('i')); bar.firstChild.style.width = part(speed);
    if (limit !== null) { bar.append(document.createElement('u')); bar.lastChild.style.left = part(limit); }
    box.append(Object.assign(document.createElement('b'), { textContent: speed }), bar);
    row.insertCell().append(box);
    row.insertCell().textContent = limit ?? 'none yet';
    return row;
  }));
}

open();
open3d().catch((problem) => {
  console.error(problem);
  openDrawing(/webgl/i.test(problem) ? 'Flat drawing: this browser has no WebGL for the 3D view' : 'Flat drawing: the 3D view could not start');
});
