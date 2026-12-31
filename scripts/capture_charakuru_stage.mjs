#!/usr/bin/env node
// Capture the unchanged Charakuru Stage, without loading its workbench or saving a character.
import { createReadStream } from 'node:fs';
import fs from 'node:fs/promises';
import http from 'node:http';
import { createRequire } from 'node:module';
import path from 'node:path';
import { pipeline } from 'node:stream/promises';

const FPS = 60;
const [input, output, ...args] = process.argv.slice(2);
const focus = args.length === 1 && /^--focus=(walk|0[1-7]):(\d+(?:,\d+)*)$/.exec(args[0]);
const captureModes = ['--diagnose-rest', '--verify-expressions', '--expressions-only'];
if (!input || !output || (!focus && args.some(arg => !['--board-only', '--motion-board', ...captureModes].includes(arg)))
  || args.filter(arg => captureModes.includes(arg)).length > 1) {
  console.error('Usage: node capture_charakuru_stage.mjs <avatar.vrm> <output-dir> [--focus=02:106,142 | --diagnose-rest | --verify-expressions | --expressions-only]');
  process.exit(1);
}
const diagnoseRest = args.includes('--diagnose-rest');
const verifyExpressions = args.includes('--verify-expressions');
const expressionsOnly = args.includes('--expressions-only');

const avatar = await fs.realpath(input);
const out = path.resolve(output);
const publicDir = path.resolve(process.env.CHARAKURU_PUBLIC || 'D:/charakuru/public');
const require = createRequire(import.meta.url);
const { chromium } = require(require.resolve('playwright', {
  paths: [process.env.PLAYWRIGHT_PROJECT || process.cwd(), path.dirname(avatar), 'D:/yuri'],
}));
const fileStats = await fs.stat(avatar);
if (!fileStats.isFile()) throw new Error('The avatar path must be a file');

const document = `<!doctype html><html lang="en"><meta charset="utf-8">
<title>Charakuru Stage QA</title><link rel="icon" href="data:,">
<style>html,body{margin:0;width:100%;height:100%;overflow:hidden;background:#edf0f4}
#stage{display:block;width:100%;height:100%}body>:not(#stage){visibility:hidden!important}</style>
<script type="importmap">{"imports":{"three":"/vendor/three.module.js"}}</script>
<canvas id="stage"></canvas></html>`;

// The isolated server only exposes the Stage modules, stock motions and the named VRM.
const permitted = /^(?:\/(?:vendor|app|motions)\/[\w./-]+|\/(?:elyth_base_walk_v1\.vrma|face-cards\.mjs|vrm-expression-map\.mjs|spring-strength\.mjs))$/;
const mime = { '.js': 'text/javascript', '.mjs': 'text/javascript', '.vrm': 'model/gltf-binary', '.vrma': 'model/gltf-binary' };
const server = http.createServer(async (req, res) => {
  try {
    const { pathname } = new URL(req.url, 'http://localhost');
    if (pathname === '/__qa/') {
      res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8' }).end(document);
      return;
    }
    const isAvatar = pathname === '/__qa/avatar.vrm';
    if (!isAvatar && !permitted.test(pathname)) {
      res.writeHead(404).end();
      return;
    }
    const file = isAvatar ? avatar : path.resolve(publicDir, '.' + pathname);
    const relative = path.relative(publicDir, file);
    if (!isAvatar && (relative.startsWith('..') || path.isAbsolute(relative))) {
      res.writeHead(404).end();
      return;
    }
    const info = await fs.stat(file);
    if (!info.isFile()) {
      res.writeHead(404).end();
      return;
    }
    res.writeHead(200, { 'Content-Type': mime[path.extname(file)] || 'application/octet-stream', 'Content-Length': info.size });
    await pipeline(createReadStream(file), res);
  } catch (error) {
    if (!res.headersSent) res.writeHead(error.code === 'ENOENT' ? 404 : 500).end();
    else res.destroy(error);
  }
});
await new Promise((resolve, reject) => server.once('error', reject).listen(0, '127.0.0.1', resolve));

const warnings = [];
const errors = [];
const report = {
  input: { path: avatar, bytes: fileStats.size, modifiedAt: fileStats.mtime.toISOString() },
  charakuruPublic: publicDir,
  fps: FPS,
  mode: focus ? 'motion-preview-only' : expressionsOnly ? 'expression-regression-only' : diagnoseRest ? 'isolated-rest-diagnostics' : 'standard-stage-smoke',
  runtime: null,
  browserWarnings: warnings,
  browserErrors: errors,
  runtimeSmokePassed: false,
  visualGate: 'Requires human inspection of the rendered frames.',
  captures: [],
  motions: [],
};

let browser;
try {
  browser = await chromium.launch({ channel: process.env.CHARAKURU_CHROMIUM || 'msedge' });
  const page = await browser.newPage({ viewport: { width: 820, height: 940 }, deviceScaleFactor: 1 });
  page.on('pageerror', error => errors.push(error.stack || error.message));
  page.on('console', msg => {
    if (msg.type() === 'error') errors.push(msg.text());
    else if (msg.type() === 'warning') warnings.push(msg.text());
  });
  page.on('response', response => {
    if (response.status() >= 400) errors.push(`${response.status()} ${response.url()}`);
  });
  page.on('requestfailed', req => errors.push(`${req.failure()?.errorText} ${req.url()}`));
  await page.goto(`http://127.0.0.1:${server.address().port}/__qa/`);
  report.runtime = { browser: browser.version(), ...await page.evaluate(async fps => {
    const THREE = await import('three');
    const { Stage } = await import('/app/three/stage.mjs');
    const { applyFace, motionClip } = await import('/app/three/late-stage.mjs');
    const { faceCards } = await import('/face-cards.mjs');
    const { PACK_MOTIONS } = await import('/app/steps/late-data.mjs');
    const stage = new Stage(document.querySelector('#stage'), null);
    stage.renderer.setAnimationLoop(null);
    stage.setRect({ x: 0, y: 0, w: innerWidth, h: innerHeight });
    const rig = await stage.loadRig({ vrm: '/__qa/avatar.vrm' });
    if (!rig.vrm) throw new Error('The Stage did not load a VRM humanoid');
    if (!rig.action) throw new Error('The stock Stage walk motion did not load');
    stage.useRig(rig);
    stage.ground.visible = false;
    const savedNpr = () => ({ enabled: rig.animeNPR?.enabled ?? false, bloom: rig.animeNPR?.bloom ?? false,
      autoFast: rig.animeNPR?.autoFast ?? false, lightYaw: rig.animeNPR?.lightYaw ?? null,
      hasEmbeddedSdf: rig.animeNPR?.hasEmbeddedSdf ?? false });
    const V = (x = 0, y = 0, z = 0) => new THREE.Vector3(x, y, z);
    const getBone = key => rig.vrm.humanoid.getRawBoneNode(key);
    const point = key => getBone(key).getWorldPosition(V());
    const springs = Array.from(rig.vrm.springBoneManager?.joints ?? [], joint => joint.bone);
    const hair = springs.filter(bone => /hair|lock/i.test(bone.name));
    const box = new THREE.Box3().setFromObject(rig.model, true);
    const center = box.getCenter(V());
    const height = box.getSize(V()).y;
    const hip0 = point('hips');
    const leftX = Math.sign(point('leftUpperArm').x - point('rightUpperArm').x) || 1;
    const toDeg = THREE.MathUtils.radToDeg;
    const dt = 1 / fps;
    const target = document.createElement('canvas');
    target.width = innerWidth;
    target.height = innerHeight;
    const ctx = target.getContext('2d', { willReadFrequently: true });

    function step(delta = dt) {
      stage.clock.getDelta = () => delta;
      stage.frame();
    }

    function reset(settle = 30) {
      stage.setOff(true);
      stage.onFrame = null;
      rig.mixer.stopAllAction();
      stage.restPose();
      stage.applyExpression('');
      if (rig.vrm.lookAt) {
        rig.vrm.lookAt.autoUpdate = false;
        rig.vrm.lookAt.yaw = 0;
        rig.vrm.lookAt.pitch = 0;
      }
      step(0);
      rig.vrm.springBoneManager?.reset();
      for (let i = 0; i < settle; i++) step();
    }

    function frameCamera([x, y, z], region) {
      const direction = V(x, y, z).normalize();
      const focus = center.clone();
      let span = height * 1.12;
      if (region === 'head') {
        focus.copy(stage.faceCenter()).add(V(0, -0.045 * height, 0));
        span = height * 0.47;
      } else if (region === 'crown') {
        focus.copy(stage.faceCenter()).add(V(0, 0.025 * height, -0.035 * height));
        span = height * 0.37;
      } else if (region === 'shoulder') {
        focus.copy(point('neck'));
        span = height * 0.46;
      } else if (region === 'skirt') {
        focus.copy(point('leftLowerLeg')).add(point('rightLowerLeg')).multiplyScalar(0.5);
        focus.lerp(point('hips'), 0.57);
        span = height * 0.59;
      } else if (region === 'moving') {
        const hips = point('hips');
        focus.add(V(hips.x - hip0.x, Math.min(0, hips.y - hip0.y) * 0.3, hips.z - hip0.z));
        span = height * 1.2;
      }
      const distance = (span * 0.5) / Math.tan(THREE.MathUtils.degToRad(stage.camera.fov / 2));
      stage.flyTo(focus, focus.clone().addScaledVector(direction, distance), 0);
    }

    function capture(name, direction, region, at = null) {
      frameCamera(direction, region);
      stage.setOff(false);
      step(0);
      stage.setOff(true);
      ctx.clearRect(0, 0, target.width, target.height);
      ctx.drawImage(stage.renderer.domElement, 0, 0, target.width, target.height);
      const { data } = ctx.getImageData(0, 0, target.width, target.height);
      const bounds = [target.width, target.height, -1, -1];
      let covered = 0;
      for (let i = 3; i < data.length; i += 4) if (data[i] > 32) {
        const px = (i - 3) / 4, x = px % target.width, y = Math.floor(px / target.width);
        bounds[0] = Math.min(bounds[0], x);
        bounds[1] = Math.min(bounds[1], y);
        bounds[2] = Math.max(bounds[2], x);
        bounds[3] = Math.max(bounds[3], y);
        covered++;
      }
      ctx.globalCompositeOperation = 'destination-over';
      ctx.fillStyle = '#edf0f4';
      ctx.fillRect(0, 0, target.width, target.height);
      ctx.globalCompositeOperation = 'source-over';
      return { name, direction, region, ...at, covered, bounds, png: target.toDataURL('image/png').split(',')[1] };
    }

    function angles(side) {
      const knee = point(side + 'LowerLeg');
      return 180 - toDeg(point(side + 'UpperLeg').sub(knee).angleTo(point(side + 'Foot').sub(knee)));
    }

    const front = [0, 0, 1], back = [0, 0, -1], frontThreeQuarter = [0.62, 0.07, 0.79];
    window.qa = {
      diagnoseRest() {
        reset();
        const shots = [capture('default-rest', front, 'full')];
        const npr = rig.animeNPR;
        const enabled = npr?.enabled;
        npr?.setEnabled(false);
        shots.push(capture('npr-off', front, 'full'));

        const masks = new Map();
        rig.model.traverse(o => {
          for (const name of ['aSkirtYield', 'aSkirtCloth']) {
            const attr = o.geometry?.getAttribute(name);
            if (attr && !masks.has(attr)) {
              masks.set(attr, attr.array.slice());
              attr.array.fill(0);
              attr.needsUpdate = true;
            }
          }
        });
        shots.push(capture('npr-and-gpu-skirt-off', front, 'full'));
        npr?.setEnabled(enabled);
        shots.push(capture('gpu-skirt-off', front, 'full'));
        for (const [attr, values] of masks) {
          attr.array.set(values);
          attr.needsUpdate = true;
        }

        const skinned = [];
        rig.model.updateMatrixWorld(true);
        rig.model.traverse(o => {
          if (!o.isSkinnedMesh || !o.visible || o.userData.isNprOverlay) return;
          const g = o.geometry, p = g.getAttribute('position'), idx = g.index;
          const raw = [], skin = [], v = V();
          for (let i = 0; i < p.count; i++) {
            raw.push(v.fromBufferAttribute(p, i).applyMatrix4(o.matrixWorld).clone());
            skin.push(o.getVertexPosition(i, v).applyMatrix4(o.matrixWorld).clone());
          }
          let stretched = 0;
          let longest = { length: 0 };
          for (let i = 0; i < (idx?.count ?? p.count); i += 3) {
            const triangle = [i, i + 1, i + 2].map(k => idx ? idx.getX(k) : k);
            for (let j = 0; j < 3; j++) {
              const a = triangle[j], b = triangle[(j + 1) % 3];
              const length = skin[a].distanceTo(skin[b]), restLength = raw[a].distanceTo(raw[b]);
              if (length < 0.15 || length - restLength < 0.10 || length < restLength * 3) continue;
              stretched++;
              if (length > longest.length) longest = { length, restLength, edge: [a, b] };
            }
          }
          const material = [o.material].flat().map(mat => mat.name);
          if (longest.edge) longest.skin = longest.edge.map(i => [0, 1, 2, 3].flatMap(k => {
            const weight = g.attributes.skinWeight.getComponent(i, k);
            if (!weight) return [];
            const bone = o.skeleton.bones[g.attributes.skinIndex.getComponent(i, k)];
            return [{ joint: bone.name, weight }];
          }));
          skinned.push({ mesh: o.name, material, vertices: p.count, stretchedEdges: stretched, longest });
        });
        reset(0);
        shots.push(capture('zero-settle-rest', front, 'full'));
        return { shots, diagnostic: { maskedAttributeCount: masks.size, skinned } };
      },
      rest() {
        reset();
        return [
          capture('rest-front', front, 'full'), capture('rest-back', back, 'full'),
          capture('rest-left', [leftX, 0, 0], 'full'), capture('rest-right', [-leftX, 0, 0], 'full'),
          capture('rest-crown', [0.08, 1, 0.13], 'crown'), capture('rest-face-collar', frontThreeQuarter, 'head'),
          capture('rest-back-ornaments', [0.60, 0.12, -0.80], 'head'),
        ];
      },
      expressions(captureExamples = true) {
        reset();
        const manager = rig.vrm.expressionManager;
        if (!manager) throw new Error('Missing VRM expression manager');
        // NPR render clones mirror the bound meshes only during rendering.
        const meshes = new Set(rig.bodyFace ?? []);
        for (const expression of manager.expressions) {
          for (const bind of expression.binds ?? expression._binds ?? []) {
            for (const primitive of bind.primitives ?? []) meshes.add(primitive);
          }
        }
        const morphs = [...meshes].map(mesh => mesh.morphTargetInfluences).filter(values => values?.length);
        const snapshot = () => morphs.flatMap(values => [...values]);
        const changed = (a, b) => a.some((value, i) => Math.abs(value - b[i]) > 1e-6);
        const baseline = snapshot();
        const report = [], shots = [], groups = new Set();
        const native = ['happy', 'angry', 'sad', 'relaxed', 'surprised', 'aa', 'ih', 'ou', 'ee', 'oh', 'blink', 'blinkLeft', 'blinkRight'];
        const examples = new Set(['happy', 'blink', 'aa']);
        for (const { name, group } of [...native.map(name => ({ name })), ...faceCards]) {
          const expression = manager.getExpression(name);
          if (!expression || !(expression.binds ?? expression._binds)?.length) {
            report.push({ name, bound: false, active: false, reset: false });
            continue;
          }
          if (group) applyFace(stage, '', 1, 0, [name]);
          else applyFace(stage, name);
          manager.update();
          const active = changed(snapshot(), baseline);
          if (captureExamples && active && (examples.has(name) || (group && !groups.has(group)))) {
            if (group) groups.add(group);
            shots.push(capture(name, frontThreeQuarter, 'head'));
          }
          applyFace(stage, '');
          manager.update();
          report.push({ name, bound: true, active, reset: !changed(snapshot(), baseline) });
        }
        return { shots, report };
      },
      async motion(id, selected = null) {
        const url = id === 'walk' ? '/elyth_base_walk_v1.vrma' : PACK_MOTIONS.find(item => item.id.endsWith(id))?.url;
        if (!url) throw new Error(`Unknown motion ${id}`);
        const action = id === 'walk' ? rig.action : await motionClip(rig, url);
        const duration = action.getClip().duration;
        if (!Number.isFinite(duration) || duration <= 0) throw new Error(`Invalid motion duration: ${url}`);
        const frames = Math.ceil(duration * fps);
        const prefix = id === 'walk' ? id : `vrma${id}`;
        const begin = () => {
          reset();
          frameCamera(front, 'moving');
          if (rig.vrm.lookAt) rig.vrm.lookAt.autoUpdate = true;
          action.setLoop(THREE.LoopOnce, 1);
          action.clampWhenFinished = true;
          if (id === 'walk') stage.setMotion('walk');
          else {
            action.reset().play();
            stage.onFrame = delta => rig.mixer.update(delta);
          }
          step(0);
        };
        begin();
        if (selected) {
          if (selected.some(i => i > frames)) throw new Error(`Requested frame outside 0..${frames}`);
          const shots = [];
          // Keep spring history and gaze identical to regular playback; only draw requested frames.
          for (let i = 0; i <= Math.max(...selected); i++) {
            if (i) step();
            if (!selected.includes(i)) continue;
            const at = { frame: i, seconds: action.time };
            shots.push(capture(`${prefix}-${i}-back`, [0.62, 0.07, -0.79], 'shoulder', at));
            shots.push(capture(`${prefix}-${i}-skirt`, frontThreeQuarter, 'skirt', at));
            frameCamera(front, 'moving');
          }
          return { shots, duration, frames };
        }
        const rows = [];
        const hips = getBone('hips');
        const hipQ0 = hips.getWorldQuaternion(new THREE.Quaternion());
        const hairQ0 = hair.map(bone => bone.quaternion.clone());
        const hipQ = new THREE.Quaternion();
        for (let i = 0; i <= frames; i++) {
          if (i) step();
          const left = angles('left'), right = angles('right'), hip = point('hips');
          const hand = Math.max(...['left', 'right'].map(side => point(side + 'Hand').y - point(side + 'UpperArm').y));
          rows.push({ frame: i, seconds: action.time, left, right, hipsY: hip.y, hand,
            yawRotation: toDeg(hips.getWorldQuaternion(hipQ).angleTo(hipQ0)),
            hairAngle: hair.length ? hair.reduce((sum, bone, j) => sum + toDeg(bone.quaternion.angleTo(hairQ0[j])), 0) / hair.length : null,
            squat: 0.35 * (left + right) + 0.30 * Math.min(left, right) + 75 * Math.max(0, hip0.y - hip.y),
          });
        }
        const strongest = key => rows.reduce((a, b) => a[key] >= b[key] ? a : b).frame;
        const picks = [];
        const pick = (frame, suffix, direction = front, region = 'moving') => picks.push({ frame, name: `${prefix}-${suffix}`, direction, region });
        if (id === 'walk') {
          pick(Math.round(frames * 0.25), 'a');
          pick(Math.round(frames * 0.62), 'b', frontThreeQuarter);
        } else if (id === '05') {
          pick(strongest('yawRotation'), 'turn', front);
          if (hair.length) pick(strongest('hairAngle'), 'hair-swing', [0.74, 0.04, -0.67]);
        } else {
          const deepest = strongest('squat');
          const stepAside = Math.round(0.32 * fps);
          if (id === '02') pick(strongest('hand'), 'greeting', front);
          pick(Math.max(0, deepest - stepAside), 'enter', frontThreeQuarter, 'skirt');
          pick(deepest, 'deepest-front', front, 'skirt');
          pick(deepest, 'deepest-oblique', frontThreeQuarter, 'skirt');
          pick(Math.min(frames, deepest + stepAside), 'rise', frontThreeQuarter, 'skirt');
        }
        pick(frames, 'end');
        const ordered = [...picks].sort((a, b) => a.frame - b.frame);
        const shots = new Map();
        begin();
        for (let i = 0; i <= ordered.at(-1).frame; i++) {
          if (i) step();
          for (const p of ordered) if (p.frame === i) {
            shots.set(p.name, capture(p.name, p.direction, p.region, { ...rows[i], seconds: action.time }));
            frameCamera(front, 'moving');
          }
        }
        return { id, url, duration, frames, terminalTime: rows.at(-1).seconds, peak: rows[strongest('squat')],
          maxHairAngle: hair.length ? rows[strongest('hairAngle')].hairAngle : null, rows,
          shots: picks.map(p => shots.get(p.name)),
        };
      },
      async board(shots, title) {
        const cols = shots[0].region === 'shoulder' ? 2 : 5, w = 310, h = 353, gutter = 10, header = 66;
        const canvas = document.createElement('canvas');
        canvas.width = cols * (w + gutter) + gutter;
        canvas.height = header + Math.ceil(shots.length / cols) * (h + gutter) + gutter;
        const g = canvas.getContext('2d');
        g.fillStyle = '#fff';
        g.fillRect(0, 0, canvas.width, canvas.height);
        g.fillStyle = '#17202a';
        g.font = 'bold 24px sans-serif';
        g.fillText(title, gutter, 29);
        g.font = '15px sans-serif';
        g.fillText(`Charakuru Stage | 60 Hz spring simulation | default NPR ${rig.animeNPR?.enabled ? 'on' : 'off'} | for visual inspection`, gutter, 52);
        for (const [i, shot] of shots.entries()) {
          const img = new Image();
          img.src = 'data:image/png;base64,' + shot.png;
          await img.decode();
          const x = gutter + (i % cols) * (w + gutter), y = header + Math.floor(i / cols) * (h + gutter);
          const imageH = h - 31, imageW = Math.round(img.width * imageH / img.height);
          g.fillStyle = '#edf0f4';
          g.fillRect(x, y, w, imageH);
          g.drawImage(img, x + (w - imageW) / 2, y, imageW, imageH);
          g.fillStyle = '#17202a';
          g.font = '14px sans-serif';
          g.fillText(shot.name, x + 6, y + imageH + 20);
          if (shot.seconds != null) g.fillText(`${shot.seconds.toFixed(2)} s`, x + w - 50, y + imageH + 20);
        }
        return canvas.toDataURL('image/png').split(',')[1];
      },
    };

    const gl = stage.renderer.getContext();
    const debug = gl.getExtension('WEBGL_debug_renderer_info');
    return { size: [innerWidth, innerHeight], height, dynamicPolish: !!rig.dynamicPolish, npr: savedNpr(),
      gpu: gl.getParameter(debug?.UNMASKED_RENDERER_WEBGL ?? gl.RENDERER),
      springNames: springs.map(bone => bone.name), hairSpringCount: hair.length,
      restGaze: 'neutral', motionGaze: 'camera', motionPlayback: 'one complete cycle with clamped end pose',
    };
  }, FPS) };

  let shots;
  if (focus) {
    const selected = [...new Set(focus[2].split(',').map(Number))];
    const preview = await page.evaluate(([id, frames]) => window.qa.motion(id, frames), [focus[1], selected]);
    shots = preview.shots;
    report.preview = { id: focus[1], selected, frames: preview.frames, duration: preview.duration };
    report.runtime.motionPlayback = 'partial preview, not a complete cycle';
  } else if (expressionsOnly) {
    shots = [];
  } else if (diagnoseRest) {
    const diagnostic = await page.evaluate(() => window.qa.diagnoseRest());
    shots = diagnostic.shots;
    report.diagnostic = diagnostic.diagnostic;
  } else {
    shots = await page.evaluate(() => window.qa.rest());
    for (const id of ['walk', '02', '05', '07']) {
      const { shots: motionShots, ...motion } = await page.evaluate(key => window.qa.motion(key), id);
      report.motions.push(motion);
      shots.push(...motionShots);
      console.log(`${id}: ${motion.frames + 1} frames, terminal ${motion.terminalTime.toFixed(3)} s`);
    }
  }
  if (verifyExpressions || expressionsOnly) {
    const expressions = await page.evaluate(captureExamples => window.qa.expressions(captureExamples), !expressionsOnly && !args.includes('--motion-board'));
    report.expressions = expressions.report;
    shots.push(...expressions.shots);
    const invalid = expressions.report.filter(entry => !entry.bound || !entry.active || !entry.reset);
    if (invalid.length) errors.push(`Missing, inactive, or non-resetting expressions: ${invalid.map(entry => entry.name).join(', ')}`);
    if (verifyExpressions && !report.runtime.npr.hasEmbeddedSdf) errors.push('Face SDF did not initialize');
  }
  await fs.mkdir(out, { recursive: true });
  for (const { png, ...shot } of shots) {
    report.captures.push(shot);
  }
  if (shots.length) {
    const title = (focus ? 'Preview: ' : '') + path.basename(avatar);
    const board = await page.evaluate(({ shots, title }) => window.qa.board(shots, title), { shots, title });
    await fs.writeFile(path.join(out, focus ? 'motion-preview.png' : 'stage-qa-board.png'), Buffer.from(board, 'base64'));
  }
  for (const shot of report.captures) {
    if (shot.covered < 500) errors.push(`Blank or nearly blank capture: ${shot.name}`);
    if (['full', 'moving'].includes(shot.region) && (shot.bounds[0] <= 1 || shot.bounds[1] <= 1 || shot.bounds[2] >= report.runtime.size[0] - 2 || shot.bounds[3] >= report.runtime.size[1] - 2)) {
      errors.push(`Full-figure capture reaches the canvas edge: ${shot.name}`);
    }
  }
  for (const motion of report.motions) {
    if (Math.abs(motion.duration - motion.terminalTime) > 1e-6) errors.push(`Incomplete motion: ${motion.id}`);
    const pose = motion.rows.map(row => [row.left, row.right, row.hipsY, row.hand, row.yawRotation].map(v => v.toFixed(3)).join(','));
    if (pose.some(v => /NaN|Infinity/.test(v)) || new Set(pose).size < 3) errors.push(`Missing or invalid pose variation: ${motion.id}`);
  }
  if (!expressionsOnly && (!report.runtime.npr.enabled || !report.runtime.dynamicPolish)) errors.push('Native NPR or skirt dynamic polish did not initialize');
  const after = await fs.stat(avatar);
  if (after.size !== fileStats.size || after.mtimeMs !== fileStats.mtimeMs) errors.push('VRM changed during Stage QA');
  report.runtimeSmokePassed = errors.length === 0;
} catch (error) {
  errors.push(error.stack || error.message);
} finally {
  await browser?.close();
  await new Promise(resolve => server.close(resolve));
}

await fs.mkdir(out, { recursive: true });
await fs.writeFile(path.join(out, focus ? 'motion-preview.json' : 'stage-qa.json'), JSON.stringify(report, null, 2) + '\n');
if (!report.runtimeSmokePassed) {
  console.error(errors.join('\n'));
  process.exitCode = 1;
}
console.log(`Stage QA: ${report.captures.length} captures; ${errors.length} errors; ${out}`);
