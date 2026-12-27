import { register } from 'node:module';
import fs from 'node:fs/promises';
import path from 'node:path';

const threeURL = 'file:///D:/charakuru/public/vendor/three.module.js';
register(
  'data:text/javascript,' +
    encodeURIComponent(
      `export async function resolve(s,c,next){return s==='three'?{url:${JSON.stringify(threeURL)},shortCircuit:true}:next(s,c);}`
    ),
  import.meta.url
);

const THREE = await import('three');
const { PreviewAvatar } = await import('file:///D:/charakuru/public/preview-avatar.mjs');
const { inspectPreviewGLTF } = await import('file:///D:/charakuru/public/preview-gltf.mjs');

function geometryOnly(bytes) {
  const buf = bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength);
  const view = new DataView(buf);
  const jlen = view.getUint32(12, true);
  const json = JSON.parse(new TextDecoder().decode(new Uint8Array(buf, 20, jlen)));
  // Strip images for fast headless CPU load in Node
  delete json.images;
  delete json.textures;
  for (const m of json.materials || []) {
    if (m.pbrMetallicRoughness) delete m.pbrMetallicRoughness.baseColorTexture;
    if (m.extensions?.VRMC_materials_mtoon) delete m.extensions.VRMC_materials_mtoon.shadeMultiplyTexture;
    delete m.normalTexture;
    delete m.emissiveTexture;
  }
  const jb = new TextEncoder().encode(JSON.stringify(json));
  const padded = Math.ceil(jb.length / 4) * 4;
  const tail = new Uint8Array(buf, 20 + jlen);
  const out = new Uint8Array(20 + padded + tail.length);
  const ov = new DataView(out.buffer);
  ov.setUint32(0, 0x46546c67, true);
  ov.setUint32(4, 2, true);
  ov.setUint32(8, out.length, true);
  ov.setUint32(12, padded, true);
  ov.setUint32(16, 0x4e4f534a, true);
  out.fill(32, 20, 20 + padded);
  out.set(jb, 20);
  out.set(tail, 20 + padded);
  return out;
}

const [vrmPath, vrmaDir] = process.argv.slice(2);
if (!vrmPath || !vrmaDir) {
  console.error('Usage: node audit_vrma_physics.mjs <avatar.vrm> <vrma_dir>');
  process.exit(1);
}

const rawVrm = await fs.readFile(vrmPath);
const liteVrm = geometryOnly(rawVrm);
const scene = new THREE.Scene();
const avatar = new PreviewAvatar({ scene });
avatar.setActive(true);
await avatar.loadVRM(new File([liteVrm], path.basename(vrmPath)));

const vrm = avatar.vrm;
const joints = [...(vrm.springBoneManager?.joints ?? [])];
console.log(`Loaded VRM: ${joints.length} spring joints`);

// Group joints by chain prefix (e.g. Hair_Back_L1, Hair_Side_L, Skirt_F, BowTail_L)
const groupOf = (name) => {
  const m = name.match(/^(Hair_Back_[LR]\d|Hair_Side_[LR]|Skirt_[A-Z]+|BowTail_[LR])/);
  return m ? m[1] : name;
};

// Record rest-pose local bone directions (parent-space) for angle deflection check
vrm.scene.updateMatrixWorld(true);
const restDir = new Map();
for (const j of joints) {
  if (!j.child) continue;
  const p = new THREE.Vector3();
  const c = new THREE.Vector3();
  j.bone.getWorldPosition(p);
  j.child.getWorldPosition(c);
  const d = c.sub(p).normalize();
  // express in parent world space
  const pq = new THREE.Quaternion();
  j.bone.parent.getWorldQuaternion(pq);
  restDir.set(j, d.applyQuaternion(pq.invert()).clone());
}

const files = (await fs.readdir(vrmaDir)).filter((f) => f.endsWith('.vrma')).sort();
let anyFail = false;

for (const f of files) {
  const fbytes = await fs.readFile(path.join(vrmaDir, f));
  await avatar.loadVRMA(new File([fbytes], f));
  avatar.play();

  const dur = Math.min(avatar.action.getClip().duration, 4.0);
  const steps = Math.max(60, Math.round(dur * 60));

  const prevPos = new Map();
  const stats = {}; // group -> { maxAngleDeg, maxSnapCm, maxDispCm }
  const restWorld = new Map();

  for (let s = 0; s < steps; s++) {
    avatar.tick(1 / 60);
    vrm.scene.updateMatrixWorld(true);
    for (const j of joints) {
      if (!j.child) continue;
      const gname = groupOf(j.bone.name);
      stats[gname] ??= { maxAngleDeg: 0, maxSnapCm: 0, maxDispCm: 0 };
      const p = new THREE.Vector3();
      const c = new THREE.Vector3();
      j.bone.getWorldPosition(p);
      j.child.getWorldPosition(c);
      const curDirWorld = c.clone().sub(p).normalize();
      const pq = new THREE.Quaternion();
      j.bone.parent.getWorldQuaternion(pq);
      const curDirLocal = curDirWorld.clone().applyQuaternion(pq.invert());
      const dot = THREE.MathUtils.clamp(curDirLocal.dot(restDir.get(j)), -1, 1);
      const ang = THREE.MathUtils.radToDeg(Math.acos(dot));
      if (ang > stats[gname].maxAngleDeg) stats[gname].maxAngleDeg = ang;

      // displacement relative to bone root in parent frame (approx chain sway)
      const rel = c.clone().sub(p);
      if (s === 0) {
        restWorld.set(j, curDirLocal.clone());
      } else {
        const prev = prevPos.get(j);
        const snap = c.distanceTo(prev) * 100; // cm per frame
        if (s > 3 && snap > stats[gname].maxSnapCm) stats[gname].maxSnapCm = snap;
        const disp = curDirLocal.distanceTo(restDir.get(j)) * rel.length() * 100;
        if (disp > stats[gname].maxDispCm) stats[gname].maxDispCm = disp;
      }
      prevPos.set(j, c.clone());
    }
  }

  // Summarize per-category (Hair_Back, Hair_Side, Skirt, BowTail)
  const cat = {};
  for (const [gn, st] of Object.entries(stats)) {
    const k = gn.startsWith('Hair_Back')
      ? 'Hair_Back'
      : gn.startsWith('Hair_Side')
        ? 'Hair_Side'
        : gn.startsWith('Skirt_')
          ? 'Skirt'
          : 'BowTail';
    cat[k] ??= { maxAngleDeg: 0, maxSnapCm: 0, maxDispCm: 0, worstChain: '' };
    if (st.maxAngleDeg > cat[k].maxAngleDeg) {
      cat[k].maxAngleDeg = st.maxAngleDeg;
      cat[k].worstChain = gn;
    }
    if (st.maxSnapCm > cat[k].maxSnapCm) cat[k].maxSnapCm = st.maxSnapCm;
    if (st.maxDispCm > cat[k].maxDispCm) cat[k].maxDispCm = st.maxDispCm;
  }

  const flags = [];
  for (const [k, st] of Object.entries(cat)) {
    if (st.maxAngleDeg > 65) flags.push(`${k}:COLLAPSE(${st.maxAngleDeg.toFixed(0)}deg@${st.worstChain})`);
    if (st.maxSnapCm > 12) flags.push(`${k}:SNAP(${st.maxSnapCm.toFixed(1)}cm/f)`);
    if (st.maxDispCm < 0.3) flags.push(`${k}:FROZEN`);
  }
  if (flags.length) anyFail = true;
  console.log(
    `${f} (${dur.toFixed(1)}s): ` +
      Object.entries(cat)
        .map(([k, st]) => `${k}[ang=${st.maxAngleDeg.toFixed(0)}° disp=${st.maxDispCm.toFixed(1)}cm snap=${st.maxSnapCm.toFixed(1)}cm]`)
        .join(' | ') +
      (flags.length ? '  <-- ' + flags.join(', ') : '  OK')
  );
}
process.exit(anyFail ? 2 : 0);
