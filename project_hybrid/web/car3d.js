// The car model. Its shape comes from model/car.json (made in Blender, see tools/car_model).
// The colour and the number are painted here, so there can be any number of cars.
import * as THREE from './vendor/three.js';
import { picture } from './track3d.js';

export const SIZE = 1 / 4.45;   // the model has the size of a real car, ours is about 10 cm long
const NUMBERS = [[952, 379, 105, 0], [1095, 983, 105, 0], [931, 1639, 172, Math.PI / 2]];   // both doors and the roof: x, y, size, turned

const load = async (file) => {
  const response = await fetch(`model/${file}`);
  if (!response.ok) throw new Error(`${file} is missing`);
  return response;
};
const image = async (file) => createImageBitmap(await (await load(file)).blob());
const bytes = (text) => Uint8Array.from(atob(text), (letter) => letter.charCodeAt(0));

function texture(source, colour = true) {
  const t = new THREE.Texture(source);
  t.flipY = false; t.anisotropy = 8; t.colorSpace = colour ? THREE.SRGBColorSpace : THREE.NoColorSpace; t.needsUpdate = true;
  return t;
}

function shape({ p, n, a, u, i, wide }) {
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute('position', new THREE.BufferAttribute(Float32Array.from(new Int16Array(bytes(p).buffer), (v) => v / 10000), 3));
  geometry.setAttribute('normal', new THREE.BufferAttribute(new Int8Array(bytes(n).buffer), 3, true));
  // a: how much light reaches a point. Corners and wheel arches are darker
  const light = bytes(a), colour = new Uint8Array(light.length * 3);
  light.forEach((value, k) => colour.fill(Math.round(255 * (0.12 + 0.88 * (value / 255) ** 1.25)), k * 3, k * 3 + 3));
  geometry.setAttribute('color', new THREE.BufferAttribute(colour, 3, true));
  if (u) {
    const uv = new Uint16Array(bytes(u).buffer);
    for (let k = 1; k < uv.length; k += 2) uv[k] = 65535 - uv[k];
    geometry.setAttribute('uv', new THREE.BufferAttribute(uv, 2, true));
  }
  const index = bytes(i).buffer;
  geometry.setIndex(new THREE.BufferAttribute(wide ? new Uint32Array(index) : new Uint16Array(index), 1));
  return geometry;
}

// Returns a function that makes a car: make(number, colour)
export async function loadCar() {
  const [data, paint, rough, glow] = await Promise.all([load('car.json').then((r) => r.json()), image('paint.webp'), image('rough.webp'), image('glow.webp')]);
  const shapes = {};
  for (const part of ['static', 'front', 'rear']) shapes[part] = Object.entries(data[part]).map(([material, mesh]) => [material, shape(mesh)]);
  const standard = (options) => new THREE.MeshStandardMaterial({ vertexColors: true, ...options });
  const shared = {
    dark: standard({ color: '#141517', roughness: 0.8 }), carbon: standard({ color: '#1b1d1f', roughness: 0.5 }), rubber: standard({ color: '#1d1e20', roughness: 0.88 }),
    rim: standard({ color: '#5d6168', roughness: 0.34, metalness: 0.85 }), disc: standard({ color: '#a7aaae', roughness: 0.4, metalness: 0.9 }), caliper: standard({ color: '#c31a1d', roughness: 0.4 }),
    metal: standard({ color: '#c3c5c9', roughness: 0.28, metalness: 1 }), glass: standard({ color: '#0b0d10', roughness: 0.08 }),
  };
  const roughness = texture(rough, false), lamps = texture(glow);
  const soft = picture(128, 64, (c, w) => {
    c.scale(1, 0.5);
    const g = c.createRadialGradient(64, 64, 8, 64, 64, 64);
    for (const [at, alpha] of [[0, 0.72], [0.55, 0.5], [1, 0]]) g.addColorStop(at, `rgba(0,0,0,${alpha})`);
    c.fillStyle = g; c.fillRect(0, 0, w, 128);
  }, false);
  const shadow = new THREE.MeshBasicMaterial({ map: soft, transparent: true, depthWrite: false, polygonOffset: true, polygonOffsetFactor: -6, polygonOffsetUnits: -6 });

  function skin(number, colour) {
    const canvas = Object.assign(document.createElement('canvas'), { width: paint.width, height: paint.height }), c = canvas.getContext('2d');
    c.fillStyle = colour; c.fillRect(0, 0, canvas.width, canvas.height);
    c.drawImage(paint, 0, 0);
    c.fillStyle = '#0f1012'; c.textAlign = 'center'; c.textBaseline = 'middle';
    for (const [x, y, size, turned] of NUMBERS) {
      c.save(); c.translate(x, y); c.rotate(turned);
      c.font = `700 ${String(number).length > 1 ? size * 0.75 : size}px Bahnschrift, "DIN Alternate", Arial, sans-serif`;
      c.fillText(number, 0, size * 0.05); c.restore();
    }
    return texture(canvas);
  }

  return (number, colour) => {
    const group = new THREE.Group(), body = new THREE.Group();
    const lacquer = { vertexColors: true, clearcoat: 1, clearcoatRoughness: 0.05 };
    const materials = { ...shared,
      paint: new THREE.MeshPhysicalMaterial({ ...lacquer, map: skin(number, colour), roughnessMap: roughness, roughness: 1, emissiveMap: lamps, emissive: '#ffffff', emissiveIntensity: 1.6 }),
      shell: new THREE.MeshPhysicalMaterial({ ...lacquer, color: colour, roughness: 0.4 }) };
    const add = (parent, parts) => parts.forEach(([material, geometry]) => {
      const mesh = new THREE.Mesh(geometry, materials[material]);
      mesh.castShadow = true; mesh.receiveShadow = parent === body; parent.add(mesh);
    });
    add(body, shapes.static);
    const wheels = data.wheels.map(([axle, x, y, z]) => {
      const hub = new THREE.Group(), spin = new THREE.Group(), side = new THREE.Group();
      hub.position.set(x, y, z); side.rotation.y = z > 0 ? Math.PI : 0;
      add(side, shapes[axle]); spin.add(side); hub.add(spin); group.add(hub);
      return { hub, spin, steers: axle === 'front', radius: y * SIZE };
    });
    const under = new THREE.Mesh(new THREE.PlaneGeometry(5.3, 2.7), shadow);
    under.rotation.x = -Math.PI / 2; under.position.y = 0.03; under.renderOrder = 4;
    group.add(body, under); group.scale.setScalar(SIZE);
    return { group, body, wheels, dispose() { materials.paint.map.dispose(); materials.paint.dispose(); materials.shell.dispose(); } };
  };
}
