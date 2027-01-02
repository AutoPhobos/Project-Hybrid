// Rounds the planned line for the picture. The app plans it from point to point, with corners in between.
// This changes only what you see: the cars get their steering from the app, not from here.
const FINE = 12;         // points per piece of track
const ROUNDING = 0.39;   // in pieces (one is 36 cm). More is softer, but cuts short curves less

// lines: for every section the places across the lane, from -1 (left) to 1 (right). Returns the same, rounded over the whole lap
export function soften(lines, sections) {
  const steps = sections.map(({ pieces }) => Math.max(1, pieces) * FINE);
  const corners = lines.flatMap((line, i) => Array.from({ length: steps[i] }, (_, k) => placeOn(line, k / steps[i])));
  const soft = average(corners);
  // Rounding takes something away from every curve. So first add what would be lost.
  const smooth = average(corners.map((place, i) => 2 * place - soft[i])).map((place) => Math.min(1, Math.max(-1, place)));
  let first = 0;
  return steps.map((count) => {
    const line = Array.from({ length: count + 1 }, (_, k) => smooth[(first + k) % smooth.length]);
    first += count;
    return line;
  });
}

// The place on one of these lines. progress: 0 to 1 in its section
export function placeOn(line, progress) {
  const exact = Math.min(1, Math.max(0, progress)) * (line.length - 1), i = Math.min(Math.floor(exact), line.length - 2);
  return line[i] + (line[i + 1] - line[i]) * (exact - i);
}

// Every place becomes the average of the places around it. The near ones count more.
function average(places) {
  const width = ROUNDING * FINE, reach = Math.ceil(3 * width), lap = places.length;
  const weights = Array.from({ length: 2 * reach + 1 }, (_, i) => Math.exp(-(((i - reach) / width) ** 2) / 2)), total = weights.reduce((a, b) => a + b);
  return places.map((_, at) => weights.reduce((sum, weight, i) => sum + weight * places[(((at + i - reach) % lap) + lap) % lap], 0) / total);
}
