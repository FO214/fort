// A building's second walk again, as a film: a frame every 0.2 s rather
// than every 0.5 s. The app's end-to-end test plays these frames into the
// app's camera in real time, and a picture that is half a second old would
// be a quarter of a metre out before the app had done anything.
//
//   node dense_walk.cjs [--only house|office] [--out DIR] [--every 2]
//
// Writes <building>/walk_dense/ in the same format as walk/: frames/NNNN.jpg
// and walk.json { hfov_deg, poses (ten a second), frames [{ t, file }] }.
// The poses are the same ones walk/ has; only more of them are rendered.
const fs = require('fs');
const path = require('path');
const B = require('./building.cjs');
const { openPage, render, secondWalk, BUILDINGS, HFOV } = require('./generate.cjs');

const r6 = (v) => Math.round(v * 1e6) / 1e6;

async function main() {
  const args = process.argv.slice(2);
  const opt = (name, fallback) => (args.includes(name) ? args[args.indexOf(name) + 1] : fallback);
  const outRoot = path.resolve(opt('--out', path.join(__dirname, '..', 'data')));
  const only = opt('--only', 'house');
  const every = Math.max(1, Number(opt('--every', 2)));
  const { browser, page } = await openPage();
  for (const spec of BUILDINGS) {
    if (only && spec.name !== only) continue;
    const b = B[spec.name](spec.seed);
    await page.evaluate((desc) => window.buildScene(desc), b);
    const dir = path.join(outRoot, spec.name, 'walk_dense');
    fs.rmSync(dir, { recursive: true, force: true });
    fs.mkdirSync(path.join(dir, 'frames'), { recursive: true });
    const walk = secondWalk(b, spec);
    const frames = [];
    for (let i = 0; i < walk.poses.length; i += every) {
      const file = `frames/${String(i / every).padStart(4, '0')}.jpg`;
      await render(page, walk.poses[i], 640, 360, path.join(dir, file));
      frames.push({ t: walk.poses[i].t, file });
    }
    fs.writeFileSync(path.join(dir, 'walk.json'), JSON.stringify({
      hfov_deg: HFOV,
      poses: walk.poses.map((p) => ({ t: p.t, x: r6(p.x), y: r6(p.y), z: r6(p.z), heading_deg: r6(p.heading_deg), pitch_deg: r6(p.pitch_deg), roll_deg: r6(p.roll_deg), steps: p.steps })),
      frames,
    }));
    console.log(`${spec.name}: ${frames.length} frames of a ${walk.duration.toFixed(1)} s walk`);
  }
  await browser.close();
}

main().catch((e) => { console.error(e); process.exit(1); });
