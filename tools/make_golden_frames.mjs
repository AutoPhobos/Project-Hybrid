// Writes the reference frames for tests/test_protocol.py, using the original protocol.js.
// You only need this (and Node) when HybridX changes its protocol.
//
//   git clone https://github.com/l4ci/HybridX ../HybridX
//   node tools/make_golden_frames.mjs ../HybridX > tests/data/golden_frames.json
import { execFileSync } from 'node:child_process';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const dir = process.argv[2];
if (!dir) throw new Error('usage: node tools/make_golden_frames.mjs <HybridX folder>');
const { raw } = await import(pathToFileURL(resolve(dir, 'protocol.js')));
const commit = execFileSync('git', ['-C', dir, 'rev-parse', 'HEAD'], { encoding: 'utf8' }).trim();

const ASSIST = 0x22, FLAGS = 0x22;                      // the defaults
const inputs = [];
// Every throttle and steer value, and far outside the limits to test the clamping.
for (let v = -200; v <= 200; v++) inputs.push([v, 0, ASSIST, FLAGS], [0, v, ASSIST, FLAGS]);
// All assist levels with all light combinations, in track mode and free mode.
for (const throttle of [-64, 0, 40, 127])
  for (const steer of [-127, 0, 127])
    for (const assist of [0x22, 0x42, 0x52, 0x60, 0x62])
      for (const mode of [0x20, 0x80])
        for (let lights = 0; lights < 8; lights++) inputs.push([throttle, steer, assist, mode | lights]);

const rows = inputs.map(([throttle, steer, assist, flags]) => {
  const bytes = raw.command({ throttleDelta: throttle, steer7: steer, assist, flags });
  return JSON.stringify([throttle, steer, assist, flags, Buffer.from(bytes).toString('hex')]);
});
console.log(`{"source": "https://github.com/l4ci/HybridX protocol.js", "commit": "${commit}",
"columns": ["throttle", "steer", "assist", "flags", "frame"],
"frames": [\n${rows.join(',\n')}\n]}`);
