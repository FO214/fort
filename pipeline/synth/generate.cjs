// Renders the synthetic scans and their ground truth.
//
//   node generate.cjs [--out DIR] [--only house|office]
//
// For each building this writes, under OUT/<building>/:
//
//   scan/          frames layout (scan.json, frames.json, frames/*.jpg)
//   scan_clips/    the same walk as mp4 clips with motion logs (house only)
//   truth.json     camera poses, intrinsics, walls, doors, outline
//   queries/       held-out single frames with their true poses
//   walk/          a second, continuous walk for an app end-to-end test
//
// Pose convention in every truth file: positions are metres in the game's
// top-view frame (x right, y up the page, z height above the floor). `R` is
// the camera-to-world rotation, three rows, for a camera whose own axes are
// x right, y down the picture, z into the scene; so a point seen at camera
// coordinates c sits at world R * c + position. Headings are compass style
// (0 = +y, clockwise), pitch is positive looking up, roll is positive with
// the right side of the phone tipped down.
'use strict';

const fs = require('fs');
const path = require('path');
const { execFileSync } = require('child_process');
const { chromium } = require('playwright');
const B = require('./building.cjs');
const P = require('./paths.cjs');

const HFOV = 68;
const SCAN_FPS = 3;
const VIDEO_FPS = 12;
const PHONE_HEIGHT = 1.35;
const CLIP_SECONDS = 40;
const BUILDINGS = [
  { name: 'house', seed: 11, speed: 1.0, clips: true },
  { name: 'office', seed: 23, speed: 1.15, clips: false },
];

function axes(pose) {
  const h = (pose.heading_deg * Math.PI) / 180;
  const p = (pose.pitch_deg * Math.PI) / 180;
  const r = (pose.roll_deg * Math.PI) / 180;
  const fwd = [Math.sin(h) * Math.cos(p), Math.cos(h) * Math.cos(p), Math.sin(p)];
  const right0 = [Math.cos(h), -Math.sin(h), 0];
  const down0 = [
    fwd[1] * right0[2] - fwd[2] * right0[1],
    fwd[2] * right0[0] - fwd[0] * right0[2],
    fwd[0] * right0[1] - fwd[1] * right0[0],
  ];
  const right = right0.map((v, i) => Math.cos(r) * v + Math.sin(r) * down0[i]);
  const down = right0.map((v, i) => -Math.sin(r) * v + Math.cos(r) * down0[i]);
  return { right, down, fwd };
}

const r6 = (v) => Math.round(v * 1e6) / 1e6;

// Gravity as the phone's motion sensor would report it: a unit vector in
// the camera's own frame (x right, y down the picture, z into the scene).
function gravity(pose) {
  const { right, down, fwd } = axes(pose);
  return [r6(-right[2]), r6(-down[2]), r6(-fwd[2])];
}

function truthPose(pose) {
  const { right, down, fwd } = axes(pose);
  return {
    position: [r6(pose.x), r6(pose.y), r6(pose.z)],
    R: [0, 1, 2].map((i) => [r6(right[i]), r6(down[i]), r6(fwd[i])]),
    heading_deg: r6(pose.heading_deg),
    pitch_deg: r6(pose.pitch_deg),
    roll_deg: r6(pose.roll_deg),
  };
}

function intrinsics(width, height) {
  const f = width / 2 / Math.tan((HFOV * Math.PI) / 360);
  return { width, height, fx: r6(f), fy: r6(f), cx: width / 2, cy: height / 2, hfov_deg: HFOV };
}

async function render(page, pose, width, height, file) {
  const url = await page.evaluate(([p, w, h, fov]) => window.renderPose(p, w, h, fov, 0.92), [pose, width, height, HFOV]);
  fs.writeFileSync(file, Buffer.from(url.slice(url.indexOf(',') + 1), 'base64'));
}

function writeJson(file, data) {
  fs.writeFileSync(file, JSON.stringify(data, null, 1));
}

function pad(n, width = 6) {
  return String(n).padStart(width, '0');
}

function fresh(dir) {
  fs.rmSync(dir, { recursive: true, force: true });
  fs.mkdirSync(dir, { recursive: true });
}

function scanJson(b, clips) {
  return {
    version: 1,
    name: `Synthetic ${b.name}`,
    device: { model: 'synthetic', os: 'three.js', lidar: false },
    phone_height_m: PHONE_HEIGHT,
    created_at: '2026-11-27T10:00:00Z',
    clips,
  };
}

// The second walk through a building: poses ten times a second.
function secondWalk(b, spec) {
  return P.walkPoses(b, P.walkWaypoints(b), {
    seed: spec.seed + 2000, turn_rate_deg: 70, pitch_deg: -4, rate: 10, speed: spec.name === 'house' ? 0.85 : 1.05,
    height: 1.48, sweep_deg: 20, sweep_period: 7.5,
  });
}

async function makeBuilding(page, spec, outRoot) {
  const b = B[spec.name](spec.seed);
  const dir = path.join(outRoot, spec.name);
  fs.mkdirSync(dir, { recursive: true });
  await page.evaluate((desc) => window.buildScene(desc), b);
  const walkOpts = { seed: spec.seed, turn_rate_deg: 55, sweep_deg: 22, sweep_period: 7, pitch_deg: -4 };

  // The scan walk, sampled at the video rate; every fourth pose is a scan frame.
  const dense = P.walkPoses(b, P.scanWaypoints(b), { ...walkOpts, rate: VIDEO_FPS, speed: spec.speed, height: PHONE_HEIGHT });
  const every = VIDEO_FPS / SCAN_FPS;
  const scanPoses = dense.poses.filter((_, i) => i % every === 0);
  // With clips wanted, render every video frame once and reuse every fourth.
  const clipDir = path.join(dir, 'scan_clips');
  const tmp = path.join(clipDir, 'tmp');
  if (spec.clips) {
    fresh(tmp);
    for (let i = 0; i < dense.poses.length; i++) {
      await render(page, dense.poses[i], 960, 540, path.join(tmp, `${pad(i)}.jpg`));
      if (i % 200 === 0) console.log(`  ${spec.name} video frame ${i}/${dense.poses.length}`);
    }
  }
  const scanDir = path.join(dir, 'scan');
  fresh(path.join(scanDir, 'frames'));
  const frames = [];
  for (let i = 0; i < scanPoses.length; i++) {
    const file = `frames/${pad(i)}.jpg`;
    if (spec.clips) fs.copyFileSync(path.join(tmp, `${pad(i * every)}.jpg`), path.join(scanDir, file));
    else await render(page, scanPoses[i], 960, 540, path.join(scanDir, file));
    frames.push({ file, t: scanPoses[i].t, g: gravity(scanPoses[i]), steps: scanPoses[i].steps });
    if (i % 50 === 0) console.log(`  ${spec.name} scan frame ${i}/${scanPoses.length}`);
  }
  writeJson(path.join(scanDir, 'frames.json'), { fps: SCAN_FPS, fov_h_deg: HFOV, frames });
  writeJson(path.join(scanDir, 'scan.json'), scanJson(b, []));

  writeJson(path.join(dir, 'truth.json'), {
    building: b.name,
    seed: b.seed,
    convention: 'metres; x right, y up the page, z height above the floor; R is camera-to-world for a camera with x right, y down, z forward; headings 0 = +y, clockwise',
    phone_height_m: PHONE_HEIGHT,
    path_length_m: r6(dense.length),
    intrinsics: intrinsics(960, 540),
    frames: scanPoses.map((p, i) => ({ file: frames[i].file, t: p.t, ...truthPose(p) })),
    outline: b.outline,
    walls: b.walls,
    wall_thickness_m: b.wall_thickness,
    wall_height_m: b.wall_height,
    doors: b.doors.map((d) => [d.x1, d.y1, d.x2, d.y2]),
    door_rooms: b.doors.map((d) => d.room),
    rooms: b.rooms.map((r) => ({ id: r.id, kind: r.kind, rect: [r.x0, r.y0, r.x1, r.y1] })),
    furniture: b.furniture.map((f) => [f.x0, f.y0, f.x1, f.y1, f.h]),
  });

  // The same walk as a phone would upload it: short clips plus motion logs.
  if (spec.clips) {
    const perClip = CLIP_SECONDS * VIDEO_FPS;
    const clips = [];
    for (let c = 0; c * perClip < dense.poses.length; c++) {
      const first = c * perClip;
      const count = Math.min(perClip, dense.poses.length - first);
      const name = `clip-${pad(c, 3)}`;
      execFileSync('ffmpeg', ['-y', '-loglevel', 'error', '-framerate', String(VIDEO_FPS), '-start_number', String(first),
        '-i', path.join(tmp, '%06d.jpg'), '-frames:v', String(count), '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-crf', '20',
        path.join(clipDir, `${name}.mp4`)]);
      const t0 = dense.poses[first].t;
      const samples = [];
      for (let i = first; i < first + count; i++) {
        const p = dense.poses[i];
        samples.push({ t: r6(p.t - t0), g: gravity(p), steps: p.steps });
      }
      writeJson(path.join(clipDir, `${name}.json`), { fov_h_deg: HFOV, samples });
      clips.push({ file: `${name}.mp4`, log: `${name}.json`, duration_s: r6(count / VIDEO_FPS) });
    }
    fs.rmSync(tmp, { recursive: true, force: true });
    writeJson(path.join(clipDir, 'scan.json'), scanJson(b, clips));
    writeJson(path.join(clipDir, 'track.json'), {
      note: 'true pose at every video frame, for checking a map built from the clips; t is seconds from the start of the scan',
      fps: VIDEO_FPS,
      poses: dense.poses.map((p) => ({ t: p.t, ...truthPose(p) })),
    });
  }

  // Held-out single frames.
  const qDir = path.join(dir, 'queries');
  fresh(qDir);
  const queries = P.queryPoses(b, scanPoses, 80, spec.seed + 1000);
  const qList = [];
  for (let i = 0; i < queries.length; i++) {
    const file = `${pad(i, 3)}.jpg`;
    await render(page, queries[i], 640, 360, path.join(qDir, file));
    qList.push({ file, room: queries[i].room, g: gravity(queries[i]), ...truthPose(queries[i]) });
  }
  writeJson(path.join(qDir, 'queries.json'), { hfov_deg: HFOV, intrinsics: intrinsics(640, 360), queries: qList });

  // A second walk, for whoever tests the app end to end.
  const wDir = path.join(dir, 'walk');
  fresh(path.join(wDir, 'frames'));
  const walk = secondWalk(b, spec);
  const wFrames = [];
  for (let i = 0; i < walk.poses.length; i += 5) {
    const file = `frames/${pad(i / 5, 4)}.jpg`;
    await render(page, walk.poses[i], 640, 360, path.join(wDir, file));
    wFrames.push({ t: walk.poses[i].t, file });
  }
  writeJson(path.join(wDir, 'walk.json'), {
    hfov_deg: HFOV,
    poses: walk.poses.map((p) => ({ t: p.t, x: r6(p.x), y: r6(p.y), z: r6(p.z), heading_deg: r6(p.heading_deg), pitch_deg: r6(p.pitch_deg), roll_deg: r6(p.roll_deg), steps: p.steps })),
    frames: wFrames,
  });
  console.log(`${spec.name}: ${scanPoses.length} scan frames over ${dense.duration.toFixed(1)} s and ${dense.length.toFixed(1)} m, ${queries.length} queries, walk ${walk.duration.toFixed(1)} s with ${wFrames.length} frames`);
}

// Opens headless Chromium on a page that has three.js and the scene code.
async function openPage() {
  const threeDir = path.dirname(path.dirname(require.resolve('three')));
  const files = {
    '/index.html': ['text/html', '<!doctype html><canvas id="view" width="960" height="540"></canvas><script type="module" src="/scene_page.js"></script>'],
    '/three.module.js': ['text/javascript', fs.readFileSync(path.join(threeDir, 'build', 'three.module.js'), 'utf8')],
    '/scene_page.js': ['text/javascript', fs.readFileSync(path.join(__dirname, 'scene_page.js'), 'utf8')],
  };
  const browser = await chromium.launch({ args: ['--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'] });
  const page = await browser.newPage({ viewport: { width: 1000, height: 600 } });
  page.on('pageerror', (e) => { console.error('page error:', e.message); process.exitCode = 1; });
  await page.route('**/*', (route) => {
    const hit = files[new URL(route.request().url()).pathname];
    return hit ? route.fulfill({ contentType: hit[0], body: hit[1] }) : route.fulfill({ status: 404, body: '' });
  });
  await page.goto('http://synth.local/index.html');
  await page.waitForFunction('window.sceneReady === true');
  return { browser, page };
}

async function main() {
  const args = process.argv.slice(2);
  const opt = (name, fallback) => (args.includes(name) ? args[args.indexOf(name) + 1] : fallback);
  const outRoot = path.resolve(opt('--out', path.join(__dirname, '..', 'data')));
  const only = opt('--only', null);
  const { browser, page } = await openPage();
  for (const spec of BUILDINGS) {
    if (only && spec.name !== only) continue;
    const started = Date.now();
    await makeBuilding(page, spec, outRoot);
    console.log(`  took ${((Date.now() - started) / 1000).toFixed(0)} s`);
  }
  await browser.close();
}

if (require.main === module) {
  main().catch((e) => { console.error(e); process.exit(1); });
}

module.exports = { openPage, render, secondWalk, BUILDINGS, HFOV };
