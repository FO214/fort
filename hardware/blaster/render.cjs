// Pictures of the blaster from its STL files: three.js in a headless browser.
//   node render.cjs            writes renders/*.png
const { chromium } = require('playwright');
const http = require('http'), fs = require('fs'), path = require('path');
const THREE_DIR = '/home/user/fort/mobile/node_modules/three';
const REPORT = JSON.parse(fs.readFileSync(path.join(__dirname, 'report.json'), 'utf8'));
const MARKS = REPORT.marks;
const FONTS = '/home/user/fort/mobile/node_modules/@expo-google-fonts';
const HERE = __dirname, OUT = path.join(HERE, 'renders');
fs.mkdirSync(OUT, { recursive: true });

const PAGE = () => `<!doctype html><html><head><style>
@font-face { font-family: 'Barlow Condensed'; font-weight: 700; src: url('/fonts/barlow-condensed/700Bold/BarlowCondensed_700Bold.ttf'); }
@font-face { font-family: 'Barlow Condensed'; font-weight: 600; src: url('/fonts/barlow-condensed/600SemiBold/BarlowCondensed_600SemiBold.ttf'); }
@font-face { font-family: 'IBM Plex Sans'; font-weight: 500; src: url('/fonts/ibm-plex-sans/500Medium/IBMPlexSans_500Medium.ttf'); }
html, body { margin: 0; background: #1b1e1d; overflow: hidden; }
#stage { position: relative; width: 1600px; height: 1000px; }
canvas { position: absolute; left: 0; top: 0; }
#shade { position: absolute; left: 0; top: 0; width: 1600px; height: 168px; background: linear-gradient(180deg, rgba(28,30,29,0.94) 0%, rgba(28,30,29,0.86) 72%, rgba(28,30,29,0) 100%); }
#title { position: absolute; left: 56px; top: 34px; font: 700 54px 'Barlow Condensed'; color: #E9E7DE; letter-spacing: 1px; }
#sub { position: absolute; left: 56px; top: 98px; font: 500 19px 'IBM Plex Sans'; color: #A9A79D; }
#foot { position: absolute; left: 56px; bottom: 26px; font: 500 15px 'IBM Plex Sans'; color: #8C8B82; }
</style></head><body><div id="stage"><canvas id="gl"></canvas><div id="shade"></div><canvas id="over" width="3200" height="2000" style="width:1600px;height:1000px"></canvas>
<div id="title"></div><div id="sub"></div><div id="foot"></div></div>
<script type="importmap">{ "imports": { "three": "/three/build/three.module.js", "three/addons/": "/three/examples/jsm/" } }</script>
<script type="module">
import * as THREE from 'three';
import { STLLoader } from 'three/addons/loaders/STLLoader.js';

const W = 1600, H = 1000;
const renderer = new THREE.WebGLRenderer({ canvas: document.getElementById('gl'), antialias: true, preserveDrawingBuffer: true });
renderer.setPixelRatio(2); renderer.setSize(W, H);
renderer.shadowMap.enabled = true; renderer.shadowMap.type = THREE.PCFSoftShadowMap;
renderer.outputColorSpace = THREE.SRGBColorSpace; renderer.toneMapping = THREE.ACESFilmicToneMapping; renderer.toneMappingExposure = 1.3;

const scene = new THREE.Scene();
scene.background = new THREE.Color(0x1b1e1d); scene.fog = new THREE.Fog(0x1b1e1d, 1500, 3200);
scene.add(new THREE.HemisphereLight(0xf2f4f6, 0x3a3d3b, 1.9));
const sun = new THREE.DirectionalLight(0xfff3e2, 3.6);
sun.castShadow = true; sun.shadow.mapSize.set(4096, 4096); sun.shadow.bias = -0.0004; sun.shadow.radius = 5;
Object.assign(sun.shadow.camera, { left: -420, right: 420, top: 420, bottom: -420, near: 10, far: 2400 });
scene.add(sun); scene.add(sun.target);
const fill = new THREE.DirectionalLight(0x9fb6c8, 1.1); scene.add(fill);
const floor = new THREE.Mesh(new THREE.PlaneGeometry(6000, 6000), new THREE.MeshStandardMaterial({ color: 0x1b1e1d, roughness: 1 }));
floor.rotation.x = -Math.PI / 2; floor.receiveShadow = true; scene.add(floor);
const camera = new THREE.PerspectiveCamera(28, W / H, 10, 6000);

const COLORS = { receiver: 0x3a4147, furniture: 0x59616a, barrel_shroud: 0x2b3035, trigger: 0xd4a34f, magazine: 0xcfcbbb, muzzle: 0xe8742a, clamp_base: 0x8b949d, clamp_jaw: 0x8b949d, stand_head: 0x26292d, stand_leg_R: 0x26292d, stand_leg_L: 0x26292d, _phone: 0x08090a };
const mat = (c, o = {}) => new THREE.MeshStandardMaterial({ color: c, roughness: 0.62, metalness: 0.02, ...o });
const loader = new STLLoader();
const load = (url) => new Promise((res, rej) => loader.load(url, (g) => { g.computeVertexNormals(); res(g); }, undefined, rej));

const group = new THREE.Group(); scene.add(group);
const meshes = {};
async function add(folder, name, color, opts) {
  const m = new THREE.Mesh(await load('/' + folder + '/' + name + '.stl'), mat(color, opts));
  m.castShadow = true; m.receiveShadow = true; m.name = name; group.add(m); meshes[name] = m; return m;
}
function solid(name, geo, color, at, opts) { const m = new THREE.Mesh(geo, mat(color, opts)); m.position.set(...at); m.castShadow = true; m.name = name; group.add(m); meshes[name] = m; return m; }

// What the player sees on the phone, drawn once and stuck on its screen side.
function screenTexture() {
  const c = document.createElement('canvas'); c.width = 1024; c.height = 486; const g = c.getContext('2d');
  g.fillStyle = '#3b3d3a'; g.fillRect(0, 0, 1024, 486);
  const poly = (pts, f) => { g.fillStyle = f; g.beginPath(); pts.forEach(([x, y], i) => (i ? g.lineTo(x, y) : g.moveTo(x, y))); g.closePath(); g.fill(); };
  poly([[0, 0], [380, 140], [380, 346], [0, 486]], '#4a4c48'); poly([[1024, 0], [644, 140], [644, 346], [1024, 486]], '#4a4c48');
  poly([[0, 486], [380, 346], [644, 346], [1024, 486]], '#262826'); poly([[0, 0], [380, 140], [644, 140], [1024, 0]], '#55574f');
  g.fillStyle = '#33363a'; g.fillRect(380, 140, 264, 206);
  g.fillStyle = '#4c7a3f'; g.fillRect(482, 150, 60, 60); g.fillStyle = '#21a0a5'; g.fillRect(476, 210, 72, 84); g.fillStyle = '#4c7a3f'; g.fillRect(446, 214, 30, 30); g.fillRect(548, 214, 30, 30);
  g.fillStyle = '#4a3aa0'; g.fillRect(482, 294, 28, 84); g.fillRect(514, 294, 28, 84); g.fillStyle = '#101211'; g.fillRect(492, 172, 12, 8); g.fillRect(520, 172, 12, 8);
  g.strokeStyle = '#d4a34f'; g.lineWidth = 6; g.beginPath(); [[512, 196, 512, 222], [512, 264, 512, 290], [464, 243, 490, 243], [534, 243, 560, 243]].forEach(([a, b, c2, d]) => { g.moveTo(a, b); g.lineTo(c2, d); }); g.stroke();
  g.fillStyle = 'rgba(16,18,17,0.88)'; g.fillRect(22, 22, 236, 66); g.fillRect(766, 22, 236, 66); g.fillRect(22, 380, 196, 84);
  g.fillStyle = '#9fb37a'; g.fillRect(36, 66, 208, 10); g.fillStyle = '#e9e7de'; g.font = '700 30px Barlow Condensed'; g.fillText('YOU   100', 36, 54); g.textAlign = 'right'; g.fillText('WAVE 3', 988, 50); g.fillText('7 ZOMBIES', 988, 80); g.textAlign = 'left'; g.font = '700 62px Barlow Condensed'; g.fillText('10', 36, 446);
  const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; return t;
}

const deg = (d) => (d * Math.PI) / 180;
const M = ${JSON.stringify(MARKS)};
window.setUp = async () => {
  for (const n of ['body_A_stock', 'body_A_receiver', 'body_A_handguard', 'body_B_stock', 'body_B_receiver', 'body_B_handguard']) await add('assembly', n, n.endsWith('receiver') ? COLORS.receiver : COLORS.furniture);
  for (const n of ['barrel_shroud', 'muzzle', 'trigger', 'magazine', 'clamp_base', 'clamp_jaw', 'stand_head', 'stand_leg_R', 'stand_leg_L', '_phone']) await add('assembly', n, COLORS[n]);
  meshes._phone.material.roughness = 0.25;
  const scr = new THREE.Mesh(new THREE.PlaneGeometry(152, 70), new THREE.MeshBasicMaterial({ map: screenTexture() }));
  scr.position.set(M.screen[0], M.screen[1], 0); scr.rotation.y = -Math.PI / 2; scr.name = '_screen'; group.add(scr); meshes._screen = scr;
  // The electronics and magnets, as simple blocks, for the inside view.
  solid('_magnet1', new THREE.CylinderGeometry(1.6, 1.6, 2.2, 24), 0xc4574c, [M.magnet1[0], M.magnet1[1], 0]).rotation.z = Math.PI / 2 + deg(M.magnet1_tilt_deg);
  solid('_magnet2', new THREE.CylinderGeometry(1.6, 1.6, 2.2, 24), 0xc4574c, [M.magnet2[0], M.magnet2[1], 0]);
  solid('_sensor1', new THREE.BoxGeometry(1.9, 4.6, 4.6), 0xd4a34f, [M.sensor1[0], M.sensor1[1], 0]);
  solid('_sensor2', new THREE.BoxGeometry(3.6, 1.9, 4.6), 0xd4a34f, [M.sensor2[0], M.sensor2[1], 0]);
  solid('_board', new THREE.BoxGeometry(22.5, 18, 1.6), 0x2f6b45, [M.board[0], M.board[1], -5]);
  solid('_chip', new THREE.BoxGeometry(9, 9, 1.4), 0x1a1c1b, [M.board[0] - 4, M.board[1], -3.6]);
  solid('_usb', new THREE.BoxGeometry(9, 9, 3.4), 0xb9bcc0, [M.usb[0], M.usb[1], -3.4], { metalness: 0.7, roughness: 0.3 });
  { const x0 = M.usb[0] + 4.5, sx = M.cable_slot[0];       // plug, then the cable forward and up through its slot
    solid('_plug', new THREE.BoxGeometry(19, 11, 6.4), 0x16181a, [x0 + 9.5, M.usb[1], -3.4]);
    const y = M.usb[1], top = M.bay[3] - 3, e = x0 + 19, P = (px, py) => new THREE.Vector3(px, py, -1.75);
    const path = new THREE.CatmullRomCurve3([P(e - 1, y), P(e + 5, y), P(e + 13, top - 2), P(M.post[0], top), P(sx - 4, top), P(sx, top + 5), P(sx, M.cable_slot[1] + 8)], false, 'catmullrom', 0.3);
    solid('_cable1', new THREE.TubeGeometry(path, 60, 1.7, 12), 0x16181a, [0, 0, 0]); }
  // The screws that close the body, as they look once they are in: black socket heads, just below the surface.
  { const g = new THREE.Group(); g.name = '_screws';
    const head = new THREE.CylinderGeometry(2.75, 2.75, 3, 24), sock = new THREE.CylinderGeometry(1.45, 1.45, 0.4, 6);
    const hm = mat(0x1b1d20, { metalness: 0.75, roughness: 0.42 }), sm = mat(0x050606, { roughness: 0.9 });
    for (const [x, y, zh] of M.screws) {
      const h = new THREE.Mesh(head, hm); h.rotation.x = Math.PI / 2; h.position.set(x, y, zh + 1.5); h.castShadow = true; g.add(h);
      const k = new THREE.Mesh(sock, sm); k.rotation.x = Math.PI / 2; k.position.set(x, y, zh + 3.02); g.add(k);
    }
    group.add(g); meshes._screws = g; }
  solid('_wire', new THREE.BoxGeometry(M.wire[1] - M.wire[0], 1.6, 1.6), 0xc4574c, [(M.wire[0] + M.wire[1]) / 2, M.wire[2], 0]);
  const spring = new THREE.Mesh(new THREE.CylinderGeometry(2.3, 2.3, 16, 16, 1, true), mat(0xb9bcc0, { metalness: 0.8, roughness: 0.3, side: THREE.DoubleSide }));
  spring.position.set(M.spring[0], M.spring[1], 0); spring.name = '_spring'; group.add(spring); meshes._spring = spring;
  for (const [n, p] of [['_pivot', M.pivot], ['_pin', M.pin]]) { const s = solid(n, new THREE.CylinderGeometry(1.5, 1.5, 30, 16), 0xb9bcc0, [p[0], p[1], 0], { metalness: 0.8, roughness: 0.3 }); s.rotation.x = Math.PI / 2; }
  // The stand's four screws: black button heads, sunk into the legs.
  { const g = new THREE.Group(); g.name = '_stand_screws'; const S = M.stand, th = deg(S.splay);
    const head = new THREE.CylinderGeometry(2.85, 2.85, 1.65, 24), sock = new THREE.CylinderGeometry(1.1, 1.1, 0.3, 6);
    const hm = mat(0x3a3d42, { metalness: 0.8, roughness: 0.35 }), sm = mat(0x050606, { roughness: 0.9 });
    for (const side of [1, -1]) for (const back of [0, S.pin_r]) {
      const a = new THREE.Vector3(0, Math.sin(th), side * Math.cos(th));
      const at = new THREE.Vector3(S.hinge[0] - back, S.hinge[1], side * S.hinge[2]).addScaledVector(a, S.leg_t - 1.0);
      const q = new THREE.Quaternion().setFromUnitVectors(new THREE.Vector3(0, 1, 0), a);
      const h = new THREE.Mesh(head, hm); h.quaternion.copy(q); h.position.copy(at); h.castShadow = true; g.add(h);
      const k = new THREE.Mesh(sock, sm); k.quaternion.copy(q); k.position.copy(at).addScaledVector(a, 0.84); g.add(k);
    }
    group.add(g); meshes._stand_screws = g; }
  group.position.y = 103.5;                      // stand it on the floor by its grip
};

// Pose the stand. fold: degrees from open (0) to folded. slide: how far off the rail, towards the muzzle.
// apart: pull the legs out sideways (for the picture of the parts). ghosts: extra, see-through legs at other angles.
const ghostMeshes = [];
function poseLeg(m, side, fold, slide, apart) {
  const S = M.stand, th = deg(S.splay);
  const a = new THREE.Vector3(0, Math.sin(th), side * Math.cos(th));
  const P = new THREE.Vector3(S.hinge[0], S.hinge[1], side * S.hinge[2]);
  const q = new THREE.Quaternion().setFromAxisAngle(a, -side * deg(fold));
  m.quaternion.copy(q);
  m.position.copy(P).sub(P.clone().applyQuaternion(q)).add(new THREE.Vector3(slide, 0, 0)).addScaledVector(a, apart);
}
window.stand = ({ fold = 0, slide = 0, apart = 0, ghosts = [] }) => {
  const S = M.stand, th = deg(S.splay);
  meshes.stand_head.position.set(slide, 0, 0);
  meshes._stand_screws.position.set(slide, 0, 0);
  meshes._stand_screws.children.forEach((c, i) => { const side = i < 4 ? 1 : -1; c.position.z = c.userData.z0 ?? (c.userData.z0 = c.position.z); c.position.y = c.userData.y0 ?? (c.userData.y0 = c.position.y); c.position.y += Math.sin(th) * apart * 2.2; c.position.z += side * Math.cos(th) * apart * 2.2; });
  poseLeg(meshes.stand_leg_R, 1, fold, slide, apart); poseLeg(meshes.stand_leg_L, -1, fold, slide, apart);
  for (const g of ghostMeshes) group.remove(g);
  ghostMeshes.length = 0;
  ghosts.forEach((f, i) => {
    for (const [name, side] of [['stand_leg_R', 1], ['stand_leg_L', -1]]) {
      const last = i === ghosts.length - 1;
      const g = new THREE.Mesh(meshes[name].geometry, mat(0x26292d, last ? {} : { transparent: true, opacity: 0.32, depthWrite: false }));
      g.castShadow = last; poseLeg(g, side, f, slide, 0); group.add(g); ghostMeshes.push(g);
    }
  });
};

window.show = (names) => { group.visible = true; if (window.plateGroup) window.plateGroup.visible = false; for (const [n, m] of Object.entries(meshes)) m.visible = names === 'all' ? true : names.includes(n); };
window.offsets = (o) => { for (const m of Object.values(meshes)) m.position.z = m.userData.z0 ?? (m.userData.z0 = m.position.z); for (const [n, dz] of Object.entries(o)) if (meshes[n]) meshes[n].position.z = meshes[n].userData.z0 + dz; };
window.view = (pos, look, light, fov) => {
  camera.fov = fov || 28; camera.updateProjectionMatrix();
  camera.position.set(...pos); camera.lookAt(...look); camera.updateMatrixWorld();
  sun.position.set(...light); sun.target.position.set(...look); fill.position.set(-light[0], light[1] * 0.4, -light[2]);
  renderer.render(scene, camera);
};
// Labels: a point on the gun, and where the text sits on the picture.
window.labels = (list) => {
  const c = document.getElementById('over'), g = c.getContext('2d'); g.setTransform(2, 0, 0, 2, 0, 0); g.clearRect(0, 0, W, H);
  for (const { at, text, dx, dy } of list) {
    const v = new THREE.Vector3(at[0], at[1] + (at[3] ?? group.position.y), at[2]).project(camera);
    const px = (v.x * 0.5 + 0.5) * W, py = (-v.y * 0.5 + 0.5) * H;
    const lines = text.split('\\n');
    const right = dx < 0, tx = px + dx, ty = py + dy;
    g.strokeStyle = '#8c8b82'; g.lineWidth = 1.4; g.beginPath(); g.moveTo(px, py); g.lineTo(right ? tx + 8 : tx - 8, ty - 6); g.stroke();
    g.fillStyle = '#e9e7de'; g.beginPath(); g.arc(px, py, 3.4, 0, 7); g.fill();
    g.textAlign = right ? 'right' : 'left';
    g.fillStyle = '#d4a34f'; g.save(); g.font = "600 21px 'Barlow Condensed'"; try { g.letterSpacing = '2px'; } catch (e) {} g.fillText(lines[0].toUpperCase(), tx, ty); g.restore();
    g.font = "500 16.5px 'IBM Plex Sans'"; g.fillStyle = '#e9e7de'; lines.slice(1).forEach((l, i) => g.fillText(l, tx, ty + 23 + i * 21));
  }
};
window.text = (title, sub, foot) => { document.getElementById('title').textContent = title; document.getElementById('sub').textContent = sub; document.getElementById('foot').textContent = foot || ''; };

// The print plate: every part the way it sits on the printer.
window.plate = async (items) => {
  group.visible = false;
  if (window.plateGroup) scene.remove(window.plateGroup);
  const p = new THREE.Group(); scene.add(p);
  for (const { name, x, z, color } of items) {
    const m = new THREE.Mesh(await load('/print/' + name + '.stl'), mat(color));
    m.rotation.x = -Math.PI / 2; m.position.set(x, 0, z); m.castShadow = true; m.receiveShadow = true; p.add(m);
  }
  window.plateGroup = p;
};
window.ready = true;
</script></body></html>`;

const TYPES = { '.js': 'text/javascript', '.stl': 'model/stl', '.ttf': 'font/ttf' };
const server = http.createServer((req, res) => {
  const url = decodeURIComponent(req.url.split('?')[0]);
  if (url === '/') { res.writeHead(200, { 'content-type': 'text/html' }); return res.end(PAGE()); }
  const roots = { '/three/': THREE_DIR, '/fonts/': FONTS, '/assembly/': path.join(HERE, 'assembly'), '/print/': path.join(HERE, 'print') };
  const key = Object.keys(roots).find((k) => url.startsWith(k));
  const file = key ? path.normalize(path.join(roots[key], url.slice(key.length))) : '';
  if (!key || !file.startsWith(roots[key]) || !fs.existsSync(file)) { res.writeHead(404); return res.end(); }
  res.writeHead(200, { 'content-type': TYPES[path.extname(file).toLowerCase()] || 'application/octet-stream' });
  fs.createReadStream(file).pipe(res);
});

server.listen(0, async () => {
  const port = server.address().port;
  const browser = await chromium.launch({ args: ['--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'] });
  const page = await browser.newPage({ viewport: { width: 1600, height: 1000 }, deviceScaleFactor: 1 });
  page.on('pageerror', (e) => console.log('[pageerror]', e.message));
  await page.goto(`http://localhost:${port}/`);
  await page.waitForFunction(() => window.ready);
  await page.evaluate(() => Promise.all(["700 30px 'Barlow Condensed'", "600 21px 'Barlow Condensed'", "500 16px 'IBM Plex Sans'"].map((f) => document.fonts.load(f))));
  await page.evaluate(() => window.setUp());
  await page.evaluate(() => document.fonts.ready);
  const shot = async (name) => { await page.waitForTimeout(150); await page.locator('#stage').screenshot({ path: path.join(OUT, name + '.png') }); console.log('wrote', name); };
  const INSIDE = ['_magnet1', '_magnet2', '_sensor1', '_sensor2', '_board', '_chip', '_usb', '_plug', '_cable1', '_wire', '_spring', '_pivot', '_pin'];
  const BODY = ['body_A_stock', 'body_A_receiver', 'body_A_handguard', 'body_B_stock', 'body_B_receiver', 'body_B_handguard'];
  const CLAMP = ['clamp_base', 'clamp_jaw', '_phone', '_screen'];
  const OUTSIDE = BODY.concat(['barrel_shroud', 'muzzle', 'trigger', 'magazine', '_screws']).concat(CLAMP);
  const only = process.argv[2];
  const NOTE = 'Version 0.6. Not yet printed or tested.';
  const L = MARKS.length, mid = L / 2;

  if (!only || only === 'hero') {
    await page.evaluate(([o, mid, note, L]) => { window.show(o); window.offsets({}); window.labels([]); window.text('FORTIRL BLASTER', 'Rendered from the print files. ' + L + ' mm long, twelve printed parts and a folding stand that slides on. The body steps between 14 and 41 mm wide; the grip is an oval with finger grooves.', note); window.view([mid - 120, 230, 1010], [mid, 90, 0], [mid - 500, 700, 700]); }, [OUTSIDE, mid, NOTE, L]);
    await shot('1-blaster');
  }
  if (!only || only === 'detail') {
    await page.evaluate(([o, note]) => { window.show(o); window.offsets({}); window.labels([]); window.text('UP CLOSE', 'Raised plates and bosses, a sunk port, bevelled steps from one mass to the next. Black screw heads sit just below the surface.', note); window.view([150, 190, 470], [250, 78, 0], [-150, 500, 500]); }, [OUTSIDE, NOTE]);
    await shot('2-up-close');
    await page.evaluate(([o, note]) => { window.show(o.filter((n) => n !== '_phone' && n !== '_screen')); window.offsets({}); window.labels([]); window.text('THE FRONT END', 'A round barrel shroud with ring ridges and vents, and an orange muzzle. Underneath: the rail the stand slides onto, and the clip its legs fold up to.', note); window.view([900, 150, 430], [505, 160, 0], [900, 600, 500]); }, [OUTSIDE, NOTE]);
    await shot('3-front-end');
  }
  if (!only || only === 'player') {
    await page.evaluate(([o, mid, note]) => { window.show(o); window.offsets({}); window.labels([]); window.text('THE PLAYER\'S SIDE', 'The clamp is two jaws: the phone\'s long edges sit between them. The top jaw slides, so it takes any phone from about 58 to 95 mm wide.', note); window.view([-430, 430, 600], [mid - 20, 110, 0], [-300, 900, 700]); }, [OUTSIDE, mid, NOTE]);
    await shot('4-player-side');
  }
  if (!only || only === 'inside') {
    await page.evaluate(([o, i, mid, note, M, clamp]) => {
      window.show(o.filter((n) => !n.startsWith('body_A') && n !== '_screws' && !clamp.includes(n)).concat(i)); window.offsets({});
      window.text('INSIDE', 'One side taken off. Nothing electrical moves: two magnets, two sensors, one board.', note + ' Board, sensors, wire and spring are drawn as simple blocks.');
      window.view([mid, 150, 900], [mid, 78, 0], [mid, 700, 800]);
      window.labels([
        { at: [M.magnet1[0], M.magnet1[1], 4], text: 'Magnet 1\nin the trigger arm', dx: -150, dy: -150 },
        { at: [M.sensor1[0], M.sensor1[1], 2], text: 'Sensor 1\nbehind a 1 mm wall', dx: -40, dy: -200 },
        { at: [M.sensor2[0], M.sensor2[1], 2], text: 'Sensor 2\nabove the magazine', dx: 40, dy: -190 },
        { at: [M.magnet2[0], M.magnet2[1], 4], text: 'Magnet 2\nin the top of the magazine', dx: 150, dy: 250 },
        { at: [M.board[0], M.board[1], -4], text: 'Board\nin the handguard, USB-C to the phone', dx: 112, dy: -150 },
        { at: [M.spring[0], M.spring[1] + 2, 2], text: 'Spring\nfrom a ballpoint pen', dx: -330, dy: -150 },
        { at: [M.trigger_blade[0], M.trigger_blade[1], 4], text: 'Trigger\nturns on one screw', dx: -250, dy: 200 },
        { at: [M.pin[0], M.pin[1], 8], text: 'Stop screw\nmagazine rises 12 mm, cannot fall out', dx: -90, dy: 330 },
        { at: [M.rib[0], M.rib[1], 0], text: 'Barrel shroud\nlocks on a rib when the sides close', dx: 20, dy: 150 },
      ]);
    }, [OUTSIDE, INSIDE, mid, NOTE, MARKS, CLAMP]);
    await shot('5-inside');
  }
  if (!only || only === 'exploded') {
    await page.evaluate(([o, i, mid, note, body]) => {
      window.show(o.concat(i).filter((n) => !['_phone', '_screen'].includes(n)));
      const off = { _screws: 130 }; body.forEach((n) => { off[n] = n.includes('_A_') ? 130 : -130; }); window.offsets(off);
      window.labels([]);
      window.text('HOW IT GOES TOGETHER', 'Two sides, each in three pieces that overlap like bricks. The barrel shroud is trapped between them.', note);
      window.view([-420, 640, 920], [mid, 120, 0], [-200, 900, 600]);
    }, [OUTSIDE, INSIDE, mid, NOTE, BODY]);
    await shot('6-exploded');
  }
  if (!only || only === 'plate') {
    const C = { receiver: 0x3a4147, furniture: 0x59616a, shroud: 0x2b3035, trigger: 0xd4a34f, magazine: 0xcfcbbb, muzzle: 0xe8742a, clamp: 0x8b949d, stand: 0x26292d };
    await page.evaluate(async ([C, note, S]) => {
      const sz = (n) => S[n][0].toFixed(0) + ' x ' + S[n][1].toFixed(0) + ' mm';
      const row1 = [['body_B_receiver', 0, C.receiver, sz('body_B_receiver')], ['body_A_receiver', 226, C.receiver, sz('body_A_receiver')], ['body_A_stock', 416, C.furniture, sz('body_A_stock')], ['body_B_stock', 592, C.furniture, sz('body_B_stock')]];
      const row2 = [['body_A_handguard', 0, C.furniture, sz('body_A_handguard')], ['body_B_handguard', 170, C.furniture, sz('body_B_handguard')], ['magazine', 326, C.magazine, 'stands up'], ['clamp_base', 400, C.clamp, ''],
        ['clamp_jaw', 466, C.clamp, 'on its back'], ['trigger', 570, C.trigger, ''], ['muzzle', 620, C.muzzle, 'print in orange'], ['barrel_shroud', 686, C.shroud, 'stands up, 167 mm'],
        ['stand_head', 742, C.stand, 'on its back'], ['stand_leg_R', 782, C.stand, ''], ['stand_leg_L', 806, C.stand, 'both legs flat']];
      await window.plate(row1.map(([name, x, color]) => ({ name, x, z: 0, color })).concat(row2.map(([name, x, color]) => ({ name, x, z: 190, color }))));
      window.view([390, 1180, 760], [390, 0, -10], [-200, 1100, 400]);
      const lab = [];
      row1.forEach(([name, x, , size], k) => lab.push({ at: [x + 40, 15, -S[name][1] * 0.62, 0], text: name + (size ? '\n' + size : ''), dx: -10 + k * 6, dy: -130 }));
      row2.forEach(([name, x, , size], k) => { if (name !== 'stand_leg_R') lab.push({ at: [x + 14, 15, 150, 0], text: (name === 'stand_leg_L' ? 'stand_leg_L, _R' : name) + (size ? '\n' + size : ''), dx: name === 'stand_head' ? 40 : name === 'stand_leg_L' ? -30 : 6, dy: name === 'stand_head' ? -150 : name === 'stand_leg_L' ? 262 : k % 2 ? 150 : 205 }); });
      window.labels(lab);
      window.text('THE PRINT FILES', 'All fifteen parts, the way they print. Body pieces: inside face down, outside up. Round parts and the magazine stand up. The stand is three small parts: its head on its back, its legs flat. No supports.', note);
    }, [C, NOTE, Object.fromEntries(Object.entries(REPORT.parts).map(([k, v]) => [k, v.on_the_bed_mm]))]);
    await shot('7-print-layout');
  }
  if (!only || only === 'spots') {
    await page.evaluate(([o, i, note, M, clamp]) => {
      window.show(o.filter((n) => !n.startsWith('body_A') && n !== '_screws' && !clamp.includes(n)).concat(i)); window.offsets({});
      window.text('WHERE THE HARDWARE GOES', 'Side B lying open with the parts in place (drawn as simple blocks). Every part has its own pocket, so you build it flat on a table.', 'Version 0.5. Not yet printed.');
      window.view([322, 103.5 + 52, 430], [322, 103.5 + 29, 0], [200, 700, 700]);
      window.labels([
        { at: [M.sensor1[0], M.sensor1[1], 2], text: 'Sensor 1\npocket in front of the trigger, legs up', dx: -70, dy: -372 },
        { at: [M.spring[0], M.spring[1] + 6, 2], text: 'Spring\nstands in a round hole', dx: -40, dy: -300 },
        { at: [290, 36, 2], text: 'Wire channel\nfour thin wires to the board', dx: 20, dy: -292 },
        { at: [M.sensor2[0], M.sensor2[1], 2], text: 'Sensor 2\nlies flat above the magazine', dx: 22, dy: -205 },
        { at: [M.board[0], M.board[1] + 5, -4], text: 'Board bay\n86 x 22 x 14 mm, socket facing forward', dx: 170, dy: -318 },
        { at: [M.cable_slot[0], M.cable_slot[1] + 5, 0], text: 'Cable slot\nout the top, to the phone', dx: 50, dy: -60 },
        { at: [M.magnet1[0], M.magnet1[1], 4], text: 'Magnet 1\nin the trigger arm', dx: 4, dy: 306 },
        { at: [M.pivot[0], M.pivot[1], 8], text: 'Pivot screw\nM3 x 25', dx: -6, dy: 300 },
        { at: [M.magnet2[0], M.magnet2[1], 4], text: 'Magnet 2\nin the top of the magazine', dx: 150, dy: 262 },
        { at: [M.post[0], M.post[1], 6], text: 'Screw post\nkeeps the handguard shut', dx: -24, dy: 420 },
        { at: [M.rib[0], M.rib[1] - 10, 0], text: 'Rib\nlocks the barrel shroud in', dx: -30, dy: 285 },
      ]);
    }, [OUTSIDE, INSIDE, NOTE, MARKS, CLAMP]);
    await shot('8-hardware-spots');
  }
  if (!only || only === 'other') {
    await page.evaluate(([o, mid, note]) => { window.show(o); window.offsets({}); window.labels([]); window.text('THE OTHER SIDE', 'No screws on this side: they go in from the far side and stop inside the plastic. A bolt catch sits where the other side has its port.', note); window.view([mid + 120, 230, -1010], [mid, 90, 0], [mid + 500, 700, -700]); }, [OUTSIDE, mid, NOTE]);
    await shot('9-other-side');
  }
  if (!only || only === 'depth') {
    await page.evaluate(([o, mid, note, W]) => {
      window.show(o.filter((n) => !['clamp_base', 'clamp_jaw', '_phone', '_screen'].includes(n))); window.offsets({});
      window.text('FROM ABOVE', 'It is no longer one flat slab. Each mass has its own width, with a bevelled step where two meet. Phone clamp left off.', note);
      window.view([mid - 110, 820, 310], [mid - 45, 60, 0], [mid - 500, 900, 500]);
      window.labels([
        { at: [90, 50, 15], text: 'Stock\n' + W.stock + ' mm wide', dx: 20, dy: -150 },
        { at: [215, 54, 16], text: 'Receiver\n' + W.receiver_and_handguard + ' mm', dx: -40, dy: -150 },
        { at: [300, 20, 20.5], text: 'Magazine block\n' + W.magazine_block + ' mm', dx: 30, dy: 150 },
        { at: [400, 54, 13], text: 'Handguard\n' + W.receiver_and_handguard + ' mm, bevelled top and bottom', dx: 30, dy: -150 },
        { at: [186, -50, 16], text: 'Grip\n' + W.grip_at_the_palm + ' mm at the palm, oval', dx: -80, dy: 150 },
      ]);
    }, [OUTSIDE, mid, NOTE, REPORT.checks.width_mm]);
    await shot('10-from-above');
  }
  if (!only || only === 'grip') {
    await page.evaluate(([o, note, G]) => {
      window.show(o); window.offsets({}); window.labels([]);
      window.text('THE GRIP', 'Oval in section, ' + G.girth + ' mm round at the palm. Three finger grooves wrap round the front. ' + G.reach + ' mm from the web of the hand to the trigger.', note);
      window.view([372, 78, 300], [204, 84, 0], [600, 500, 500]);
    }, [OUTSIDE, NOTE, { girth: REPORT.checks.grip_girth_at_the_palm_mm, reach: REPORT.checks.grip_back_to_trigger_mm }]);
    await shot('11-grip');
  }
  const ST = MARKS.stand, CK = REPORT.checks;
  const STAND = ['stand_head', 'stand_leg_R', 'stand_leg_L', '_stand_screws'];
  const SWING = ST.up - ST.down;                 // degrees from open to folded
  const noClamp = OUTSIDE.filter((n) => !CLAMP.includes(n));
  if (!only || only === 'stand') {
    // Standing on a table: the foot of the grip and the stand's two feet.
    await page.evaluate(([o, note, ST, C]) => {
      window.show(o); window.offsets({}); window.stand({ fold: 0 });
      window.text('STANDING ON ITS STAND', 'Two thin legs open out under the front of the barrel. Their feet are level with the foot of the grip, so the gun sits flat on a table.', note);
      window.view([960, 150, 760], [395, 78, 0], [900, 800, 600]);
      window.labels([
        { at: [ST.foot_x, ST.foot_y + 2, ST.foot_z - 3], text: 'Two feet\n' + C.stand_feet_apart_mm + ' mm apart, level with the grip', dx: 40, dy: 110 },
        { at: [ST.grip_foot_x, ST.foot_y + 2, 16], text: 'Foot of the grip\nthe other thing it stands on', dx: -220, dy: 120 },
        { at: [ST.hinge[0] - 3, ST.hinge[1], ST.hinge[2] + ST.leg_t], text: 'Stand\nslides on, clicks, pulls off', dx: 120, dy: -170 },
        { at: [C.centre_of_weight_x_mm, 20, 18], text: 'Where the weight is\n' + Math.round(C.share_of_weight_on_the_stand * 100) + '% of it rests on the stand', dx: -60, dy: -235 },
      ]);
    }, [OUTSIDE.concat(STAND), NOTE, ST, CK]);
    await shot('12-stand-down');
    // Side on, low: level, and nothing else touches the table.
    await page.evaluate(([o, note, mid]) => {
      window.show(o); window.offsets({}); window.stand({ fold: 0 }); window.labels([]);
      window.text('LEVEL', 'From the side, legs down. The barrel is parallel to the table; the stock and the magazine hang clear of it. The legs lean a little forward, so the weight of the gun holds them open.', note);
      window.view([mid + 20, 62, 1250], [mid + 20, 62, 0], [mid - 300, 800, 700]);
    }, [OUTSIDE.concat(STAND), NOTE, mid]);
    await shot('13-stand-side');
  }
  if (!only || only === 'fold') {
    // The swing: open, folded, and three steps in between.
    await page.evaluate(([o, note, ST, SWING, C]) => {
      window.show(o); window.offsets({}); window.stand({ fold: 0, ghosts: [SWING * 0.25, SWING * 0.5, SWING * 0.75, SWING] });
      window.text('FOLDING', 'Each leg swings back towards the magazine and up against the barrel. It clicks open, and it clicks shut.', note);
      window.view([548, 72, 640], [548, 72, 0], [300, 800, 700]);
      window.labels([
        { at: [ST.foot_x - 6, ST.foot_y + 34, ST.foot_z - 12], text: 'Down\nclicks open over the last ' + (C.stand_open_click_is_at_deg_from_open * 2).toFixed(0) + ' degrees', dx: 120, dy: 20 },
        { at: [ST.hinge[0] - 96, ST.hinge[1] + 6, 14], text: 'Up\nflat under the barrel,\nclipped at the far end', dx: -210, dy: 130 },
        { at: [ST.hinge[0] - 60, ST.hinge[1] - 78, 34], text: 'Swings ' + SWING.toFixed(0) + ' degrees', dx: -250, dy: 150 },
      ]);
    }, [noClamp.concat(STAND), NOTE, ST, SWING, CK]);
    await shot('14-stand-folding');
    // Folded, the whole gun.
    await page.evaluate(([o, note, mid, SWING]) => {
      window.show(o); window.offsets({}); window.stand({ fold: SWING }); window.labels([]);
      window.text('FOLDED', 'Legs up, ready to carry. They lie along the underside of the barrel and stop just short of the handguard.', note);
      window.view([mid + 20, 62, 1250], [mid + 20, 62, 0], [mid - 300, 800, 700]);
    }, [OUTSIDE.concat(STAND), NOTE, mid, SWING]);
    await shot('15-stand-folded-side');
    await page.evaluate(([o, note, ST, SWING, C]) => {
      window.show(o); window.offsets({}); window.stand({ fold: SWING });
      window.text('FOLDED, UP CLOSE', 'Seen from below and in front. The two legs lie side by side under the barrel, ' + C.stand_folded_legs_gap_to_barrel_mm + ' mm from it, and the whole stand is narrower than the barrel.', note);
      window.view([735, 22, 235], [540, 112, 0], [800, -260, 500]);
      window.labels([
        { at: [ST.keeper_x[0] + 5, ST.hinge[1] + 2, 16], text: 'Clip\nthe end of each leg springs over a\nridge on a fin under the barrel', dx: -190, dy: 190 },
        { at: [ST.hinge[0] - 50, ST.hinge[1] + 6, 15], text: 'Legs\n' + C.stand_folded_width_mm + ' mm across, folded.\nThe barrel is ' + C.barrel_width_mm + '.', dx: 60, dy: 210 },
        { at: [ST.hinge[0], ST.hinge[1], ST.hinge[2] + ST.leg_t], text: 'Screw heads\nsunk flush', dx: 200, dy: 90 },
      ]);
    }, [noClamp.concat(STAND), NOTE, ST, SWING, CK]);
    await shot('16-stand-folded-close');
  }
  if (!only || only === 'front') {
    // Straight from the front, both ways.
    for (const [name, fold, title, sub] of [
      ['17-stand-front-down', 0, 'FROM THE FRONT, DOWN', 'The feet are ' + CK.stand_feet_apart_mm + ' mm apart. With a phone mounted the gun can lean about ' + CK.leans_this_far_sideways_before_falling_deg + ' degrees to either side before it tips.'],
      ['18-stand-front-folded', SWING, 'FROM THE FRONT, FOLDED', 'The folded stand is ' + CK.stand_folded_width_mm + ' mm wide: inside the width of the barrel (' + CK.barrel_width_mm + ' mm) and of the muzzle cap (42 mm). It hangs ' + CK.stand_folded_hangs_below_barrel_mm + ' mm below the barrel.'],
    ]) {
      await page.evaluate(([o, note, fold, title, sub, ST, C]) => {
        window.show(o); window.offsets({}); window.stand({ fold });
        window.text(title, sub, note);
        window.view([2050, 96, 0.01], [560, 96, 0], [1400, 500, 500], 9.6);
        window.labels(fold ? [
          { at: [ST.x[1], ST.hinge[1] + 2, C.stand_folded_width_mm / 2], text: 'Folded stand\n' + C.stand_folded_width_mm + ' mm wide', dx: 130, dy: 60 },
          { at: [620, 31, 21], text: 'Muzzle cap\n42 mm across. The barrel\nbehind it is ' + C.barrel_width_mm, dx: 150, dy: -110 },
        ] : [
          { at: [ST.foot_x, ST.foot_y + 1, ST.foot_z - 3], text: 'Foot', dx: 90, dy: -40 },
          { at: [ST.foot_x, ST.foot_y + 1, -ST.foot_z + 3], text: 'Foot\n' + C.stand_feet_apart_mm + ' mm from the other', dx: -90, dy: -40 },
          { at: [ST.x[1], ST.hinge[1], ST.hinge[2] + ST.leg_t], text: 'Hinge\neach leg leans out ' + ST.splay + ' degrees', dx: 150, dy: -60 },
        ]);
      }, [noClamp.concat(STAND), NOTE, fold, title, sub, ST, CK]);
      await shot(name);
    }
  }
  if (!only || only === 'slide') {
    // Part-way on, seen from in front and a little above, with the phone clamp left off.
    await page.evaluate(([o, note, ST]) => {
      window.show(o); window.offsets({}); window.stand({ fold: 0, slide: 52 });
      window.text('ON AND OFF', 'With the legs down, slide it on from the muzzle end until it stops and clicks. A firm pull forwards brings it off. Folded, it cannot slide off: the muzzle cap is in the way.', note);
      window.view([800, 250, 290], [590, 70, 0], [900, 700, 500]);
      window.labels([
        { at: [ST.x[0] + 52 + 12, ST.top_y - 0.3, 0], text: 'Slot\nthe rail\'s own shape, closed at the front', dx: 190, dy: -150 },
        { at: [ST.x[0] + 52 + 4, ST.rail_y - 0.3, 3.5], text: 'Spring leaf\na strip of the slot\'s floor with a ridge on it:\nit clicks into a groove under the rail', dx: 230, dy: -40 },
        { at: [ST.rail_x[1] - 6, ST.rail_y + 2, 6.8], text: 'Rail\na dovetail under the barrel,\nprinted as part of the shroud', dx: -330, dy: 120 },
      ]);
    }, [noClamp.concat(STAND), NOTE, ST]);
    await shot('19-stand-on-and-off');
    // What stays on the gun: the rail and the clip, from underneath.
    await page.evaluate(([o, note, ST]) => {
      window.show(o); window.offsets({}); window.stand({ fold: 0 });
      window.text('WHAT STAYS ON THE GUN', 'With the stand off: a short rail near the muzzle and two small fins near the handguard, all printed as part of the barrel shroud. Seen from below.', note);
      window.view([650, 14, 215], [528, 114, 0], [800, -260, 500]);
      window.labels([
        { at: [ST.rail_x[0] + 10, ST.rail_y, 6.8], text: 'Rail\nthe stand slides onto it', dx: 130, dy: 150 },
        { at: [ST.catch_x, ST.rail_y, 0], text: 'Groove\nwhere the stand clicks in', dx: 60, dy: 240 },
        { at: [ST.keeper_x[0] + 5, ST.rail_y + 1, 10], text: 'Clip\ntwo fins with a ridge each: a folded\nleg springs over the ridge and stays', dx: -110, dy: 190 },
      ]);
    }, [noClamp, NOTE, ST]);
    await shot('20-stand-rail-and-clip');
  }
  if (!only || only === 'parts') {
    // The stand's three parts, the way they print.
    await page.evaluate(async ([note, P, C]) => {
      const col = 0x26292d, leg = P.stand_leg_R.on_the_bed_mm, head = P.stand_head.on_the_bed_mm;
      await window.plate([{ name: 'stand_head', x: 0, z: -40, color: col }, { name: 'stand_leg_R', x: 52, z: 0, color: col }, { name: 'stand_leg_L', x: 84, z: 0, color: col }]);
      window.text('THE STAND, IN PIECES', 'Three small printed parts, about ' + C.stand_weight_g_roughly + ' g together, and four M3 screws. Print them in black. No supports.', note);
      window.view([150, 150, 105], [50, 6, -58], [-200, 420, 160], 30);
      window.labels([
        { at: [head[0] / 2, head[2], -40 - head[1] / 2, 0], text: 'Head\nstands on its back, ' + head[2].toFixed(0) + ' mm tall.\nSlides onto the rail', dx: -230, dy: -90 },
        { at: [52 + leg[0] / 2, leg[2], -40, 0], text: 'Two legs\nflat, ' + leg[1].toFixed(0) + ' mm long, ' + leg[2].toFixed(0) + ' mm thick.\nMirror images of each other', dx: 190, dy: 150 },
        { at: [84 + 9.8, leg[2], -117.5, 0], text: 'Top end\nthe hinge: next picture', dx: -40, dy: -130 },
      ]);
    }, [NOTE, REPORT.parts, CK]);
    await shot('21-stand-parts');
    // The top of a leg from straight above: the slot, the tooth and the spring finger.
    await page.evaluate(async ([note, C]) => {
      await window.plate([{ name: 'stand_leg_R', x: 0, z: 0, color: 0x30343a }]);
      window.text('THE HINGE END OF A LEG', 'From above, as it prints. Two screws hold it to the head: it turns on one, and the other rides in the curved slot. The ends of the slot are as far as the leg can swing.', note);
      window.view([7, 120, -108.3], [7, 0, -108.8], [-160, 300, 80], 22);
      window.labels([
        { at: [9.8, 4.4, -117.5, 0], text: 'Pivot\nthe screw the leg turns on', dx: 250, dy: -40 },
        { at: [5.6, 4.4, -112.4, 0], text: 'Curved slot\nthe second screw rides in it', dx: 290, dy: 60 },
        { at: [2.5, 6, -117.1, 0], text: 'Tooth\nthe screw pushes past it as the leg\ncomes down: that is the click', dx: -250, dy: -70 },
        { at: [0.8, 6, -110.5, 0], text: 'Spring finger\ncarries the tooth and bends to let\nthe screw by. It bends ' + C.stand_open_click_reach_mm + ' mm', dx: -260, dy: 60 },
        { at: [3.9, 6, -100, 0], text: 'Leg\n8 mm wide from here down', dx: 260, dy: 90 },
      ]);
    }, [NOTE, CK]);
    await shot('22-stand-hinge-end');
  }
  await page.evaluate(() => window.stand({ fold: 0 }));
  await browser.close(); server.close();
});
