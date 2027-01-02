// The 3D view: light, cameras, and the cars on the track. It only shows what the app reports.
import * as THREE from './vendor/three.js';
import { Track, TOP, LANE } from './track3d.js';
import { Scenery, makeSky, GROUND, HAZE, BAYS, BAY, PADDOCK } from './scenery.js';
import { loadCar } from './car3d.js';

const DELAY = 160;       // ms; the cars are shown this much late, so that they move smoothly between two reports
const JUMP = 6;          // units; further than this between two reports: put the car there at once
const clamp = (x, low, high) => Math.min(high, Math.max(low, x)), mix = (a, b, t) => a + (b - a) * t;
const ease = (t) => t * t * (3 - 2 * t), between = (angle) => Math.atan2(Math.sin(angle), Math.cos(angle));

// Where every camera starts. az: around, el: how high (both in radians)
const VIEWS = {
  overview: { az: 0.2, el: 0.66, zoom: [0.6, 9] },
  top: { az: 0, el: 1.5695, zoom: [0.7, 9] },
  follow: { az: 0.32, el: 0.25, zoom: [0.45, 2.6] },
  onboard: { az: 0, el: 0, zoom: [0.7, 2.6] },
  trackside: { az: 0, el: 0, zoom: [0.5, 3] },
};
// Weak graphics: pixels per screen pixel and size of the shadow picture go down until it runs smoothly.
const QUALITY = [[2, 4096], [1.25, 2048], [0.9, 2048], [0.55, 1024], [0.35, 512]];

// onPick(id): a car was clicked. onView(name): another camera. onLost(): the graphics card gave up
export async function createScene(canvas, { onPick, onView, onLost }) {
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true, powerPreference: 'high-performance' });
  renderer.toneMapping = THREE.NeutralToneMapping; renderer.toneMappingExposure = 1.04;
  renderer.shadowMap.enabled = true; renderer.shadowMap.type = THREE.PCFShadowMap;
  canvas.addEventListener('webglcontextlost', onLost);
  const makeCar = await loadCar();

  const scene = new THREE.Scene();
  scene.background = new THREE.Color(HAZE); scene.fog = new THREE.Fog(HAZE, 30, 80);
  const sky = makeSky(), mirror = new THREE.PMREMGenerator(renderer), studioLight = mirror.fromScene(new THREE.RoomEnvironment(), 0.03).texture;
  scene.environment = mirror.fromScene(sky.surroundings, 0.01).texture; scene.environmentIntensity = 0.8;
  const sun = new THREE.DirectionalLight('#fff0dc', 3.1);
  sun.castShadow = true; sun.shadow.radius = 3; sun.shadow.bias = -0.0006; sun.shadow.normalBias = 0.03; sun.shadow.mapSize.setScalar(QUALITY[0][1]);
  const track = new Track(), scenery = new Scenery();
  scene.add(sun, sun.target, sky.dome, scenery.group, track.group);

  const cars = new Map();   // by id
  // ---- The place that the cameras look at ----
  const EMPTY = { left: -6, right: 6, back: -3, front: 3 };
  let box = EMPTY, outline = [], posts = [], paths = [];
  const centre = new THREE.Vector3();
  // A tall track is seen from the side, because the picture is wide.
  const turned = () => (box.front - box.back > (box.right - box.left) * 1.15 ? Math.PI / 2 : 0);
  function measure() {
    box = track.way?.box() ?? EMPTY;
    const [w, d] = [box.right - box.left, box.front - box.back], reach = Math.hypot(w, d) / 2 + 4.5;
    outline = track.way ? track.way.poses.filter((_, i) => i % 6 === 0).flatMap(({ s }) => [track.way.at(s, -1), track.way.at(s, 1)]) : [{ x: box.left, z: box.back }, { x: box.right, z: box.front }];
    centre.set((box.left + box.right) / 2, 0, (box.back + box.front) / 2);
    sun.target.position.copy(centre); sun.position.set(centre.x - reach * 0.75, reach * 1.35, centre.z + reach * 0.85);
    Object.assign(sun.shadow.camera, { left: -reach, right: reach, top: reach, bottom: -reach, near: 0.5, far: reach * 4 });
    sun.shadow.camera.updateProjectionMatrix();
    Object.assign(scene.fog, { near: Math.max(30, reach * 4), far: Math.max(80, reach * 10) });
    scenery.build(track.way, box, VIEWS.overview.az + turned());
    for (const car of cars.values()) car.parked = false;   // the car park has moved, too
    posts = track.way ? trackside(track.way) : [[centre.x, 0.8, box.front + 3]];
  }

  // ---- The cars ----
  let parked = 0;
  function addCar({ id, number, colour }) {
    const car = { ...makeCar(number, colour), id, number, colour, reports: [], s: null, lane: 0, x: 0, z: 0, angle: 0 };
    scene.add(car.group); cars.set(id, car);
    return car;
  }
  function park(car, place) {   // next to the track: the app has not seen it on the track yet
    Object.assign(car, { s: null, x: centre.x + (place + Math.max(0, Math.floor((BAYS - parked) / 2)) - (BAYS - 1) / 2) * BAY, z: box.front + PADDOCK, angle: -1.05 });
    car.group.position.set(car.x, GROUND + 0.006, car.z); car.group.rotation.y = -car.angle;
  }
  // list: [{id, number, colour, place: {index, progress} or null, lane}], ten times a second
  function setCars(list, now = performance.now()) {
    for (const [id, car] of cars) if (!list.some((item) => item.id === id)) { scene.remove(car.group); car.dispose(); cars.delete(id); wake(); }
    for (const item of list) {
      let car = cars.get(item.id);
      if (car && (car.number !== item.number || car.colour !== item.colour)) { scene.remove(car.group); car.dispose(); car = null; }
      car ??= (wake(), addCar(item));
      if (!item.place || !track.way) { continue; }
      const { way } = track, last = car.reports.at(-1);
      let s = way.place(item.place.index, item.place.progress);
      if (last && way.closed) s += Math.round((last.s - s) / way.length) * way.length;   // count on over start/finish
      if (last && Math.abs(s - last.s) > JUMP) car.reports = [], car.s = null;
      const lane = track.shown(item.lane, item.place) * LANE;
      if (!last || s !== last.s || lane !== last.lane) wake();
      car.reports.push({ time: now, s, lane });
      if (car.reports.length > 12) car.reports.shift();
    }
    const waiting = [...cars.values()].filter((car) => !car.reports.length);
    if (waiting.length !== parked || waiting.some((car) => car.s !== null || !car.parked)) { parked = waiting.length; waiting.forEach((car, i) => { park(car, i); car.parked = true; }); wake(); }
    if (view.car === null || !cars.has(view.car)) view.car = cars.keys().next().value ?? null;
  }
  function move(car, now, dt) {
    const { reports } = car;
    if (!reports.length || !track.way) return;
    const time = now - DELAY;
    let i = reports.length - 1;
    while (i > 0 && reports[i - 1].time > time) i--;
    const b = reports[i], a = reports[i - 1] ?? b, t = b.time > a.time ? clamp((time - a.time) / (b.time - a.time), 0, 1) : 1;
    const s = Math.max(mix(a.s, b.s, t), car.s ?? -Infinity), before = car.s ?? s;   // a small correction never drives backwards
    car.s = s; car.parked = false;
    car.lane = before === s && !dt ? b.lane : mix(car.lane, mix(a.lane, b.lane, t), dt ? 1 - Math.exp(-dt * 8) : 1);
    const here = track.way.at(s, car.lane), ahead = track.way.at(s + 0.3), behind = track.way.at(s - 0.3);
    const sideways = s > before ? Math.atan(clamp((car.lane - (car.was ?? car.lane)) / (s - before), -0.5, 0.5)) : car.sideways ?? 0;
    car.was = car.lane; car.sideways = mix(car.sideways ?? 0, sideways, 0.2);
    Object.assign(car, { x: here.x, z: here.z, angle: here.angle + car.sideways });
    car.group.position.set(car.x, TOP + 0.004, car.z); car.group.rotation.y = -car.angle;
    const steer = clamp(-between(ahead.angle - behind.angle) * 0.8, -0.4, 0.4);
    for (const wheel of car.wheels) { wheel.spin.rotation.z -= (s - before) / wheel.radius; if (wheel.steers) wheel.hub.rotation.y = steer; }
    car.body.rotation.x = mix(car.body.rotation.x, s > before ? -steer * 0.05 : 0, 0.1);
    if (i < reports.length - 1 || s < reports.at(-1).s - 0.001) wake();
  }

  // ---- Cameras ----
  const camera = new THREE.PerspectiveCamera(30, 2, 0.05, 900);
  const view = { name: 'overview', car: null, az: VIEWS.overview.az, el: VIEWS.overview.el, zoom: 1, pan: new THREE.Vector3(), blend: 1, from: null, heading: 0, post: 0 };
  const calmed = { az: view.az, el: view.el, zoom: 1, pan: new THREE.Vector3(), centre: new THREE.Vector3() };
  const goal = { eye: new THREE.Vector3(), at: new THREE.Vector3(), fov: 30 }, seen = { eye: new THREE.Vector3(0, 8, 12), at: new THREE.Vector3(), fov: 30 };
  const around = (at, az, el, far) => goal.eye.set(at.x + far * Math.cos(el) * Math.sin(az), at.y + far * Math.sin(el), at.z + far * Math.cos(el) * Math.cos(az));
  function distance(az, el) {   // so far away that the whole track is in the picture, and the cars next to it
    const half = Math.tan(goal.fov * Math.PI / 360), wide = half * camera.aspect * 0.93, high = half * 0.95, waiting = parked ? [-1, 1].map((side) => ({ x: centre.x + side * (parked + 1) * BAY / 2, z: box.front + PADDOCK + 0.5 })) : [];
    let far = 6;
    for (const { x, z } of [...outline, ...waiting]) {
      const [dx, dz] = [x - centre.x, z - centre.z], right = dx * Math.cos(az) - dz * Math.sin(az), flat = dx * Math.sin(az) + dz * Math.cos(az);
      const up = -flat * Math.sin(el), toward = flat * Math.cos(el);
      far = Math.max(far, toward + Math.abs(right) / wide, toward + (up > 0 ? up + 0.8 : -up + 0.9) / high);
    }
    return far;
  }
  function look(dt) {
    const soft = dt ? 1 - Math.exp(-dt * 9) : 1, car = cars.get(view.car);
    for (const key of ['az', 'el', 'zoom']) calmed[key] = mix(calmed[key], view[key], soft);
    calmed.pan.lerp(view.pan, soft); calmed.centre.lerp(centre, dt ? 1 - Math.exp(-dt * 3) : 1);
    const name = car ? view.name : view.name === 'top' ? 'top' : 'overview';
    if (name === 'overview' || name === 'top') {
      goal.fov = 30; goal.at.copy(calmed.centre).add(calmed.pan);
      const az = calmed.az + turned(), far = distance(az, calmed.el) / calmed.zoom;
      goal.far = mix(goal.far ?? far, far, dt ? 1 - Math.exp(-dt * 6) : 1);
      around(goal.at, az, calmed.el, goal.far);
    } else if (name === 'follow') {
      view.heading += between(car.angle - view.heading) * (dt ? 1 - Math.exp(-dt * 3.5) : 1);
      goal.fov = 36; goal.at.set(car.x, 0.25, car.z);
      around(goal.at, calmed.az - view.heading - Math.PI / 2, calmed.el, 4.1 / calmed.zoom * Math.max(1, 1.5 / camera.aspect));
    } else if (name === 'onboard') {
      const angle = car.angle - calmed.az;
      goal.eye.set(car.x - Math.cos(car.angle) * 0.06, TOP + 0.415, car.z - Math.sin(car.angle) * 0.06);
      goal.at.set(goal.eye.x + Math.cos(angle) * 3, goal.eye.y - 0.52 + calmed.el * 3, goal.eye.z + Math.sin(angle) * 3);
      goal.fov = clamp(64 / calmed.zoom, 20, 85);
    } else {
      const far = (post) => Math.hypot(post[0] - car.x, post[2] - car.z);
      posts.forEach((post, i) => { if (!posts[view.post] || far(post) < far(posts[view.post]) * 0.8) view.post = i; });
      goal.eye.set(...posts[view.post]); goal.at.lerp(new THREE.Vector3(car.x, 0.2, car.z), dt && view.blend >= 1 ? 1 - Math.exp(-dt * 12) : 1);
      goal.fov = clamp(2 * Math.atan(1.5 / Math.max(1.5, far(posts[view.post]))) * 180 / Math.PI / calmed.zoom * Math.max(1, 1.6 / camera.aspect), 6, 70);
    }
    if (view.blend < 1) {   // fly from the old camera to the new one
      view.blend = Math.min(1, view.blend + (dt || 1) / 1.1);
      const t = ease(view.blend);
      seen.eye.lerpVectors(view.from.eye, goal.eye, t); seen.at.lerpVectors(view.from.at, goal.at, t); seen.fov = mix(view.from.fov, goal.fov, t);
      wake();
    } else { seen.eye.copy(goal.eye); seen.at.copy(goal.at); seen.fov = goal.fov; }
    if (Math.abs(calmed.zoom - view.zoom) + Math.abs(calmed.az - view.az) + Math.abs(calmed.el - view.el) + calmed.pan.distanceTo(view.pan) + calmed.centre.distanceTo(centre) > 0.002) wake();
    camera.position.copy(seen.eye); camera.fov = seen.fov;
    camera.near = name === 'onboard' ? 0.05 : clamp(seen.eye.distanceTo(seen.at) * 0.04, 0.05, 2);   // thin layers flicker if this is too small
    if (name === 'top' && view.blend >= 1) { const az = calmed.az + turned(); camera.up.set(-Math.sin(az), 0, -Math.cos(az)); } else camera.up.set(0, 1, 0);
    camera.lookAt(seen.at); camera.updateProjectionMatrix();
  }
  const still = matchMedia('(prefers-reduced-motion: reduce)');
  function setView(name, car = view.car) {
    const { az, el } = VIEWS[name];
    view.from = { eye: seen.eye.clone(), at: seen.at.clone(), fov: seen.fov };
    Object.assign(view, { name, car, az, el, zoom: 1, blend: still.matches ? 1 : 0, heading: cars.get(car)?.angle ?? 0 }); view.pan.set(0, 0, 0);
    Object.assign(calmed, { az, el, zoom: 1 }); calmed.pan.set(0, 0, 0); goal.far = undefined;
    onView(name); wake();
  }
  function zoom(factor) { view.zoom = clamp(view.zoom * factor, ...VIEWS[view.name].zoom); wake(); }

  // ---- Mouse and fingers ----
  function pan(dx, dy) {
    const size = 2 * Math.tan(seen.fov * Math.PI / 360) * seen.eye.distanceTo(seen.at) / canvas.clientHeight, az = view.az + turned(), y = dy / Math.max(0.35, Math.sin(view.el));
    const [w, d] = [(box.right - box.left) / 2 + 3, (box.front - box.back) / 2 + 3];
    view.pan.x = clamp(view.pan.x - (dx * Math.cos(az) + y * Math.sin(az)) * size, -w, w);
    view.pan.z = clamp(view.pan.z - (y * Math.cos(az) - dx * Math.sin(az)) * size, -d, d);
  }
  const fingers = new Map();
  let moved = 0;
  canvas.addEventListener('pointerdown', (event) => { canvas.setPointerCapture(event.pointerId); fingers.set(event.pointerId, [event.clientX, event.clientY]); if (fingers.size === 1) moved = 0; });
  canvas.addEventListener('pointermove', (event) => {
    const finger = fingers.get(event.pointerId);
    if (!finger) return;
    const dx = event.clientX - finger[0], dy = event.clientY - finger[1], spread = () => { const [a, b] = [...fingers.values()]; return Math.hypot(a[0] - b[0], a[1] - b[1]); };
    const before = fingers.size === 2 ? spread() : 0;
    finger[0] = event.clientX; finger[1] = event.clientY; moved += Math.abs(dx) + Math.abs(dy);
    if (fingers.size === 2) { if (before > 10) zoom(spread() / before); if (view.name === 'overview' || view.name === 'top') pan(dx / 2, dy / 2); }
    else if (view.name === 'top' || (view.name === 'overview' && (event.buttons & 2 || event.shiftKey))) pan(dx, dy);
    else if (view.name === 'onboard') { view.az = clamp(view.az + dx * 0.004, -2.4, 2.4); view.el = clamp(view.el + dy * 0.002, -0.3, 0.35); }
    else if (view.name !== 'trackside') { view.az -= dx * 0.006; view.el = clamp(view.el + dy * 0.005, 0.07, 1.5); }
    wake();
  });
  const ray = new THREE.Raycaster();
  canvas.addEventListener('pointerup', (event) => {
    if (!fingers.delete(event.pointerId) || moved > 6) return;
    const { left, top, width, height } = canvas.getBoundingClientRect();
    ray.setFromCamera(new THREE.Vector2((event.clientX - left) / width * 2 - 1, 1 - (event.clientY - top) / height * 2), camera);
    const near = [...cars.values()].map((car) => [ray.ray.distanceToPoint(car.group.position), car.id]).sort((a, b) => a[0] - b[0])[0];
    if (near && near[0] < 0.55) { onPick(near[1]); setView('follow', near[1]); }
  });
  canvas.addEventListener('pointercancel', (event) => fingers.delete(event.pointerId));
  canvas.addEventListener('contextmenu', (event) => event.preventDefault());
  canvas.addEventListener('wheel', (event) => { event.preventDefault(); zoom(Math.exp(-clamp(event.deltaY * (event.deltaMode ? 30 : 1), -240, 240) * 0.0016)); }, { passive: false });

  // ---- Drawing. Nothing is drawn while nothing moves. ----
  let frame = 0, last = 0, level = 0, frames = 0, spent = 0, worst = 0;
  document.addEventListener('visibilitychange', () => { last = 0; });   // a hidden page draws nothing, but is not slow
  function wake() { if (!frame) frame = requestAnimationFrame(draw); }
  function size() {
    const [width, height] = [canvas.clientWidth || 800, canvas.clientHeight || 400];
    renderer.setPixelRatio(Math.min(devicePixelRatio || 1, QUALITY[level][0])); renderer.setSize(width, height, false);
    camera.aspect = width / height; wake();
  }
  function judge(ms) {
    frames++; spent += ms; worst = Math.max(worst, ms);
    if (frames < (spent - worst > 600 ? 3 : 24)) return;
    const mean = (spent - worst) / (frames - 1);   // one slow picture alone does not count
    frames = spent = worst = 0;
    if (mean < 30 || level === QUALITY.length - 1) return;
    level = Math.min(QUALITY.length - 1, level + (mean > 120 ? 2 : 1));
    sun.shadow.mapSize.setScalar(QUALITY[level][1]); sun.shadow.normalBias = 0.03 * Math.min(4, 4096 / QUALITY[level][1]);
    sun.shadow.map?.dispose(); sun.shadow.map = null; scenery.setDetail(level < 3); size();
  }
  function draw(now) {
    frame = 0;
    if (last) judge(now - last);
    const dt = last ? Math.min(0.1, (now - last) / 1000) : 0.016;
    for (const car of cars.values()) move(car, performance.now(), dt);
    look(dt); renderer.render(scene, camera);
    last = frame ? now : 0;
  }

  // ---- A picture of one car for the list ----
  const studio = new THREE.Scene(), lens = new THREE.PerspectiveCamera(14, 2, 0.1, 30), lamp = new THREE.DirectionalLight('#ffffff', 2);
  studio.environment = studioLight; lamp.position.set(1, 3, 2.5); studio.add(lamp);
  lens.position.set(1.66, 0.66, 1.66); lens.lookAt(0.01, 0.14, 0);
  function portrait(number, colour) {
    const car = makeCar(number, colour);
    renderer.shadowMap.autoUpdate = false; studio.add(car.group); renderer.setPixelRatio(2); renderer.setSize(240, 120, false); renderer.render(studio, lens);
    const url = canvas.toDataURL('image/png');
    renderer.shadowMap.autoUpdate = true; studio.remove(car.group); car.dispose(); size(); look(0); renderer.render(scene, camera);
    return url;
  }

  new ResizeObserver(size).observe(canvas);
  measure(); calmed.centre.copy(centre); size(); look(0);
  return {
    setCars, setView, zoom, portrait,
    // map: see Session map in the snapshot, or null. lines: the planned places for every section, or null
    setTrack(map, lines) {
      const before = track.way, old = paths;
      paths = map ? map.sections.map(({ path }) => JSON.stringify(path)) : [];
      track.build(map, lines);
      const grown = before && map && before.closed === map.closed && old.every((path, i) => path === paths[i]);   // the same, or longer
      if (!grown) for (const car of cars.values()) Object.assign(car, { reports: [], s: null, parked: false });
      if (!grown || old.length !== paths.length) measure();
      if (!before) calmed.centre.copy(centre);
      wake();
    },
    setLights(on) { track.setLights(on); wake(); },
    setPlan(visible) { track.setPlan(visible); wake(); },
    watch(id) {
      if (!cars.has(id) || view.car === id) return;
      if (view.name === 'overview' || view.name === 'top') view.car = id; else setView(view.name, id);
    },
  };
}

// Places for the trackside cameras: on the outside of curves, and not too close to another part of the track
function trackside(way) {
  const posts = [];
  for (const { from, to, turn } of way.sections) {
    const side = (turn > 0 ? -1 : 1) * 2.3, spot = way.at((from + to) / 2, side);
    if (way.poses.every((pose) => Math.hypot(pose.x - spot.x, pose.z - spot.z) > 1.7)) posts.push([spot.x, turn ? 0.6 : 0.8, spot.z]);
  }
  const first = way.at(0, 2.3);
  return posts.length ? posts : [[first.x, 0.8, first.z]];
}
