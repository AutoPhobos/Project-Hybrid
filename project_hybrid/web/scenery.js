// What is around the track: grass, gravel, barriers, stands, trees, hills and sky. Only decoration.
// It measures the free space next to the road, so it fits every track. One unit is 10 cm, about 5 m for the cars.
import * as THREE from './vendor/three.js';
import { picture, grain } from './track3d.js';

export const GROUND = 0.055;   // height of the grass, just below the road
export const HAZE = '#c3cfd8';
export const BAYS = 6, BAY = 1.5, PADDOCK = 3.5;   // parking: how many, how wide, how far in front of the track
const STEP = 0.3;              // between two places where the space is measured
const FAR = 8;                 // more space than this does not matter
const RUNOFF = 1.28;           // edge of the tarmac, from the middle of the road
const clamp = (x, low, high) => Math.min(high, Math.max(low, x)), mix = (a, b, t) => a + (b - a) * t;
const smooth = (a, b, x) => { const t = clamp((x - a) / (b - a), 0, 1); return t * t * (3 - 2 * t); };
const chance = (x, z, n = 0) => { const v = Math.sin(x * 127.1 + z * 311.7 + n * 74.7) * 43758.5453; return v - Math.floor(v); };   // the same for the same place

// ---- Noise, for clouds, hills and woods ----
function noise(x, z) {
  const [i, j] = [Math.floor(x), Math.floor(z)], [u, v] = [smooth(0, 1, x - i), smooth(0, 1, z - j)];
  return mix(mix(chance(i, j), chance(i + 1, j), u), mix(chance(i, j + 1), chance(i + 1, j + 1), u), v);
}
function clouds(x, z, octaves = 5) {
  let sum = 0, size = 0.5;
  for (let i = 0; i < octaves; i++) { sum += noise(x, z) * size; x = x * 2.03 + 17; z = z * 2.03 + 9; size /= 2; }
  return sum;
}

// ---- Shapes ----
// Collects boxes and triangles with a colour each, and makes one mesh of them
class Blocks {
  points = []; normals = []; colours = [];
  add(geometry, colour, x = 0, y = 0, z = 0, turn = 0) {
    const flat = geometry.index ? geometry.toNonIndexed() : geometry, p = flat.attributes.position, n = flat.attributes.normal, c = new THREE.Color(colour), [cos, sin] = [Math.cos(turn), Math.sin(turn)];
    for (let i = 0; i < p.count; i++) {
      this.points.push(p.getX(i) * cos + p.getZ(i) * sin + x, p.getY(i) + y, p.getZ(i) * cos - p.getX(i) * sin + z);
      this.normals.push(n.getX(i) * cos + n.getZ(i) * sin, n.getY(i), n.getZ(i) * cos - n.getX(i) * sin);
      this.colours.push(c.r, c.g, c.b);
    }
    geometry.dispose();
    return this;
  }
  // x, z: the middle; y: the bottom
  box(w, h, d, x, y, z, colour, turn = 0) { return this.add(new THREE.BoxGeometry(w, h, d), colour, x, y + h / 2, z, turn); }
  pole(r, h, x, y, z, colour, sides = 8) { return this.add(new THREE.CylinderGeometry(r, r, h, sides), colour, x, y + h / 2, z); }
  geometry() { return shape(this.points, { normal: this.normals, color: this.colours }); }
}
function shape(points, more = {}, index = null) {
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute('position', new THREE.Float32BufferAttribute(points, 3));
  for (const [name, values] of Object.entries(more)) geometry.setAttribute(name, new THREE.Float32BufferAttribute(values, name === 'uv' ? 2 : 3));
  if (index) geometry.setIndex(index);
  if (!more.normal) geometry.computeVertexNormals();
  return geometry;
}

// Trees are made of small cards with a picture of leaves. The light falls on them as on a ball, which looks soft.
function tree(kind, cards, size) {
  const points = [], normals = [], uv = [], colours = [];
  const card = (at, right, up, normal, shade, area) => {
    const corners = [[-1, -1], [1, -1], [1, 1], [-1, 1]];
    for (const i of [0, 1, 2, 0, 2, 3]) {
      const [a, b] = corners[i];
      points.push(...at.map((v, k) => v + right[k] * a + up[k] * b)); normals.push(...normal); colours.push(shade, shade, shade);
      uv.push(mix(area[0], area[1], (a + 1) / 2), (b + 1) / 2);
    }
  };
  const r = (i, n) => chance(i, kind * 31 + cards, n), unit = (v) => { const l = Math.hypot(...v) || 1; return v.map((x) => x / l); };
  const LEAVES = [0.004, 0.496], NEEDLES = [0.504, 0.93], BARK = [0.96, 0.99];
  const trunk = kind === 2 ? 0.12 : 0.28, thick = kind === 2 ? 0.02 : 0.026;
  for (let i = 0; i < 5; i++) {
    const [a, b] = [i, i + 1].map((k) => k / 5 * Math.PI * 2), [c, d] = [[Math.cos(a), Math.sin(a)], [Math.cos(b), Math.sin(b)]], top = trunk + 0.2;
    const ring = [[c[0] * thick, 0, c[1] * thick], [d[0] * thick, 0, d[1] * thick], [d[0] * thick * 0.6, top, d[1] * thick * 0.6], [c[0] * thick * 0.6, top, c[1] * thick * 0.6]];
    for (const k of [0, 2, 1, 0, 3, 2]) { points.push(...ring[k]); normals.push(c[0], 0, c[1]); colours.push(0.42, 0.42, 0.42); uv.push(k % 2 ? BARK[0] : BARK[1], k / 4); }
  }
  for (let i = 0; i < cards; i++) {
    const around = r(i, 1) * Math.PI * 2;
    if (kind === 2) {   // a fir: branches around the trunk, shorter towards the top
      const high = (i + 0.5) / cards, long = mix(0.25, 0.035, high ** 0.85) * mix(0.85, 1.1, r(i, 2)), turn = i * 2.4, out = [Math.cos(turn), Math.sin(turn)];
      const at = [out[0] * long * 0.8, mix(0.14, 0.95, high), out[1] * long * 0.8], half = long * 0.95;
      card(at, [-out[1] * half * 0.62, 0, out[0] * half * 0.62], [out[0] * half, -half * 0.42, out[1] * half].map((v) => -v), unit([out[0], 0.75, out[1]]), mix(0.72, 1.06, high), NEEDLES);
    } else {   // a leafy tree: a cloud of leaves with some bulges
      const up = r(i, 3) * 2 - 1, flat = Math.sqrt(1 - up * up), dir = [Math.cos(around) * flat, up, Math.sin(around) * flat], lobe = 0.8 + 0.26 * noise(dir[0] * 2.1 + kind * 9 + 5, dir[2] * 2.1 + up * 2 + 5), far = lobe * mix(0.55, 1, Math.sqrt(r(i, 4)));
      const wide = kind ? 0.25 : 0.31, tall = kind ? 0.38 : 0.33, middle = kind ? 0.6 : 0.61;
      const at = [dir[0] * far * wide, middle + dir[1] * far * tall, dir[2] * far * wide], a = unit([r(i, 5) - 0.5, r(i, 6) - 0.5, r(i, 7) - 0.5]), b0 = unit([r(i, 8) - 0.5, r(i, 9) - 0.5, r(i, 10) - 0.5]);
      const dot = a[0] * b0[0] + a[1] * b0[1] + a[2] * b0[2], b = unit(b0.map((v, k) => v - a[k] * dot)), half = size * mix(0.8, 1.2, r(i, 11));
      card(at, a.map((v) => v * half), b.map((v) => v * half), unit([dir[0], dir[1] + 0.35, dir[2]]), mix(0.5, 1.05, smooth(-0.9, 0.7, up * 0.7 + (far - 0.7))), LEAVES);
    }
  }
  return shape(points, { normal: normals, uv, color: colours });
}

function people() {   // sitting, about 1.3 m: the clothes, which get a colour, and the rest
  const body = new Blocks().add(new THREE.CylinderGeometry(0.03, 0.041, 0.12, 8), '#ffffff', 0, 0.073, 0.012), rest = new Blocks();
  rest.box(0.07, 0.028, 0.085, 0, 0.012, -0.03, '#39404a');
  return [body.geometry(), rest.add(new THREE.CylinderGeometry(0.021, 0.019, 0.045, 7), '#c99f82', 0, 0.165, 0.005).add(new THREE.CylinderGeometry(0.012, 0.0235, 0.018, 7), '#3b3029', 0, 0.193, 0.007).geometry()];
}

// ---- Materials, made once ----
const layer = (n) => ({ polygonOffset: true, polygonOffsetFactor: -n, polygonOffsetUnits: -n });
function makeMaterials() {
  const spots = (c, w, h, n, low, high, colour) => { for (let i = 0; i < n; i++) { const r = mix(low, high, Math.random() ** 2); c.fillStyle = colour(Math.random()); c.beginPath(); c.ellipse(Math.random() * w, Math.random() * h, r, r * mix(0.6, 1, Math.random()), Math.random() * 3, 0, 7); c.fill(); } };
  const grass = picture(1024, 1024, (c, w, h) => {
    grain(c, w, h, 'rgb(104,112,70)', 26, 30);
    c.lineWidth = 1.3;
    for (let i = 0; i < 52000; i++) {
      const x = Math.random() * w, y = Math.random() * h, v = Math.random(), a = Math.random() * 6.3, l = 3 + Math.random() * 8;
      c.strokeStyle = v < 0.45 ? `rgba(68,78,42,${0.25 + v / 2})` : v < 0.93 ? `rgba(140,150,92,${v / 2.4})` : `rgba(170,160,104,${v / 2.6})`;
      c.beginPath(); c.moveTo(x, y); c.lineTo(x + Math.cos(a) * l, y + Math.sin(a) * l); c.stroke();
    }
  });
  const meadow = new THREE.MeshStandardMaterial({ map: grass, roughness: 1, envMapIntensity: 0.7 });
  // The same picture again, much larger, hides that it repeats.
  meadow.onBeforeCompile = (shader) => {
    shader.fragmentShader = shader.fragmentShader.replace('#include <map_fragment>', `#include <map_fragment>
      float wide = texture2D(map, vMapUv * 0.071 + 0.3).g + texture2D(map, vMapUv.yx * 0.019).g;
      diffuseColor.rgb *= mix(0.55, 1.5, clamp((wide - 0.1) * 1.9, 0.0, 1.0));
      diffuseColor.r *= 1.0 + 0.16 * sin(vMapUv.x * 0.21 + 2.0 * sin(vMapUv.y * 0.13));`);
  };
  const gravel = picture(1024, 1024, (c, w, h) => {
    grain(c, w, h, 'rgb(158,146,125)', 30, 20);
    spots(c, w, h, 42000, 1.2, 4, (v) => `rgba(${v < 0.5 ? '112,102,87' : '200,190,171'},${0.2 + v * 0.35})`);
  });
  const tarmac = picture(512, 512, (c, w, h) => { grain(c, w, h, 'rgb(98,101,104)', 24, 24); spots(c, w, h, 5000, 0.6, 1.5, (v) => `rgba(${v < 0.5 ? '60,62,64' : '150,152,154'},.5)`); });
  const mesh = picture(128, 128, (c, w, h) => {
    c.strokeStyle = 'rgba(128,135,141,.62)'; c.lineWidth = 2;
    for (let i = -w; i < w * 2; i += 16) { c.beginPath(); c.moveTo(i, 0); c.lineTo(i + h, h); c.moveTo(i + h, 0); c.lineTo(i, h); c.stroke(); }
  });
  const boards = picture(1024, 384, (c, w) => {
    for (const [i, back, ink, text] of [[0, '#f1f2f3', '#15181c', 'PROJECT HYBRID'], [1, '#17395f', '#ffffff', 'PROJECT HYBRID'], [2, '#a3161f', '#ffffff', 'PROJECT HYBRID']]) {
      c.fillStyle = back; c.fillRect(0, i * 128, w, 128); c.fillStyle = ink;
      c.font = '700 82px Bahnschrift, "DIN Alternate", "Segoe UI", sans-serif'; c.textAlign = 'center'; c.textBaseline = 'middle'; c.fillText(text, w / 2, i * 128 + 68);
    }
  }, false);
  // Leaves: one picture for the colour and one for the outline, so that the edges don't get dark
  const marks = [];
  for (let i = 0; i < 560; i++) {
    const a = Math.random() * 6.3, far = Math.sqrt(Math.random()) * 215 * (0.8 + 0.2 * Math.sin(a * 5));
    marks.push({ x: 256 + Math.cos(a) * far, y: 256 + Math.sin(a) * far, turn: Math.random() * 6.3, long: 13 + Math.random() * 11, wide: 7 + Math.random() * 5, light: Math.random() });
  }
  const needles = [];
  for (let i = 0; i < 1500; i++) {
    const along = Math.random(), side = Math.random() < 0.5 ? -1 : 1, out = Math.random(), reach = 190 * Math.sin(Math.PI * Math.min(1, along * 0.86 + 0.13)) ** 0.8;
    needles.push({ x: 732 + side * out * reach, y: 40 + along * 430 + out * 42, turn: side * (1.1 + Math.random() * 0.7), long: 15 + Math.random() * 15, wide: 2.6, light: Math.random() });
  }
  const leaves = (outline) => picture(1024, 512, (c, w, h) => {
    c.fillStyle = outline ? '#000' : '#4a5a2b'; c.fillRect(0, 0, w, h);
    for (const { x, y, turn, long, wide, light } of [...marks, ...needles]) {
      c.fillStyle = outline ? '#fff' : x < 512 ? `hsl(${78 + light * 14},${36 + light * 8}%,${19 + light * 17}%)` : `hsl(${108 + light * 22},${22 + light * 8}%,${13 + light * 12}%)`;
      c.beginPath(); c.ellipse(x, y, wide, long, turn, 0, 7); c.fill();
    }
    c.fillStyle = outline ? '#fff' : '#584a3c'; c.fillRect(972, 0, 52, h);
  }, false);
  const outline = leaves(true); outline.colorSpace = THREE.NoColorSpace;
  const leaf = new THREE.MeshStandardMaterial({ map: leaves(false), alphaMap: outline, alphaTest: 0.38, vertexColors: true, roughness: 0.95, side: THREE.DoubleSide, envMapIntensity: 0.9 });
  leaf.onBeforeCompile = (shader) => {   // both sides of a card get the same light
    shader.fragmentShader = shader.fragmentShader.replace('#include <normal_fragment_begin>', 'float faceDirection = 1.0; vec3 normal = normalize(vNormal); vec3 nonPerturbedNormal = normal;');
  };
  return {
    meadow, leaf,
    gravel: new THREE.MeshStandardMaterial({ map: gravel, bumpMap: gravel, bumpScale: 1.2, roughness: 1, ...layer(3) }),
    tarmac: new THREE.MeshStandardMaterial({ map: tarmac, roughness: 0.92, ...layer(2) }),
    lines: new THREE.MeshStandardMaterial({ color: '#dfe1e2', roughness: 0.7, ...layer(4) }),
    rail: new THREE.MeshStandardMaterial({ color: '#a9b0b5', roughness: 0.42, metalness: 0.65, side: THREE.DoubleSide }),
    mesh: new THREE.MeshStandardMaterial({ map: mesh, transparent: true, depthWrite: false, roughness: 0.6, metalness: 0.3, side: THREE.DoubleSide }),
    boards: new THREE.MeshStandardMaterial({ map: boards, roughness: 0.55 }),
    solid: new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.72 }),
    people: new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.9 }),
    tyre: new THREE.MeshStandardMaterial({ color: '#ffffff', roughness: 0.88 }),
    glass: new THREE.MeshStandardMaterial({ color: '#1b262e', roughness: 0.08, metalness: 0.75, envMapIntensity: 1.5 }),
  };
}

// ---- Sky and hills ----
// The sky has its own little scene, too: it lights the track and shows in the paint of the cars.
export function makeSky() {
  const sky = picture(1536, 384, (c, w, h) => {
    const image = c.createImageData(w, h), low = new THREE.Color(HAZE).getHex(THREE.SRGBColorSpace), rgb = (hex) => [hex >> 16, hex >> 8 & 255, hex & 255], [bottom, top] = [rgb(low), [74, 124, 182]];
    for (let y = 0; y < h; y++) {
      const el = (1 - y / (h - 1)) * Math.PI / 2, up = Math.sin(el), blue = 1 - (1 - up) ** 2.6;
      for (let x = 0; x < w; x++) {
        const az = x / w * Math.PI * 2, far = 1 / (up + 0.13), px = Math.cos(az) * Math.cos(el) * far, pz = Math.sin(az) * Math.cos(el) * far;
        const d = clouds(px * 1.35 + 40, pz * 1.35 + 40), cloud = smooth(0.5, 0.74, d) * smooth(0.03, 0.2, up) * 0.92, shade = smooth(0.55, 0.9, d) * 26;
        image.data.set([0, 1, 2].map((k) => mix(mix(bottom[k], top[k], blue), [249, 250, 251][k] - shade, cloud)).concat(255), (y * w + x) * 4);
      }
    }
    c.putImageData(image, 0, 0);
  }, false);
  sky.wrapS = THREE.RepeatWrapping;
  const dome = new THREE.Mesh(new THREE.SphereGeometry(600, 48, 24, 0, Math.PI * 2, 0, Math.PI / 2), new THREE.MeshBasicMaterial({ map: sky, side: THREE.BackSide, fog: false, toneMapped: false, depthWrite: false }));
  dome.renderOrder = -1;
  const surroundings = new THREE.Scene(), ball = new THREE.Mesh(new THREE.SphereGeometry(50, 32, 16, 0, Math.PI * 2, 0, Math.PI / 2), new THREE.MeshBasicMaterial({ map: sky, color: new THREE.Color(1.75, 1.45, 1.2), side: THREE.BackSide }));
  const below = new THREE.Mesh(new THREE.PlaneGeometry(110, 110), new THREE.MeshBasicMaterial({ color: '#6b6c55' })); below.rotation.x = -Math.PI / 2;
  const sun = new THREE.Mesh(new THREE.SphereGeometry(4, 16, 12), new THREE.MeshBasicMaterial({ color: new THREE.Color(28, 26, 22) })); sun.position.set(-20, 36, 23);
  surroundings.add(ball, below, sun);
  return { dome, surroundings };
}
function hills() {   // two rows, the far one paler
  const points = [], colours = [], index = [], n = 200;
  for (const [row, [radius, high, colour]] of [[300, 30, '#a9b9c0'], [205, 15, '#7f9487']].entries()) {
    const base = new THREE.Color(colour), haze = new THREE.Color(HAZE);
    for (let i = 0; i <= n; i++) {
      const a = i / n * Math.PI * 2, [x, z] = [Math.cos(a), Math.sin(a)], top = high * (0.25 + clouds(x * 3.2 + 20 + row * 9, z * 3.2 + 20, 4));
      points.push(x * radius, -1, z * radius, x * radius, top, z * radius);
      for (const t of [0.45, 0]) { const c = base.clone().lerp(haze, t); colours.push(c.r, c.g, c.b); }
      if (i < n) { const k = (row * (n + 1) + i) * 2; index.push(k, k + 2, k + 1, k + 1, k + 2, k + 3); }
    }
  }
  return new THREE.Mesh(shape(points, { color: colours }, index), new THREE.MeshBasicMaterial({ vertexColors: true, side: THREE.DoubleSide, fog: false, toneMapped: false }));
}

// ---- Everything around one track ----
export class Scenery {
  constructor() {
    this.group = new THREE.Group(); this.materials = makeMaterials(); this.parts = new THREE.Group(); this.fine = []; this.trees = [];
    const ground = new THREE.PlaneGeometry(700, 700, 80, 80); ground.attributes.uv.array.forEach((v, i, all) => { all[i] = v * 175; });
    this.floor = new THREE.Mesh(ground, this.materials.meadow); this.floor.rotation.x = -Math.PI / 2; this.floor.position.y = GROUND - 0.005; this.floor.receiveShadow = true;
    this.hills = hills();
    this.shapes = {
      near: [tree(0, 100, 0.094), tree(1, 88, 0.086), tree(2, 56, 0)], far: [tree(0, 34, 0.15), tree(1, 30, 0.14), tree(2, 26, 0)], people: people(),
      tyres: new THREE.LatheGeometry([0, 1, 2].flatMap((i) => [[0.052, 0], [0.064, 0.014], [0.064, 0.036]].map(([r, y]) => new THREE.Vector2(r, y + i * 0.05))).concat(new THREE.Vector2(0.026, 0.148), new THREE.Vector2(0.026, 0.09)), 10),
      post: new THREE.BoxGeometry(0.03, 0.21, 0.02), pole: new THREE.BoxGeometry(0.022, 0.82, 0.022),
    };
    this.group.add(this.floor, this.hills, this.parts);
  }

  // Weak graphics: without the finest parts, and with half of the trees and without their shadows
  setDetail(all) {
    this.detail = all;
    for (const thing of this.fine) thing.visible = all;
    for (const [trees, n] of this.trees) trees.count = all ? n : Math.ceil(n / 2), trees.castShadow = all && trees.near;
  }

  // way: see track3d.js, or null. from: where the overview looks from, as an angle; nothing tall may stand there
  build(way, box, from) {
    const keep = new Set(Object.values(this.shapes).flat());
    this.parts.traverse((thing) => { if (thing.geometry && !keep.has(thing.geometry)) thing.geometry.dispose(); thing.dispose?.(); });
    this.parts.clear(); this.fine = []; this.trees = []; this.taken = [];
    const centre = { x: (box.left + box.right) / 2, z: (box.back + box.front) / 2 };
    this.hills.position.set(centre.x, 0, centre.z);
    this.road = way ? Array.from({ length: Math.ceil(way.length / 0.6) + 1 }, (_, i) => way.at(Math.min(i * 0.6, way.length))) : [];
    this.#paddock(centre.x, box.front + PADDOCK);
    if (way) {
      const sides = this.#measure(way);
      for (const side of sides) this.#edge(side);
      if (way.closed) this.#buildings(way, { x: Math.sin(from), z: Math.cos(from) });   // before that, nobody knows where the road will go
    }
    this.#masts(box);
    this.#woods(box);
    this.setDetail(this.detail ?? true);
  }

  #distance(x, z) { let best = Infinity; for (const p of this.road) { const d = (p.x - x) ** 2 + (p.z - z) ** 2; if (d < best) best = d; } return Math.sqrt(best); }
  #free(x, z, margin = 0) {   // no building there
    return this.taken.every((t) => { const [dx, dz] = [x - t.x, z - t.z], u = dx * Math.cos(t.angle) + dz * Math.sin(t.angle), v = dz * Math.cos(t.angle) - dx * Math.sin(t.angle); return Math.abs(u) > t.w / 2 + margin || v < -margin || v > t.d + margin; });
  }
  #mesh(geometry, material, { shadow = true, fine = false, parent = this.parts } = {}) {
    const mesh = new THREE.Mesh(geometry, material);
    mesh.castShadow = shadow; mesh.receiveShadow = true; parent.add(mesh);
    if (fine) this.fine.push(mesh);
    return mesh;
  }
  // spots: [{x, y, z, turn, size, colour}]
  #many(geometry, material, spots, { shadow = true, fine = false } = {}) {
    if (!spots.length) return null;
    const mesh = new THREE.InstancedMesh(geometry, material, spots.length), matrix = new THREE.Matrix4(), colour = new THREE.Color();
    spots.forEach(({ x, y = GROUND, z, turn = 0, size = 1, tint }, i) => {
      matrix.makeRotationY(turn).scale(new THREE.Vector3(size, size, size)).setPosition(x, y, z); mesh.setMatrixAt(i, matrix);
      if (tint) mesh.setColorAt(i, colour.set(tint));
    });
    mesh.castShadow = shadow; mesh.receiveShadow = true; mesh.frustumCulled = false; this.parts.add(mesh);
    if (fine) this.fine.push(mesh);
    return mesh;
  }

  // For both sides of the road: how much space there is, where the barrier stands and where gravel lies
  #measure(way) {
    const n = Math.max(2, Math.ceil(way.length / STEP)), ring = way.closed, count = ring ? n : n + 1;
    const stations = Array.from({ length: count }, (_, i) => { const s = i / n * way.length; return { s, ...way.at(Math.min(s, way.length - 1e-6)), turn: way.sections.find(({ to }) => s < to)?.turn ?? 0 }; });
    const near = (list, i) => list[ring ? (i + count) % count : clamp(i, 0, count - 1)];
    const calm = (list, times) => { for (let k = 0; k < times; k++) list = list.map((v, i) => (near(list, i - 2) + near(list, i - 1) + v + near(list, i + 1) + near(list, i + 2)) / 5); return list; };
    return [-1, 1].map((side) => {
      const room = stations.map(({ x, z, angle }) => {
        let w = 1;
        while (w < FAR && this.#distance(x - Math.sin(angle) * side * (w + 0.25), z + Math.cos(angle) * side * (w + 0.25)) > w + 0.25 - 0.1) w += 0.25;
        return w;
      });
      const outside = calm(stations.map(({ turn }) => (turn && Math.sign(turn) !== side ? 1 : 0)), 3);
      const wish = outside.map((t, i) => Math.min(mix(1.85, 2.95, smooth(0.1, 0.9, t)), Math.min(...[-3, -2, -1, 0, 1, 2, 3].map((k) => near(room, i + k))) - 0.3));
      return { side, stations, ring, room, rail: calm(wish, 2), gravel: outside.map((t) => smooth(0.25, 0.9, t)) };
    });
  }

  // A band next to the road. from, to: lists with the distance from the middle of the road
  #band({ side, stations, ring }, from, to, height, material, scale) {
    const points = [], uv = [], index = [], n = stations.length;
    stations.forEach(({ x, z, angle }, i) => { for (const q of [from[i], to[i]]) { const [px, pz] = [x - Math.sin(angle) * side * q, z + Math.cos(angle) * side * q]; points.push(px, height, pz); uv.push(px / scale, pz / scale); } });
    for (let i = 0; i < n - (ring ? 0 : 1); i++) {
      const a = i * 2, b = ((i + 1) % n) * 2;
      if (to[i] - from[i] < 0.03 && to[(i + 1) % n] - from[(i + 1) % n] < 0.03) continue;
      index.push(...(side > 0 ? [a, a + 1, b, a + 1, b + 1, b] : [a, b, a + 1, a + 1, b, b + 1]));
    }
    const geometry = shape(points, { uv, normal: points.map((_, i) => (i % 3 === 1 ? 1 : 0)) }, index);
    this.#mesh(geometry, material, { shadow: false });
  }
  // A wall or rail. profile: [[away from the road, height], …]; on: where it stands
  #wall({ side, stations, ring }, at, on, profile, material, options, scale = 0.4) {
    const points = [], uv = [], index = [], n = stations.length, m = profile.length;
    stations.forEach(({ x, z, angle, s }, i) => profile.forEach(([out, height]) => { const q = side * (at[i] + out); points.push(x - Math.sin(angle) * q, GROUND + height, z + Math.cos(angle) * q); uv.push(s / scale, height / scale); }));
    for (let i = 0; i < n - (ring ? 0 : 1); i++) {
      const next = (i + 1) % n;
      if (on(i) && on(next)) for (let j = 0; j < m - 1; j++) { const a = i * m + j, b = next * m + j; index.push(a, b, a + 1, a + 1, b, b + 1); }
    }
    if (index.length) this.#mesh(shape(points, { uv }, index), material, options);
  }

  #edge(edge) {
    const { side, stations, room, rail, gravel } = edge, m = this.materials, every = (distance) => Math.max(1, Math.round(distance / STEP));
    this.#band(edge, stations.map(() => 0.93), room.map((w) => Math.max(0.93, Math.min(RUNOFF, w))), GROUND + 0.003, m.tarmac, 2);
    this.#band(edge, stations.map(() => RUNOFF - 0.01), rail.map((r, i) => mix(RUNOFF - 0.01, Math.max(RUNOFF - 0.01, r - 0.02), gravel[i])), GROUND + 0.005, m.gravel, 1.5);
    const on = (i) => rail[i] > 1.3, spot = (i, out) => { const { x, z, angle } = stations[i], q = side * (rail[i] + out); return { x: x - Math.sin(angle) * q, z: z + Math.cos(angle) * q, turn: -angle }; };
    for (const low of [0.055, 0.135]) this.#wall(edge, rail, on, [[0.006, low], [-0.012, low + 0.016], [0.006, low + 0.032], [-0.012, low + 0.048], [0.006, low + 0.064]], m.rail);
    this.#many(this.shapes.post, m.rail, stations.map((_, i) => i).filter((i) => on(i) && i % every(0.6) === 0).map((i) => ({ ...spot(i, 0.02), y: GROUND + 0.1 })), { fine: true });
    // The fence stands where there is much space behind it, so around the whole track, but not between two parts of it.
    const open = (i) => on(i) && room[i] >= FAR - 1;
    this.#wall(edge, rail, open, [[0.09, 0.02], [0.09, 0.7], [0.02, 0.8]], m.mesh, { shadow: false, fine: true }, 0.24);
    this.#many(this.shapes.pole, m.rail, stations.map((_, i) => i).filter((i) => open(i) && i % every(0.9) === 0).map((i) => ({ ...spot(i, 0.1), y: GROUND + 0.4 })), { fine: true });
    // Tyres in front of the rail, outside the curves
    const tyres = [];
    for (let i = 0; i < stations.length - 1; i++) {
      if (!on(i) || !on(i + 1) || gravel[i] < 0.75 || gravel[i + 1] < 0.75) continue;
      const [a, b] = [spot(i, -0.1), spot(i + 1, -0.1)], steps = Math.max(1, Math.round(Math.hypot(b.x - a.x, b.z - a.z) / 0.135));
      for (let k = 0; k < steps; k++) tyres.push({ x: mix(a.x, b.x, k / steps), z: mix(a.z, b.z, k / steps), tint: i % 10 < 2 ? '#c9cccd' : '#1b1c1e' });
    }
    this.#many(this.shapes.tyres, m.tyre, tyres);
    // Boards on the rail along the straights
    const points = [], uv = [], index = [], width = 5;
    for (let i = 1, k = 0; i + width < stations.length; i++) {
      const own = stations.slice(i, i + width + 1);
      if (!own.every((station, j) => on(i + j) && !station.turn && gravel[i + j] < 0.05 && room[i + j] >= 3)) continue;
      const [a, b] = [spot(i, -0.03), spot(i + width, -0.03)], row = k++ % 3, first = points.length / 3, [l, r] = side > 0 ? [1, 0] : [0, 1];
      points.push(a.x, GROUND + 0.03, a.z, b.x, GROUND + 0.03, b.z, b.x, GROUND + 0.22, b.z, a.x, GROUND + 0.22, a.z);
      uv.push(l, 1 - (row + 1) / 3, r, 1 - (row + 1) / 3, r, 1 - row / 3, l, 1 - row / 3);
      index.push(...(side > 0 ? [0, 2, 1, 0, 3, 2] : [0, 1, 2, 0, 2, 3]).map((v) => first + v)); i += width;
    }
    if (index.length) this.#mesh(shape(points, { uv }, index), m.boards);
  }

  // ---- Buildings ----
  // Looks for a place next to the road, as good as possible for score(), and keeps it free. The front is towards the road.
  #place(way, w, d, off, score) {
    let best = null;
    for (let s = 0; s < way.length; s += 0.45) for (const side of [-1, 1]) {
      const spot = way.at(s, side * off), angle = spot.angle + (side < 0 ? Math.PI : 0), good = score(s, { x: -Math.sin(angle), z: Math.cos(angle) });
      if (good === null || (best && good <= best.good)) continue;
      let fits = true;
      for (let u = -w / 2; fits && u <= w / 2 + 0.01; u += w / 8) for (let v = 0; fits && v <= d + 0.01; v += d / 4) {
        const [x, z] = [spot.x + u * Math.cos(angle) - v * Math.sin(angle), spot.z + u * Math.sin(angle) + v * Math.cos(angle)];
        fits = this.#distance(x, z) >= off - 0.3 && this.#free(x, z, 0.4);
      }
      if (fits) best = { x: spot.x, z: spot.z, angle, w, d, good };
    }
    if (!best) return null;
    this.taken.push(best);
    const group = new THREE.Group(); group.position.set(best.x, GROUND, best.z); group.rotation.y = -best.angle; this.parts.add(group);
    return Object.assign(group, { spot: best });
  }
  #buildings(way, camera) {
    const start = way.sections.find((section) => section.start), middle = start ? (start.from + start.to) / 2 : 0;
    const along = (s) => { const d = Math.abs(s - middle); return Math.min(d, way.length - d); };
    const behind = (out) => (out.x * camera.x + out.z * camera.z > 0.25 ? null : 0);   // not between the camera and the track
    const score = (s, out) => (behind(out) === null ? null : -along(s) - (out.x * camera.x + out.z * camera.z));
    if (start) for (const w of [7.2, 4.8]) { const group = this.#place(way, w, 2.5, 2.35, score); if (group) { this.#stand(group, w, 10, true); break; } }
    if (start) for (const w of [7.5, 5]) { const group = this.#place(way, w, 2.1, 2.9, score); if (group) { this.#pits(group, w); break; } }
    const second = this.#place(way, 4.2, 1.6, 3.5, (s, out) => (behind(out) === null || !way.sections.some(({ from, to, turn }) => turn && s > from && s < to) ? null : along(s)));
    if (second) this.#stand(second, 4.2, 6, false);
    for (let i = 0; i < way.sections.length; i++) {   // a hut for the marshals outside some curves
      const { from, to, turn } = way.sections[i], before = way.sections.at(i - 1);
      if (!turn || (before.turn && i)) continue;
      const side = turn > 0 ? -1 : 1, spot = way.at(mix(from, to, 0.2), side * 3.35);
      if (this.#distance(spot.x, spot.z) < 3.1 || !this.#free(spot.x, spot.z, 0.4)) continue;
      const hut = new Blocks(), group = new THREE.Group();
      hut.box(0.34, 0.06, 0.3, 0, 0.12, 0.15, '#5a6167').box(0.3, 0.26, 0.02, 0, 0.18, 0.28, '#e7e9ea').box(0.34, 0.025, 0.36, 0, 0.44, 0.14, '#d9dcde').box(0.3, 0.1, 0.02, 0, 0.18, 0.01, '#d96a14');
      for (const [x, z] of [[-0.15, 0.01], [0.15, 0.01], [-0.15, 0.28], [0.15, 0.28]]) hut.box(0.018, 0.44, 0.018, x, 0, z, '#6d747a');
      group.position.set(spot.x, GROUND, spot.z); group.rotation.y = -spot.angle - (side < 0 ? Math.PI : 0); this.parts.add(group);
      this.taken.push({ x: spot.x, z: spot.z, angle: -group.rotation.y, w: 0.4, d: 0.4 }); this.#mesh(hut.geometry(), this.materials.solid, { parent: group });
    }
  }

  #stand(group, w, rows, roof) {
    const b = new Blocks(), deep = 0.17, rise = 0.095, low = 0.24, people = [], seats = Math.floor((w - 0.3) / 0.105);
    const aisle = (x) => Math.abs(((x + w / 2) % 2.4) - 1.2) < 0.09;
    for (let row = 0; row < rows; row++) {
      const z = 0.12 + row * deep, y = low + row * rise;
      b.box(w, 0.05, deep + 0.02, 0, y - 0.05, z + deep / 2, '#a5a9ac').box(w, rise + 0.01, 0.015, 0, y - 0.05, z + deep, '#85898d');
      for (let k = 0; k < seats; k++) {
        const x = (k - (seats - 1) / 2) * 0.105;
        if (aisle(x)) continue;
        b.box(0.08, 0.014, 0.07, x, y + 0.035, z + 0.085, '#39536f').box(0.08, 0.075, 0.012, x, y + 0.04, z + 0.125, '#39536f');
        if (chance(k, row, w) < (roof ? 0.72 : 0.5)) people.push([x, y + 0.045, z + 0.085]);
      }
    }
    const back = 0.12 + rows * deep, top = low + rows * rise;
    b.box(w, low + 0.02, 0.04, 0, 0, 0.1, '#c9ccce').box(w, 0.018, 0.018, 0, low + 0.14, 0.08, '#6d747a').box(w, top + 0.1, 0.04, 0, 0, back + 0.02, '#c9ccce');
    for (const side of [-1, 1]) for (let row = 0; row < rows; row++) b.box(0.03, low + row * rise + 0.02, deep, side * (w / 2 - 0.015), 0, 0.12 + (row + 0.5) * deep, '#b9bdc0');
    for (let x = -w / 2; x <= w / 2 + 0.01; x += w / 9) b.box(0.016, 0.14, 0.016, clamp(x, -w / 2 + 0.01, w / 2 - 0.01), low, 0.08, '#6d747a');
    if (roof) {
      const columns = Math.round(w / 1.2), high = top + 0.62;
      for (let i = 0; i <= columns; i++) {
        const x = (i / columns - 0.5) * (w - 0.1);
        b.box(0.05, high, 0.07, x, 0, back + 0.1, '#e4e6e7').box(0.035, 0.06, back + 0.12, x, high - 0.03, back / 2 + 0.04, '#e4e6e7');
      }
      b.box(w + 0.16, 0.03, back + 0.3, 0, high + 0.03, back / 2 + 0.02, '#eceeef').box(w + 0.16, 0.1, 0.02, 0, high - 0.03, -0.13, '#17395f');
    }
    this.#mesh(b.geometry(), this.materials.solid, { parent: group });
    const { x, z, angle } = group.spot, wear = ['#e9e9e6', '#2b3542', '#8a1c25', '#34557c', '#9aa1a8', '#5b6350', '#c7b48f', '#1c1f23', '#d8dde0', '#7c8790'];
    const spots = people.map(([u, y, v], i) => ({ x: x + u * Math.cos(angle) - v * Math.sin(angle), y: GROUND + y, z: z + u * Math.sin(angle) + v * Math.cos(angle), turn: -angle + (chance(i, 3) - 0.5) * 0.7, size: mix(0.9, 1.08, chance(i, 4)), tint: wear[Math.floor(chance(i, 5) * wear.length)] }));
    this.#many(this.shapes.people[0], this.materials.people, spots, { shadow: false, fine: true });
    this.#many(this.shapes.people[1], this.materials.people, spots.map((spot) => ({ ...spot, tint: null })), { shadow: false, fine: true });
  }

  #pits(group, w) {   // garages below, windows above, a terrace on the roof
    const b = new Blocks(), glass = new Blocks(), boxes = Math.round(w / 1.05), wide = w / boxes, deep = 1.7;
    b.box(w + 0.5, 0.012, 1, 0, 0, -0.1, '#8d9194').box(w, 0.62, deep, 0, 0, deep / 2 + 0.25, '#d9dcde').box(w + 0.1, 0.05, deep + 0.3, 0, 0.62, deep / 2 + 0.13, '#f0f1f2');
    b.box(w, 0.46, deep - 0.2, 0, 0.67, deep / 2 + 0.35, '#c5c9cc').box(w + 0.1, 0.05, deep + 0.3, 0, 1.13, deep / 2 + 0.13, '#f0f1f2');
    glass.box(w - 0.1, 0.34, 0.02, 0, 0.73, 0.44, '#ffffff');
    for (let i = 0; i < boxes; i++) {
      const x = (i - (boxes - 1) / 2) * wide, open = chance(i, 8) < 0.45;
      b.box(wide - 0.16, 0.46, 0.02, x, 0.01, 0.245, open ? '#1d2023' : '#8e959b').box(wide - 0.16, 0.07, 0.03, x, 0.5, 0.243, '#17395f');
      if (!open) for (let k = 1; k < 6; k++) b.box(wide - 0.16, 0.006, 0.006, x, k * 0.077, 0.233, '#70777d');
      for (const k of [0, 0.5]) b.box(0.016, 0.36, 0.03, (i - boxes / 2 + k) * wide + 0.05, 0.72, 0.435, '#eceeef');
    }
    for (let x = -w / 2; x <= w / 2 + 0.01; x += w / 14) b.box(0.012, 0.16, 0.012, x, 1.18, 0.02, '#8b9298');
    b.box(w, 0.012, 0.012, 0, 1.33, 0.02, '#8b9298').box(w * 0.3, 0.42, 0.9, -w * 0.3, 1.18, 1.2, '#dfe1e3').box(w * 0.3 + 0.1, 0.03, 1, -w * 0.3, 1.6, 1.2, '#f0f1f2'); glass.box(w * 0.3 - 0.06, 0.24, 0.02, -w * 0.3, 1.27, 0.745, '#ffffff');
    for (let i = 0; i < 3; i++) b.box(0.3, 0.12, 0.26, w * (0.05 + i * 0.14), 1.18, 1.5, '#a5abb0');
    this.#mesh(b.geometry(), this.materials.solid, { parent: group }); this.#mesh(glass.geometry(), this.materials.glass, { parent: group });
  }

  // Cars that are not on the track yet wait here.
  #paddock(x, z) {
    const w = BAYS * BAY + 7.4, d = 2.7, left = x - w / 2, back = z - d / 2, plane = (a, b, px, pz, turn = 0) => { const g = new THREE.PlaneGeometry(a, b); g.rotateX(-Math.PI / 2); return g.rotateY(turn).translate(px, GROUND + 0.005, pz); };
    const ground = plane(w, d, x, z); ground.attributes.uv.array.forEach((v, i, all) => { all[i] = v * (i % 2 ? d : w) / 2; });
    this.#mesh(ground, this.materials.tarmac, { shadow: false });
    this.taken.push({ x, z: back, angle: 0, w, d });
    for (let i = 0; i <= BAYS; i++) this.#mesh(plane(1.5, 0.028, x + (i - BAYS / 2) * BAY, z, 1.05).translate(0, 0.002, 0), this.materials.lines, { shadow: false });
    const b = new Blocks();
    for (const [px, pz, turn, stripe] of [[left + 1.85, z - 0.55, 0, '#17395f'], [left + 1.85, z + 0.45, 0, '#8a1c25'], [left + w - 1.85, z - 0.55, Math.PI, '#4a5258'], [left + w - 1.85, z + 0.45, Math.PI, '#17395f']]) this.#truck(b, px, pz, turn, stripe);
    this.#mesh(b.geometry(), this.materials.solid).position.y = GROUND;
  }
  #truck(b, x, z, turn, stripe) {
    const put = (w, h, d, px, y, pz, colour) => b.box(w, h, d, x + px * Math.cos(turn) + pz * Math.sin(turn), y, z + pz * Math.cos(turn) - px * Math.sin(turn), colour, turn);
    put(2.1, 0.56, 0.5, -0.3, 0.2, 0, '#eceeef'); put(2.11, 0.1, 0.51, -0.3, 0.27, 0, stripe); put(2.06, 0.06, 0.4, -0.3, 0.14, 0, '#2a2d31');
    put(0.42, 0.52, 0.47, 1.06, 0.15, 0, '#eceeef'); put(0.03, 0.2, 0.42, 1.265, 0.41, 0, '#1c252c'); put(0.2, 0.16, 0.475, 1.12, 0.42, 0, '#1c252c'); put(0.7, 0.06, 0.4, 0.95, 0.1, 0, '#2a2d31');
    for (const at of [-1.1, -0.88, -0.66, 0.66, 1.08]) for (const side of [-1, 1]) {
      const wheel = new THREE.CylinderGeometry(0.1, 0.1, 0.07, 14); wheel.rotateX(Math.PI / 2);
      b.add(wheel, '#17181a', x + at * Math.cos(turn) + side * 0.2 * Math.sin(turn), 0.1, z + side * 0.2 * Math.cos(turn) - at * Math.sin(turn), turn);
    }
  }

  #masts(box) {
    const b = new Blocks();
    for (const [x, z, fx, fz] of [[box.left - 3.2, box.back - 3.2, 1, 1], [box.right + 3.2, box.back - 3.2, -1, 1]]) {
      if (this.#distance(x, z) < 3.4 || !this.#free(x, z, 0.5)) continue;
      const turn = Math.atan2(fx, fz);
      b.pole(0.035, 4.2, x, 0, z, '#aab0b5').box(0.16, 0.06, 0.16, x, 0, z, '#8b9095').box(0.72, 0.36, 0.05, x, 4, z, '#5d646a', turn);
      for (let i = 0; i < 6; i++) { const u = (i % 3 - 1) * 0.22; b.box(0.17, 0.13, 0.05, x + u * Math.cos(turn) + 0.05 * Math.sin(turn), 4.03 + (i > 2 ? 0.16 : 0), z - u * Math.sin(turn) + 0.05 * Math.cos(turn), '#f4f6f7', turn); }
      this.taken.push({ x, z: z - 0.2, angle: 0, w: 0.4, d: 0.4 });
    }
    this.#mesh(b.geometry(), this.materials.solid).position.y = GROUND;
  }

  // Trees belong to fixed places on the ground, so they stay where they are while the track grows.
  #woods(box) {
    const cell = 1.55, reach = 42, near = [[], [], []], far = [[], [], []];
    for (let i = Math.floor((box.left - reach) / cell); i * cell < box.right + reach; i++) for (let j = Math.floor((box.back - reach) / cell); j * cell < box.front + reach; j++) {
      const x = (i + chance(i, j, 1)) * cell, z = (j + chance(i, j, 2)) * cell, out = Math.max(box.left - x, x - box.right, box.back - z, z - box.front, 0);
      if (out > reach || (out < 7 && !this.road.length) || chance(i, j, 3) > smooth(0.3, 0.62, clouds(x * 0.09 + 50, z * 0.09 + 50, 3) + out * 0.009 - 0.04) * 0.9) continue;
      const size = mix(1.5, 2.7, chance(i, j, 4)) * (out > 14 ? 1.25 : 1);
      if (this.#distance(x, z) < 4.2 + size * 0.3 || !this.#free(x, z, 0.8)) continue;
      const kind = chance(Math.round(i / 5), Math.round(j / 5), 6) + chance(i, j, 7) * 0.5 > 1.02 ? 2 : chance(i, j, 8) < 0.55 ? 0 : 1, light = mix(78, 100, chance(i, j, 9));
      (out < 11 ? near : far)[kind].push({ x, z, size, turn: chance(i, j, 5) * 6.3, tint: `hsl(${mix(38, 75, chance(i, j, 10))},${kind === 2 ? 8 : 24}%,${light}%)` });
      if (out > 8 && kind < 2 && chance(i, j, 11) < 0.6) far[1 - kind].push({ x: x + 0.6, y: GROUND - size * 0.24, z: z + 0.5, size: size * 0.7, turn: size * 9, tint: '#b9bd9f' });   // a bush: a tree, half in the ground
    }
    for (const [all, shapes, shadow] of [[near, this.shapes.near, true], [far, this.shapes.far, false]]) all.forEach((spots, kind) => {
      spots.sort((a, b) => (a.turn * 97) % 1 - (b.turn * 97) % 1);   // mixed, so that any half of them is spread over the whole place
      if (spots.length) this.trees.push([Object.assign(this.#many(shapes[kind], this.materials.leaf, spots), { near: shadow }), spots.length]);
    });
  }
}
