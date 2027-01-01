// Builds the track in 3D from the map that the app sends. One unit is 10 cm.
import * as THREE from './vendor/three.js';

export const TOP = 0.07;      // height of the road above the floor
export const HALF = 0.75;     // half the road. The real width is not measured
export const LANE = 0.42;     // how far to the side a car drives when its place is 1 or -1
const EDGE = 0.95;            // the road with its kerbs
const FINER = 4;              // points between two points of the map
const BLOCKS = 8;             // kerb blocks per piece
const clamp = (x, low, high) => Math.min(high, Math.max(low, x)), mix = (a, b, t) => a + (b - a) * t;

// ---- The middle of the road ----
// Turns the points of the map into one smooth way, and finds any place on it.
export class Way {
  constructor(map) {
    this.closed = map.closed;
    this.sections = [];     // start and length of every section
    const points = [], owner = [];
    map.sections.forEach(({ path }, i) => path.slice(i ? 1 : 0).forEach(([x, y]) => { points.push([x / 10, y / 10]); owner.push(i); }));
    const last = points.length - 1, ring = this.closed;
    const point = (i) => (ring ? points[((i % last) + last) % last] : points[clamp(i, 0, last)]);
    this.poses = [];
    let s = 0;
    for (let i = 0; i < last; i++) {
      const [a, b, c, d] = [point(i - 1), point(i), point(i + 1), point(i + 2)];
      for (let k = 0; k < FINER; k++) this.#add(a, b, c, d, k / FINER, owner[i + 1]);
    }
    this.#add(point(last - 2), point(last - 1), ring ? point(0) : points[last], point(last + 1), 1, owner[last]);
    for (let i = 1; i < this.poses.length; i++) {
      const p = this.poses[i - 1], q = this.poses[i];
      s += Math.hypot(q.x - p.x, q.z - p.z); q.s = s;
    }
    this.length = s;
    map.sections.forEach((section, i) => {
      const mine = this.poses.filter((pose) => pose.section === i), from = i ? this.sections[i - 1].to : 0;
      const next = this.poses[this.poses.indexOf(mine.at(-1)) + 1];
      this.sections.push({ from, to: next ? next.s : s, pieces: section.pieces, turn: section.turn, start: section.start });
    });
  }

  #add(a, b, c, d, t, section) {   // a Catmull-Rom curve through b and c
    const at = (k) => 0.5 * (2 * b[k] + (c[k] - a[k]) * t + (2 * a[k] - 5 * b[k] + 4 * c[k] - d[k]) * t * t + (3 * b[k] - a[k] - 3 * c[k] + d[k]) * t ** 3);
    const slope = (k) => 0.5 * (c[k] - a[k] + 2 * (2 * a[k] - 5 * b[k] + 4 * c[k] - d[k]) * t + 3 * (3 * b[k] - a[k] - 3 * c[k] + d[k]) * t * t);
    this.poses.push({ x: at(0), z: at(1), angle: Math.atan2(slope(1), slope(0)), s: 0, section });
  }

  // The place s on the way, and side to the right of the driving direction
  at(s, side = 0) {
    s = this.closed ? ((s % this.length) + this.length) % this.length : clamp(s, 0, this.length);
    let low = 0, high = this.poses.length - 2;
    while (low < high) { const middle = (low + high + 1) >> 1; if (this.poses[middle].s <= s) low = middle; else high = middle - 1; }
    const p = this.poses[low], q = this.poses[low + 1], t = (s - p.s) / (q.s - p.s || 1);
    const turn = Math.atan2(Math.sin(q.angle - p.angle), Math.cos(q.angle - p.angle)), angle = p.angle + turn * t;
    return { x: mix(p.x, q.x, t) - Math.sin(angle) * side, z: mix(p.z, q.z, t) + Math.cos(angle) * side, angle };
  }

  // Where progress (0 to 1) in section i is on the way
  place(i, progress) {
    const section = this.sections[i];
    return section ? mix(section.from, section.to, progress) : 0;
  }

  box() {
    const xs = this.poses.map((p) => p.x), zs = this.poses.map((p) => p.z);
    return { left: Math.min(...xs) - EDGE, right: Math.max(...xs) + EDGE, back: Math.min(...zs) - EDGE, front: Math.max(...zs) + EDGE };
  }
}

// ---- Pictures drawn in code ----
let seed = 7;
const random = () => (seed = (seed * 16807) % 2147483647) / 2147483647;   // the same picture every time
export function picture(width, height, draw, repeat = true) {
  const canvas = Object.assign(document.createElement('canvas'), { width, height });
  draw(canvas.getContext('2d'), width, height);
  const texture = new THREE.CanvasTexture(canvas);
  texture.colorSpace = THREE.SRGBColorSpace; texture.anisotropy = 8;
  if (repeat) texture.wrapS = texture.wrapT = THREE.RepeatWrapping;
  return texture;
}
export function grain(ctx, w, h, colour, strength, clouds) {
  ctx.fillStyle = colour; ctx.fillRect(0, 0, w, h);
  for (let i = 0; i < clouds; i++) {
    const x = random() * w, y = random() * h, r = (0.06 + random() * 0.2) * w, tone = random() < 0.5 ? '0,0,0' : '255,255,255';
    for (const dx of [-w, 0, w]) for (const dy of [-h, 0, h]) {   // also over the border, so that the tiles fit together
      if (x + dx + r < 0 || x + dx - r > w || y + dy + r < 0 || y + dy - r > h) continue;
      const cloud = ctx.createRadialGradient(x + dx, y + dy, 0, x + dx, y + dy, r);
      cloud.addColorStop(0, `rgba(${tone},.022)`); cloud.addColorStop(1, `rgba(${tone},0)`);
      ctx.fillStyle = cloud; ctx.fillRect(0, 0, w, h);
    }
  }
  const image = ctx.getImageData(0, 0, w, h), data = image.data;
  for (let i = 0; i < data.length; i += 4) { const n = (random() + random() - 1) * strength; data[i] += n; data[i + 1] += n; data[i + 2] += n; }
  ctx.putImageData(image, 0, 0);
}

// Flat things on the road would flicker. The number says which one is on top.
const layer = (n) => ({ side: THREE.DoubleSide, polygonOffset: true, polygonOffsetFactor: -n, polygonOffsetUnits: -n });
function makeMaterials() {
  const asphalt = picture(512, 512, (c, w, h) => {
    grain(c, w, h, 'rgb(50,53,57)', 26, 16);
    for (let i = 0; i < 2600; i++) { const v = 50 + random() * 70; c.fillStyle = `rgba(${v},${v},${v},.4)`; c.fillRect(random() * w, random() * h, 1 + random(), 1 + random()); }
  });
  const bump = asphalt.clone(); bump.colorSpace = THREE.NoColorSpace;
  const shade = picture(128, 4, (c, w, h) => {
    const g = c.createLinearGradient(0, 0, w, 0);
    for (const [at, alpha] of [[0, 0], [0.3, 0.42], [0.7, 0.42], [1, 0]]) g.addColorStop(at, `rgba(0,0,0,${alpha})`);
    c.fillStyle = g; c.fillRect(0, 0, w, h);
  });
  const worn = picture(128, 256, (c, w, h) => {   // two dark tyre marks
    const image = c.createImageData(w, h);
    for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
      const u = x / (w - 1), mark = Math.exp(-(((u - 0.3) / 0.13) ** 2)) + Math.exp(-(((u - 0.7) / 0.13) ** 2)), i = (y * w + x) * 4;
      image.data.set([8, 8, 8, mark * (105 + random() * 45)], i);
    }
    c.putImageData(image, 0, 0);
  });
  const dash = picture(4, 64, (c) => { c.fillStyle = '#ffc21a'; c.fillRect(0, 0, 4, 40); });
  const chequer = picture(96, 768, (c, w, h) => {
    for (let y = 0; y < h / 48; y++) for (let x = 0; x < 2; x++) { c.fillStyle = (x + y) % 2 ? '#14161a' : '#eceeef'; c.fillRect(x * 48, y * 48, 48, 48); }
  }, false);
  const arrow = picture(128, 128, (c) => {
    c.strokeStyle = '#e4e6e7'; c.lineWidth = 15; c.lineCap = c.lineJoin = 'round';
    c.beginPath(); c.moveTo(38, 22); c.lineTo(94, 64); c.lineTo(38, 106); c.stroke();
  }, false);
  const flat = { transparent: true, depthWrite: false };
  return {
    shade: new THREE.MeshBasicMaterial({ map: shade, ...flat, ...layer(1) }),
    road: new THREE.MeshStandardMaterial({ map: asphalt, bumpMap: bump, bumpScale: 0.35, roughness: 0.86, side: THREE.DoubleSide }),
    plastic: new THREE.MeshStandardMaterial({ color: '#2b2e32', roughness: 0.62, side: THREE.DoubleSide }),
    kerb: new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.58, side: THREE.DoubleSide }),
    paint: new THREE.MeshStandardMaterial({ color: '#dfe1e2', roughness: 0.6, ...layer(2) }),
    worn: new THREE.MeshStandardMaterial({ map: worn, roughness: 0.55, ...flat, ...layer(3) }),
    plan: new THREE.MeshBasicMaterial({ map: dash, ...flat, ...layer(4) }),
    joint: new THREE.MeshBasicMaterial({ color: '#0c0d0e' }),
    chequer: new THREE.MeshStandardMaterial({ map: chequer, roughness: 0.6, ...layer(5) }),
    arrow: new THREE.MeshStandardMaterial({ map: arrow, roughness: 0.6, ...flat, ...layer(5) }),
    black: new THREE.MeshStandardMaterial({ color: '#17191c', roughness: 0.45, metalness: 0.4 }),
  };
}

// ---- The track ----
export class Track {
  constructor() {
    this.group = new THREE.Group();
    this.materials = makeMaterials();
    this.lamps = [0, 1, 2].map(() => new THREE.MeshStandardMaterial({ color: '#2a0508', roughness: 0.25, emissive: '#ff1a22', emissiveIntensity: 0 }));
    this.showPlan = true;
    this.way = null;
  }

  // lines: for every section the planned places across the lane, from -1 (left) to 1 (right), or null
  build(map, lines) {
    this.group.traverse((thing) => thing.geometry?.dispose());
    this.group.clear();
    this.plan = null;
    this.way = map ? new Way(map) : null;
    if (!map) return;
    const { way, materials: m } = this, planned = lines?.some((line) => line.some((place) => place !== 0));
    const offsets = way.poses.map((pose) => (planned ? this.#planned(lines, pose) : 0));
    this.#add(strip(way, [[-1.45, 0.004, 0], [1.45, 0.004, 1]]), m.shade, { order: 1 });
    this.#add(strip(way, [[-HALF, TOP, 0], [HALF, TOP, 1]], 1.5), m.road);
    for (const side of [-1, 1]) {
      this.#add(strip(way, [[side * HALF, TOP], [side * (EDGE - 0.012), TOP], [side * EDGE, TOP - 0.012], [side * EDGE, 0]]), m.plastic, { shadow: true });
      this.#add(strip(way, [[side * 0.655, TOP + 0.002], [side * 0.69, TOP + 0.002]]), m.paint);
    }
    this.#add(kerbs(way), m.kerb, { shadow: true });
    this.#add(strip(way, [[-0.33, TOP + 0.003, 0], [0.33, TOP + 0.003, 1]], 2, offsets), m.worn, { order: 2 });
    if (planned) {
      this.plan = this.#add(strip(way, [[-0.022, TOP + 0.005, 0], [0.022, TOP + 0.005, 1]], 0.5, offsets), m.plan, { order: 3 });
      this.plan.visible = this.showPlan;
    }
    for (const section of way.sections) {
      for (let piece = 0; piece < section.pieces; piece++) this.#across(way.at(mix(section.from, section.to, piece / section.pieces)));
      if (section.start) this.#gantry(way.at(section.from + 0.3));
    }
  }

  setPlan(visible) { this.showPlan = visible; if (this.plan) this.plan.visible = visible; }
  setLights(on) { this.lamps.forEach((lamp, i) => { lamp.emissiveIntensity = i < on ? 3.2 : 0; }); }

  #planned(lines, pose) {
    const { from, to } = this.way.sections[pose.section], line = lines[pose.section];
    if (!line) return 0;
    const exact = clamp((pose.s - from) / (to - from || 1), 0, 1) * (line.length - 1), i = Math.min(Math.floor(exact), line.length - 2);
    return mix(line[i], line[i + 1], exact - i) * LANE;
  }

  #add(geometry, material, { shadow = false, order = 0, parent = this.group } = {}) {
    const mesh = new THREE.Mesh(geometry, material);
    mesh.receiveShadow = true; mesh.castShadow = shadow; mesh.renderOrder = order;
    parent.add(mesh);
    return mesh;
  }

  #across({ x, z, angle }) {   // the gap between two pieces
    const joint = this.#add(new THREE.BoxGeometry(0.016, 0.004, EDGE * 2), this.materials.joint);
    joint.position.set(x, TOP + 0.002, z); joint.rotation.y = -angle;
  }

  #gantry({ x, z, angle }) {   // the start line, and the start lights above it
    const place = new THREE.Group(); place.position.set(x, 0, z); place.rotation.y = -angle; this.group.add(place);
    const line = this.#add(new THREE.PlaneGeometry(0.17, 1.3), this.materials.chequer, { parent: place });
    line.rotation.x = -Math.PI / 2; line.position.y = TOP + 0.006;
    const arrow = this.#add(new THREE.PlaneGeometry(0.6, 0.6), this.materials.arrow, { parent: place, order: 3 });   // where the cars go
    arrow.rotation.x = -Math.PI / 2; arrow.position.set(1.5, TOP + 0.006, 0);
    const box = (w, h, d, px, py, pz) => this.#add(new THREE.BoxGeometry(w, h, d), this.materials.black, { parent: place, shadow: true }).position.set(px, py, pz);
    for (const side of [-1, 1]) { box(0.07, 1.25, 0.07, 0.27, 0.625, side * 1.16); box(0.34, 0.03, 0.26, 0.27, 0.015, side * 1.16); }
    box(0.09, 0.17, 2.39, 0.27, 1.2, 0); box(0.08, 0.24, 0.78, 0.23, 1.2, 0);
    this.lamps.forEach((lamp, i) => {
      const lens = this.#add(new THREE.CylinderGeometry(0.083, 0.083, 0.03, 40), lamp, { parent: place });
      lens.rotation.z = Math.PI / 2; lens.position.set(0.18, 1.2, (i - 1) * 0.24);
    });
  }
}

// A strip along the whole way. profile: [side, height, u] from left to right
function strip(way, profile, repeat = 1, offsets = null) {
  const points = [], uv = [], index = [], n = profile.length;
  way.poses.forEach((pose, i) => profile.forEach(([side, height, u], j) => {
    const q = side + (offsets ? offsets[i] : 0);
    points.push(pose.x - Math.sin(pose.angle) * q, height, pose.z + Math.cos(pose.angle) * q);
    uv.push(u ?? j / (n - 1), pose.s / repeat);
  }));
  for (let i = 0; i < way.poses.length - 1; i++) for (let j = 0; j < n - 1; j++) {
    const a = i * n + j, b = a + n;
    index.push(a, a + 1, b, a + 1, b + 1, b);
  }
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute('position', new THREE.Float32BufferAttribute(points, 3));
  geometry.setAttribute('uv', new THREE.Float32BufferAttribute(uv, 2));
  geometry.setIndex(index); geometry.computeVertexNormals();
  return geometry;
}

// Red and white blocks on both sides of every curve
function kerbs(way) {
  const points = [], colours = [], red = new THREE.Color('#a10f19'), white = new THREE.Color('#d5d7d8');
  const profile = [[HALF - 0.005, TOP + 0.001], [HALF + 0.03, TOP + 0.02], [EDGE - 0.03, TOP + 0.03], [EDGE + 0.004, TOP + 0.012], [EDGE + 0.004, 0]];
  for (const { from, to, pieces, turn } of way.sections) {
    if (!turn) continue;
    const steps = pieces * BLOCKS * 3, poses = Array.from({ length: steps + 1 }, (_, i) => way.at(Math.min(mix(from, to, i / steps), way.length - 1e-6)));
    for (const side of [-1, 1]) for (let i = 0; i < steps; i++) {
      const colour = Math.floor(i / 3) % 2 ? white : red;
      const corner = ([q, height], pose) => [pose.x - Math.sin(pose.angle) * q * side, height, pose.z + Math.cos(pose.angle) * q * side];
      for (let j = 0; j < profile.length - 1; j++) {
        const [a, b, c, d] = [corner(profile[j], poses[i]), corner(profile[j + 1], poses[i]), corner(profile[j], poses[i + 1]), corner(profile[j + 1], poses[i + 1])];
        for (const p of [a, b, c, b, d, c]) { points.push(...p); colours.push(colour.r, colour.g, colour.b); }
      }
    }
  }
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute('position', new THREE.Float32BufferAttribute(points, 3));
  geometry.setAttribute('color', new THREE.Float32BufferAttribute(colours, 3));
  geometry.computeVertexNormals();
  return geometry;
}
