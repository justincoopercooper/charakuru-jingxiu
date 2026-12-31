/**
 * Universal Neck X-Ray, Extreme-Angle Motion & Wrist/Cuff Close-Up QA (Character-Agnostic).
 *
 * Outputs up to 3 visual diagnostic boards inside <out_dir>:
 *   1. xray_neck.png      — 4-panel Look Up 22° layer isolation (ALL / Body / HeadHair+Face / Face)
 *   2. neck_motion_qa.png — 8-panel extreme-angle neck/jaw/chin close-up
 *   3. hands_cuff_qa.png  — 3-panel wrist/sleeve close-up (Rest / Walk / VRMA_03 Peace)
 *      qa_motion_samples.json records the sampled clip frames and times.
 *
 * Usage:
 *   node scripts/qa_neck_xray.mjs <model.vrm> <out_dir> [--cuff-only]
 */
import { createReadStream } from 'node:fs';
import fs from 'node:fs/promises';
import http from 'node:http';
import { createRequire } from 'node:module';
import path from 'node:path';
import { pipeline } from 'node:stream/promises';

const [vrmPath, outDir, ...options] = process.argv.slice(2);
const cuffOnly = options.includes('--cuff-only');
if (!vrmPath || !outDir || options.some(option => option !== '--cuff-only')) {
  console.error('Usage: node scripts/qa_neck_xray.mjs <model.vrm> <out_dir> [--cuff-only]');
  process.exit(1);
}
await fs.mkdir(outDir, { recursive: true });

const publicDir = path.resolve(process.env.CHARAKURU_PUBLIC || 'D:/charakuru/public');
const require = createRequire(import.meta.url);
const { chromium } = require(require.resolve('playwright', { paths: ['D:/yuri', 'D:/charakuru', process.cwd()] }));

const html = `<!doctype html><html><meta charset="utf-8">
<style>html,body{margin:0;width:100%;height:100%;overflow:hidden;background:#edf0f4}#stage{display:block;width:100%;height:100%}body>:not(#stage){visibility:hidden!important}</style>
<script type="importmap">{"imports":{"three":"/vendor/three.module.js"}}</script>
<canvas id="stage"></canvas></html>`;

const permitted = /^(?:\/(?:vendor|app|motions)\/[\w./-]+|\/(?:elyth_base_walk_v1\.vrma|face-cards\.mjs|vrm-expression-map\.mjs|spring-strength\.mjs))$/;
const mime = { '.js': 'text/javascript', '.mjs': 'text/javascript', '.vrm': 'model/gltf-binary', '.vrma': 'model/gltf-binary' };

const server = http.createServer(async (req, res) => {
  try {
    const { pathname } = new URL(req.url, 'http://localhost');
    if (pathname === '/__qa/') { res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8' }).end(html); return; }
    let file = null;
    if (pathname === '/__qa/model.vrm') file = path.resolve(vrmPath);
    else if (permitted.test(pathname)) file = path.resolve(publicDir, '.' + pathname);
    if (!file) { res.writeHead(404).end(); return; }
    const info = await fs.stat(file);
    res.writeHead(200, { 'Content-Type': mime[path.extname(file)] || 'application/octet-stream', 'Content-Length': info.size });
    await pipeline(createReadStream(file), res);
  } catch { if (!res.headersSent) res.writeHead(500).end(); }
});
await new Promise((r) => server.listen(0, '127.0.0.1', r));
const port = server.address().port;

const browser = await chromium.launch({ channel: 'msedge' });
const page = await browser.newPage({ viewport: { width: 512, height: 512 }, deviceScaleFactor: 1 });
await page.goto(`http://127.0.0.1:${port}/__qa/`, { waitUntil: 'domcontentloaded' });

async function saveBoard(items, cols, rows, outPath) {
  const b64 = await page.evaluate(async ({ list, cols, rows }) => {
    const W = 512, H = 512;
    const c = document.createElement('canvas');
    c.width = W * cols; c.height = H * rows;
    const ctx = c.getContext('2d');
    ctx.fillStyle = '#fff'; ctx.fillRect(0, 0, c.width, c.height);
    for (let i = 0; i < list.length; i++) {
      const im = new Image(); im.src = list[i].data; await im.decode();
      const x = (i % cols) * W, y = Math.floor(i / cols) * H;
      ctx.drawImage(im, x, y, W, H);
      ctx.fillStyle = 'rgba(0,0,0,0.72)'; ctx.fillRect(x, y, 330, 34);
      ctx.fillStyle = '#fff'; ctx.font = 'bold 20px sans-serif';
      ctx.fillText(list[i].label, x + 10, y + 24);
    }
    return c.toDataURL('image/png');
  }, { list: items, cols, rows });
  await fs.writeFile(outPath, Buffer.from(b64.split(',')[1], 'base64'));
}

const data = await page.evaluate(async cuffOnly => {
  const THREE = await import('three');
  const { Stage } = await import('/app/three/stage.mjs');
  const { motionClip } = await import('/app/three/late-stage.mjs');
  const { PACK_MOTIONS } = await import('/app/steps/late-data.mjs');

  const stage = new Stage(document.querySelector('#stage'), null);
  stage.renderer.setAnimationLoop(null);
  stage.setRect({ x: 0, y: 0, w: innerWidth, h: innerHeight });
  const rig = await stage.loadRig({ vrm: '/__qa/model.vrm' });
  if (!rig.vrm || !rig.action) throw new Error('Stage could not load the VRM humanoid and stock walk');
  stage.useRig(rig);
  stage.ground.visible = false;
  stage.setOff(true);
  const V = (x = 0, y = 0, z = 0) => new THREE.Vector3(x, y, z);
  const point = key => rig.vrm.humanoid.getRawBoneNode(key).getWorldPosition(V());
  const dt = 1 / 60;
  function step(n = 1) {
    for (let i = 0; i < n; i++) {
      stage.clock.getDelta = () => dt;
      stage.frame();
    }
  }
  function snap(target, camOff) {
    stage.flyTo(target, target.clone().add(V(...camOff)), 0);
    stage.clock.getDelta = () => 0;
    stage.setOff(false);
    stage.frame();
    stage.setOff(true);
    return stage.renderer.domElement.toDataURL('image/png');
  }

  const meshes = [];
  rig.vrm.scene.traverse(o => {
    if (o.isMesh) {
      const mats = (Array.isArray(o.material) ? o.material : [o.material]).map(m => (m?.name || '').toLowerCase());
      meshes.push({ obj: o, mats });
    }
  });
  const setVis = fn => { for (const m of meshes) m.obj.visible = fn(m.mats, (m.obj.name || '').toLowerCase()); };
  const isBody = ms => ms.some(n => n.includes('body'));
  const isHH = ms => ms.some(n => n.includes('hair'));
  const isFace = ms => ms.some(n => n.includes('face') && !n.includes('ea_card'));

  const neckBone = rig.vrm.humanoid.getNormalizedBoneNode('neck');
  const headBone = rig.vrm.humanoid.getNormalizedBoneNode('head');

  function poseHead(pitchDeg, yawDeg) {
    stage.onFrame = null;
    rig.mixer.stopAllAction();
    stage.restPose();
    if (neckBone) neckBone.rotation.set(pitchDeg * 0.55 * Math.PI / 180, yawDeg * 0.55 * Math.PI / 180, 0);
    if (headBone) headBone.rotation.set(pitchDeg * 0.45 * Math.PI / 180, yawDeg * 0.45 * Math.PI / 180, 0);
    rig.vrm.update(dt);
    rig.vrm.springBoneManager?.reset();
  }

  function sampleMotion(motion, action, frame) {
    poseHead(0, 0);
    action.setLoop(THREE.LoopOnce, 1);
    action.clampWhenFinished = true;
    if (motion === 'walk') stage.setMotion('walk');
    else {
      action.reset().play();
      stage.onFrame = delta => rig.mixer.update(delta);
    }
    step(frame);
    const seconds = action.time;
    const duration = action.getClip().duration;
    if (!Number.isFinite(seconds) || Math.abs(seconds - frame * dt) > 1e-6) {
      throw new Error(`${motion} did not reach frame ${frame}: ${seconds}s (clip ${duration}s)`);
    }
    return { motion, frame, seconds, duration };
  }
  const stamp = ({ frame, seconds }) => `f${frame} (${seconds.toFixed(3)}s)`;

  const xray = [];
  const neckQa = [];
  if (!cuffOnly) {
    // 1. 4-panel X-ray Look Up 22°
    for (const [label, fn] of [
      ['1. ALL (Look Up 22°)', () => true],
      ['2. Body ONLY', isBody],
      ['3. HeadHair + Face ONLY', ms => isHH(ms) || isFace(ms)],
      ['4. Face ONLY (no HH)', isFace],
    ]) {
      setVis(fn);
      poseHead(-22, 0);
      xray.push({ label, data: snap(point('neck').add(V(0, 0.04, 0)), [0.22, -0.06, 0.40]) });
    }
    setVis(() => true);

    // 2. 8-panel Neck/Chin/Face Motion Close-Up
    poseHead(0, 0);
    step(4);
    const np = point('neck').add(V(0, 0.04, 0));
    neckQa.push({ label: '1. Rest 3/4 (Face+Neck)', data: snap(np, [0.22, 0.00, 0.40]) });
    neckQa.push({ label: '2. Rest Side (Jaw+Neck)', data: snap(np, [0.40, 0.00, 0.06]) });
    neckQa.push({ label: '3. Rest Low-Up (Chin)', data: snap(np, [0.20, -0.14, 0.36]) });

    const sample = sampleMotion('walk', rig.action, 32);
    neckQa.push({ label: `4. Walk ${stamp(sample)} 3/4`, sample,
      data: snap(point('neck').add(V(0, 0.04, 0)), [0.22, 0.00, 0.40]) });

    for (const [label, pitch, yaw, off] of [
      ['5. Look Down 28° (Side)', 28, 0, [0.36, 0.00, 0.16]],
      ['6. Look Down 28° (3/4)', 28, 0, [0.22, 0.00, 0.40]],
      ['7. Turn Left 35° (3/4)', 0, 35, [0.24, 0.00, 0.40]],
      ['8. Look Up 22° (3/4)', -22, 0, [0.22, -0.06, 0.40]],
    ]) {
      poseHead(pitch, yaw);
      neckQa.push({ label, data: snap(point('neck').add(V(0, 0.04, 0)), off) });
    }
  }

  // 3. 3-panel Wrist / Sleeve Cuff Close-Up
  const handsQa = [];
  poseHead(0, 0);
  step(4);
  handsQa.push({ label: '1. Rest R-Wrist/Cuff', sample: { motion: 'rest', frame: null, seconds: null },
    data: snap(point('rightHand'), [-0.04, 0.12, 0.28]) });

  const walk = sampleMotion('walk', rig.action, 28);
  handsQa.push({ label: `2. Walk ${stamp(walk)} R-Wrist`, sample: walk,
    data: snap(point('rightHand'), [-0.14, 0.04, 0.38]) });

  const peaceUrl = PACK_MOTIONS.find(item => item.id === 'vrma-pack-03')?.url;
  if (!peaceUrl) throw new Error('VRMA_03 is not registered in the Stage motion pack');
  const peace = sampleMotion('VRMA_03', await motionClip(rig, peaceUrl), 110);
  handsQa.push({ label: `3. VRMA_03 ${stamp(peace)}`, sample: peace,
    data: snap(point('rightHand'), [0.02, 0.03, 0.36]) });

  return { xray, neckQa, handsQa };
}, cuffOnly).catch(async error => {
  await browser.close();
  server.close();
  throw error;
});

const outXray = path.join(outDir, 'xray_neck.png');
const outNeck = path.join(outDir, 'neck_motion_qa.png');
const outHands = path.join(outDir, 'hands_cuff_qa.png');
const paths = [];
if (!cuffOnly) {
  await saveBoard(data.xray, 4, 1, outXray);
  await saveBoard(data.neckQa, 4, 2, outNeck);
  paths.push(outXray, outNeck);
}
await saveBoard(data.handsQa, 3, 1, outHands);
const outSamples = path.join(outDir, 'qa_motion_samples.json');
const samples = items => items.filter(item => item.sample).map(({ label, sample }) => ({ label, ...sample }));
await fs.writeFile(outSamples, JSON.stringify({ input: path.resolve(vrmPath), fps: 60,
  neck: samples(data.neckQa), cuffs: samples(data.handsQa) }, null, 2) + '\n');
paths.push(outHands, outSamples);

await browser.close();
server.close();
console.log(`Saved QA outputs:\n  ${paths.join('\n  ')}`);
