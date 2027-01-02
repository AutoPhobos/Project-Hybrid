// The flat drawing of the track. It is only used if the 3D view can't start on this computer.
// The app sends the middle of the road as points in cm, for every section. Here they only get
// turned and scaled, so that the track fills the drawing.
import { soften } from './smooth.js';

const SVG = 'http://www.w3.org/2000/svg';
const WIDTH = 800, HEIGHT = 460, MARGIN = 45;
const ROAD = 15;   // cm; how wide the road is drawn. The real width is not measured
const LARGEST = 3;   // pixels per cm, or the first piece would fill the page
let roadLayer, markerLayer;
let paths = [], scale = 1;   // paths[i]: the points of section i in the drawing

function draw(d, className, width) {
  const element = document.createElementNS(SVG, 'path');
  element.setAttribute('d', d);
  element.setAttribute('class', className);
  if (width) element.style.strokeWidth = width;
  roadLayer.append(element);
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

function drawRoad(map, lines) {
  roadLayer.replaceChildren();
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
  if (lines) drawLine(soften(lines, map.sections), road);
  map.sections.forEach((section, i) => {
    if (!section.start) return;
    across(i, 0, 'line', edge);
    const tip = aside(i, 0.62, 0), back = [aside(i, 0.38, -road * 0.2), aside(i, 0.38, road * 0.2)];   // where the cars go
    draw(through([back[0], tip, back[1]]), 'arrow');
  });
}

// The planned place in the lane, for every section a list of values from -1 (left) to 1 (right).
const lane = (road) => road * 0.28;   // how far from the middle the line is drawn
function drawLine(lines, road) {
  if (!lines.some((line) => line.some((place) => place !== 0))) return;
  const points = lines.flatMap((line, i) => line.map((place, step) => aside(i, step / (line.length - 1), place * lane(road))));
  draw(`${through(points)} Z`, 'plan');
}

const markers = {};   // by car id
function placeCars(cars) {
  for (const [id, marker] of Object.entries(markers)) {
    if (!cars.some((car) => car.id === id)) { marker.remove(); delete markers[id]; }
  }
  for (const car of cars) {
    const marker = markers[car.id] ??= makeMarker(car);
    const { index, progress } = car.place;
    const { x, y } = aside(index, progress, car.lane * lane(ROAD * scale));
    marker.style.transform = `translate(${x}px, ${y}px)`;
    if (!marker.isConnected) markerLayer.append(marker);   // only now, or it would fly in from the corner
  }
}
function makeMarker(car) {
  const group = document.createElementNS(SVG, 'g'), circle = document.createElementNS(SVG, 'circle'), text = document.createElementNS(SVG, 'text');
  group.setAttribute('class', 'marker');
  circle.setAttribute('r', 15);
  circle.style.fill = car.colour;
  text.textContent = car.number;
  group.append(circle, text);
  return group;
}

// The same functions as the 3D view has, as far as a drawing can have them
export function createDrawing(svg) {
  [roadLayer, markerLayer] = svg.children;
  return { setTrack: drawRoad, setCars: (cars) => placeCars(cars.filter((car) => car.place)), setPlan: (visible) => svg.classList.toggle('no-plan', !visible) };
}
