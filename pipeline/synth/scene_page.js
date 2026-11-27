// Runs inside headless Chromium. Builds the three.js scene for one building
// and renders single frames on request.
//
// The building description uses the game's top-view axes (x right, y up the
// page, z height). three.js is y-up, so a map point (x, y, z) is drawn at
// three.js (x, z, -y). That is a rotation, not a mirror: left stays left.
//
// SIFT needs texture to hold on to, so every surface gets its own seeded,
// non-repeating picture: blotchy paint, stripes or bricks, posters with
// text, scuffs, a tiled floor with rugs, a panelled ceiling with lights.
// Furniture is covered the same way as the walls. The pictures carry fine
// speckle as well as large shapes: a camera a metre from a wall sees only a
// square metre of it, and without small detail that view is a blur with
// nothing in it to match.
import * as THREE from '/three.module.js';

const WALL_PPM = 224;     // texture pixels per metre on walls
const FLOOR_PPM = 128;

function rng(seed) {
  let a = seed >>> 0;
  const next = () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
  next.range = (lo, hi) => lo + (hi - lo) * next();
  next.int = (lo, hi) => Math.floor(next.range(lo, hi + 1));
  next.pick = (list) => list[Math.floor(next() * list.length)];
  return next;
}

function hsl(h, s, l) {
  return `hsl(${Math.round(h)}, ${Math.round(s)}%, ${Math.round(l)}%)`;
}

function makeCanvas(w, h) {
  const c = document.createElement('canvas');
  c.width = Math.max(4, Math.round(w));
  c.height = Math.max(4, Math.round(h));
  return c;
}

// Soft random blotches: a tiny random image stretched over the whole canvas.
function blotches(ctx, rand, cell, alpha, mode = 'overlay') {
  const { width: w, height: h } = ctx.canvas;
  const gw = Math.ceil(w / cell) + 1;
  const gh = Math.ceil(h / cell) + 1;
  const small = makeCanvas(gw, gh);
  const sctx = small.getContext('2d');
  const img = sctx.createImageData(small.width, small.height);
  for (let i = 0; i < img.data.length; i += 4) {
    const v = Math.floor(rand() * 256);
    img.data[i] = v;
    img.data[i + 1] = v;
    img.data[i + 2] = v;
    img.data[i + 3] = 255;
  }
  sctx.putImageData(img, 0, 0);
  ctx.save();
  ctx.globalAlpha = alpha;
  ctx.globalCompositeOperation = mode;
  ctx.imageSmoothingEnabled = true;
  ctx.drawImage(small, 0, 0, small.width, small.height, 0, 0, w, h);
  ctx.restore();
}

function speckles(ctx, rand, count, maxR) {
  const { width: w, height: h } = ctx.canvas;
  for (let i = 0; i < count; i++) {
    ctx.fillStyle = hsl(rand.range(0, 360), rand.range(0, 60), rand.range(10, 90));
    ctx.globalAlpha = rand.range(0.25, 0.9);
    const r = rand.range(0.8, maxR);
    const x = rand.range(0, w);
    const y = rand.range(0, h);
    if (rand() < 0.5) {
      ctx.beginPath();
      ctx.arc(x, y, r, 0, 6.3);
      ctx.fill();
    } else {
      ctx.fillRect(x, y, r * rand.range(1, 3), r * rand.range(1, 3));
    }
  }
  ctx.globalAlpha = 1;
}

const LETTERS = 'ABCDEFGHJKLMNPQRSTUVWXYZ0123456789';

function word(rand, n) {
  let s = '';
  for (let i = 0; i < n; i++) s += LETTERS[Math.floor(rand() * LETTERS.length)];
  return s;
}

// A framed rectangle with something busy inside: text, shapes or a chart.
function poster(ctx, rand, x, y, w, h) {
  ctx.save();
  ctx.fillStyle = hsl(rand.range(0, 360), 30, 15);
  ctx.fillRect(x - 5, y - 5, w + 10, h + 10);
  ctx.fillStyle = hsl(rand.range(0, 360), rand.range(20, 80), rand.range(70, 95));
  ctx.fillRect(x, y, w, h);
  ctx.beginPath();
  ctx.rect(x, y, w, h);
  ctx.clip();
  const kind = rand.int(0, 3);
  if (kind === 0) {
    let ty = y + 6;
    while (ty < y + h - 8) {
      const size = rand.int(9, 34);
      ctx.font = `${rand() < 0.5 ? 'bold ' : ''}${size}px ${rand.pick(['sans-serif', 'serif', 'monospace'])}`;
      ctx.fillStyle = hsl(rand.range(0, 360), rand.range(30, 90), rand.range(10, 40));
      ctx.textBaseline = 'top';
      ctx.fillText(`${word(rand, rand.int(2, 6))} ${word(rand, rand.int(1, 5))} ${word(rand, rand.int(2, 7))}`, x + rand.range(2, 14), ty);
      ty += size * 1.25;
    }
  } else if (kind === 1) {
    for (let i = 0; i < 14; i++) {
      ctx.fillStyle = hsl(rand.range(0, 360), rand.range(50, 95), rand.range(25, 65));
      ctx.beginPath();
      const px = x + rand.range(0, w);
      const py = y + rand.range(0, h);
      const n = rand.int(3, 6);
      const r = rand.range(8, Math.min(w, h) * 0.3);
      for (let k = 0; k < n; k++) {
        const a = (k / n) * 6.283 + rand.range(-0.4, 0.4);
        ctx.lineTo(px + Math.cos(a) * r * rand.range(0.5, 1), py + Math.sin(a) * r * rand.range(0.5, 1));
      }
      ctx.closePath();
      ctx.fill();
    }
  } else if (kind === 2) {
    const cols = rand.int(4, 9);
    const rows = rand.int(3, 7);
    for (let i = 0; i < cols; i++) {
      for (let j = 0; j < rows; j++) {
        ctx.fillStyle = hsl(rand.range(0, 360), rand.range(40, 90), rand.range(20, 80));
        const cw = w / cols;
        const ch = h / rows;
        if (rand() < 0.75) ctx.fillRect(x + i * cw + 2, y + j * ch + 2, cw * rand.range(0.4, 0.95), ch * rand.range(0.4, 0.95));
      }
    }
  } else {
    blotches(ctx, rand, 9, 1.0, 'source-over');
    for (let i = 0; i < 9; i++) {
      ctx.strokeStyle = hsl(rand.range(0, 360), 80, rand.range(20, 60));
      ctx.lineWidth = rand.range(2, 6);
      ctx.beginPath();
      ctx.moveTo(x + rand.range(0, w), y + rand.range(0, h));
      ctx.bezierCurveTo(x + rand.range(0, w), y + rand.range(0, h), x + rand.range(0, w), y + rand.range(0, h), x + rand.range(0, w), y + rand.range(0, h));
      ctx.stroke();
    }
    ctx.fillStyle = '#111';
    ctx.font = `bold ${rand.int(14, 30)}px sans-serif`;
    ctx.fillText(word(rand, rand.int(3, 6)), x + 6, y + h - rand.range(10, 40));
  }
  ctx.restore();
}

function wallTexture(lengthM, heightM, seed) {
  const rand = rng(seed);
  const ppm = Math.min(WALL_PPM, 4096 / lengthM);
  const c = makeCanvas(lengthM * ppm, heightM * ppm);
  const ctx = c.getContext('2d');
  const { width: w, height: h } = c;
  const hue = rand.range(0, 360);
  const sat = rand.range(18, 55);
  const light = rand.range(58, 82);
  ctx.fillStyle = hsl(hue, sat, light);
  ctx.fillRect(0, 0, w, h);
  const style = rand.int(0, 3);
  if (style === 0) {
    let x = 0;
    while (x < w) {
      const sw = rand.range(5, 46);
      ctx.fillStyle = hsl(hue + rand.range(-25, 25), sat + rand.range(-10, 20), light + rand.range(-16, 10));
      ctx.fillRect(x, 0, sw, h);
      x += sw;
    }
  } else if (style === 1) {
    const rowH = 0.11 * ppm;
    for (let y = 0; y < h; y += rowH) {
      let x = -rand.range(0, 30);
      while (x < w) {
        const bw = rand.range(0.18, 0.42) * ppm;
        ctx.fillStyle = hsl(hue + rand.range(-18, 18), sat + rand.range(-8, 18), light + rand.range(-20, 8));
        ctx.fillRect(x + 1, y + 1, bw - 2, rowH - 2);
        x += bw;
      }
    }
  } else if (style === 2) {
    const dado = h - rand.range(0.8, 1.1) * ppm;
    ctx.fillStyle = hsl(hue + rand.range(100, 220), sat, light - 20);
    ctx.fillRect(0, dado, w, h - dado);
    let x = 0;
    while (x < w) {
      x += rand.range(0.12, 0.5) * ppm;
      ctx.fillStyle = hsl(hue, sat, light - rand.range(25, 40));
      ctx.fillRect(x, dado, rand.range(2, 5), h - dado);
    }
    ctx.fillStyle = hsl(hue, 20, 25);
    ctx.fillRect(0, dado - 4, w, 6);
  }
  blotches(ctx, rand, 90, 0.5);
  blotches(ctx, rand, 22, 0.35);
  blotches(ctx, rand, 5, 0.25);
  speckles(ctx, rand, Math.round(lengthM * heightM * 1100), 4.5);
  // A few long scribbles, like cables or cracks.
  for (let i = 0; i < Math.ceil(lengthM * 0.8); i++) {
    ctx.strokeStyle = hsl(rand.range(0, 360), rand.range(10, 70), rand.range(15, 45));
    ctx.lineWidth = rand.range(1.5, 4);
    ctx.beginPath();
    const x0 = rand.range(0, w);
    ctx.moveTo(x0, rand.range(0, h));
    ctx.bezierCurveTo(x0 + rand.range(-200, 200), rand.range(0, h), x0 + rand.range(-300, 300), rand.range(0, h), x0 + rand.range(-400, 400), rand.range(0, h));
    ctx.stroke();
  }
  // Posters and notices at about eye height.
  let x = rand.range(0.1, 0.7) * ppm;
  while (x < w - 0.3 * ppm) {
    const pw = rand.range(0.28, 0.95) * ppm;
    const ph = rand.range(0.25, 0.85) * ppm;
    const top = h - rand.range(1.0, 1.75) * ppm - ph / 2;
    if (x + pw < w - 8) poster(ctx, rand, x, Math.max(8, top), pw, ph);
    x += pw + rand.range(0.15, 1.1) * ppm;
  }
  // Stencilled labels low on the wall and a skirting board with marks.
  for (let i = 0; i < Math.ceil(lengthM * 1.2); i++) {
    ctx.fillStyle = hsl(rand.range(0, 360), 50, rand.range(10, 35));
    ctx.font = `bold ${rand.int(12, 40)}px ${rand.pick(['sans-serif', 'monospace'])}`;
    ctx.fillText(word(rand, rand.int(2, 5)), rand.range(0, w), h - rand.range(0.15, 0.95) * ppm);
  }
  const skirt = 0.09 * ppm;
  ctx.fillStyle = hsl(hue + 180, 15, 22);
  ctx.fillRect(0, h - skirt, w, skirt);
  for (let sx = 0; sx < w; sx += rand.range(6, 60)) {
    ctx.fillStyle = hsl(0, 0, rand.range(35, 85));
    ctx.fillRect(sx, h - skirt + rand.range(1, 6), rand.range(2, 9), rand.range(2, 7));
  }
  return c;
}

function floorTexture(widthM, depthM, seed) {
  const rand = rng(seed);
  const c = makeCanvas(widthM * FLOOR_PPM, depthM * FLOOR_PPM);
  const ctx = c.getContext('2d');
  const { width: w, height: h } = c;
  const hue = rand.range(15, 45);
  const tile = rand.range(0.38, 0.5) * FLOOR_PPM;
  for (let y = 0; y < h; y += tile) {
    for (let x = 0; x < w; x += tile) {
      ctx.fillStyle = hsl(hue + rand.range(-12, 12), rand.range(15, 45), rand.range(38, 70));
      ctx.fillRect(x + 1.5, y + 1.5, tile - 3, tile - 3);
      // Each tile carries its own mark so no two look the same.
      ctx.fillStyle = hsl(rand.range(0, 360), rand.range(20, 70), rand.range(20, 60));
      ctx.globalAlpha = 0.55;
      ctx.fillRect(x + rand.range(4, tile - 16), y + rand.range(4, tile - 16), rand.range(4, 14), rand.range(4, 14));
      ctx.globalAlpha = 1;
    }
  }
  blotches(ctx, rand, 120, 0.5);
  blotches(ctx, rand, 30, 0.35);
  blotches(ctx, rand, 6, 0.22);
  speckles(ctx, rand, Math.round(widthM * depthM * 500), 4);
  for (let i = 0; i < Math.round(widthM * depthM * 0.12); i++) {
    const rw = rand.range(0.5, 1.6) * FLOOR_PPM;
    const rh = rand.range(0.4, 1.1) * FLOOR_PPM;
    const rx = rand.range(0, w - rw);
    const ry = rand.range(0, h - rh);
    ctx.fillStyle = hsl(rand.range(0, 360), rand.range(40, 80), rand.range(25, 55));
    ctx.fillRect(rx, ry, rw, rh);
    ctx.save();
    ctx.beginPath();
    ctx.rect(rx, ry, rw, rh);
    ctx.clip();
    for (let k = 0; k < 16; k++) {
      ctx.fillStyle = hsl(rand.range(0, 360), rand.range(40, 90), rand.range(30, 75));
      ctx.fillRect(rx + rand.range(0, rw), ry + rand.range(0, rh), rand.range(6, 40), rand.range(6, 40));
    }
    ctx.restore();
    ctx.strokeStyle = hsl(rand.range(0, 360), 60, 20);
    ctx.lineWidth = 5;
    ctx.strokeRect(rx + 4, ry + 4, rw - 8, rh - 8);
  }
  return c;
}

function ceilingTexture(widthM, depthM, seed) {
  const rand = rng(seed);
  const ppm = 96;
  const c = makeCanvas(widthM * ppm, depthM * ppm);
  const ctx = c.getContext('2d');
  const { width: w, height: h } = c;
  const panel = 0.6 * ppm;
  for (let y = 0; y < h; y += panel) {
    for (let x = 0; x < w; x += panel) {
      ctx.fillStyle = hsl(rand.range(30, 70), rand.range(4, 16), rand.range(70, 92));
      ctx.fillRect(x + 1.5, y + 1.5, panel - 3, panel - 3);
      if (rand() < 0.12) {
        ctx.fillStyle = '#fffef0';
        ctx.fillRect(x + 8, y + 8, panel - 16, panel - 16);
        ctx.strokeStyle = '#555';
        ctx.lineWidth = 3;
        ctx.strokeRect(x + 8, y + 8, panel - 16, panel - 16);
      } else if (rand() < 0.35) {
        ctx.fillStyle = hsl(rand.range(0, 360), 30, rand.range(35, 60));
        ctx.beginPath();
        ctx.arc(x + rand.range(10, panel - 10), y + rand.range(10, panel - 10), rand.range(3, 9), 0, 6.3);
        ctx.fill();
      }
    }
  }
  blotches(ctx, rand, 70, 0.4);
  blotches(ctx, rand, 12, 0.25);
  speckles(ctx, rand, Math.round(widthM * depthM * 120), 3.5);
  return c;
}

function material(canvas, renderer) {
  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.anisotropy = Math.min(4, renderer.capabilities.getMaxAnisotropy());
  return new THREE.MeshLambertMaterial({ map: tex });
}

let renderer = null;
let scene = null;
let camera = null;

window.buildScene = (b) => {
  if (!renderer) {
    const canvas = document.getElementById('view');
    renderer = new THREE.WebGLRenderer({ canvas, antialias: true, preserveDrawingBuffer: true });
    renderer.setPixelRatio(1);
  }
  scene = new THREE.Scene();
  scene.background = new THREE.Color(0x202428);
  const H = b.wall_height;
  const T = b.wall_thickness;
  let surface = 0;
  const seedFor = () => (b.seed * 7919 + 104729 * ++surface) >>> 0;
  const plain = new THREE.MeshLambertMaterial({ color: 0x8a8378 });

  const floor = new THREE.Mesh(new THREE.PlaneGeometry(b.width, b.depth), material(floorTexture(b.width, b.depth, seedFor()), renderer));
  floor.rotation.x = -Math.PI / 2;
  floor.position.set(b.width / 2, 0, -b.depth / 2);
  scene.add(floor);
  const ceiling = new THREE.Mesh(new THREE.PlaneGeometry(b.width, b.depth), material(ceilingTexture(b.width, b.depth, seedFor()), renderer));
  ceiling.rotation.x = Math.PI / 2;
  ceiling.position.set(b.width / 2, H, -b.depth / 2);
  scene.add(ceiling);

  // Each solid wall piece is a box. Its two long faces get their own pictures.
  // Ends reach almost half a thickness past the centre line so corners close.
  const addWallBox = (x1, y1, x2, y2, z0, z1, extend) => {
    const alongX = Math.abs(y2 - y1) < 1e-9;
    const len = (alongX ? Math.abs(x2 - x1) : Math.abs(y2 - y1)) + 2 * extend;
    const hgt = z1 - z0;
    const faceA = material(wallTexture(len, hgt, seedFor()), renderer);
    const faceB = material(wallTexture(len, hgt, seedFor()), renderer);
    const geo = alongX ? new THREE.BoxGeometry(len, hgt, T) : new THREE.BoxGeometry(T, hgt, len);
    const mats = alongX ? [plain, plain, plain, plain, faceA, faceB] : [faceA, faceB, plain, plain, plain, plain];
    const mesh = new THREE.Mesh(geo, mats);
    mesh.position.set((x1 + x2) / 2, (z0 + z1) / 2, -(y1 + y2) / 2);
    scene.add(mesh);
  };
  for (const [x1, y1, x2, y2] of b.walls) addWallBox(x1, y1, x2, y2, 0, H, T / 2 - 0.002);
  for (const d of b.doors) addWallBox(d.x1, d.y1, d.x2, d.y2, b.door_height, H, 0);

  // Furniture: every face gets a picture as detailed as a wall's, so a
  // cabinet seen from close by is not a featureless blur.
  for (const f of b.furniture) {
    const w = f.x1 - f.x0;
    const d = f.y1 - f.y0;
    const geo = new THREE.BoxGeometry(w, f.h, d);
    const faceSizes = [[d, f.h], [d, f.h], [w, d], [w, d], [w, f.h], [w, f.h]];
    const mats = faceSizes.map(([fw, fh]) => material(wallTexture(fw, fh, seedFor()), renderer));
    const mesh = new THREE.Mesh(geo, mats);
    mesh.position.set((f.x0 + f.x1) / 2, f.h / 2, -(f.y0 + f.y1) / 2);
    scene.add(mesh);
  }

  // Light: mostly even, with two directional lights so adjoining walls differ
  // in brightness, and a lamp in every room for some falloff.
  scene.add(new THREE.AmbientLight(0xffffff, 1.45));
  const sunA = new THREE.DirectionalLight(0xfff2dd, 0.9);
  sunA.position.set(0.6, 1.0, 0.35);
  scene.add(sunA);
  const sunB = new THREE.DirectionalLight(0xdde8ff, 0.6);
  sunB.position.set(-0.5, 0.2, -0.8);
  scene.add(sunB);
  for (const room of b.rooms) {
    if (room.kind !== 'room') continue;
    const lamp = new THREE.PointLight(0xffffff, 1.6, 7, 1.0);
    lamp.position.set((room.x0 + room.x1) / 2, H - 0.3, -(room.y0 + room.y1) / 2);
    scene.add(lamp);
  }
  camera = new THREE.PerspectiveCamera(40, 16 / 9, 0.05, 80);
  return surface;
};

// Unit vectors of the camera (right, down, forward) in map axes.
function cameraAxes(pose) {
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

window.renderPose = (pose, width, height, hfovDeg, quality) => {
  renderer.setSize(width, height, false);
  camera.aspect = width / height;
  camera.fov = (2 * Math.atan(Math.tan((hfovDeg * Math.PI) / 360) * (height / width)) * 180) / Math.PI;
  camera.updateProjectionMatrix();
  const { right, down, fwd } = cameraAxes(pose);
  const t = (v) => new THREE.Vector3(v[0], v[2], -v[1]);
  const basis = new THREE.Matrix4().makeBasis(t(right), t(down).negate(), t(fwd).negate());
  camera.quaternion.setFromRotationMatrix(basis);
  camera.position.set(pose.x, pose.z, -pose.y);
  renderer.render(scene, camera);
  return renderer.domElement.toDataURL('image/jpeg', quality);
};

window.sceneReady = true;
