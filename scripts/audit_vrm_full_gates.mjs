#!/usr/bin/env node
/**
 * 8-gate VRM 1.0 CPU audit for the charakuru-jingxiu Gate 4 rig.
 *
 * Checks eight failure classes before browser review. GPU deformation is not sampled.
 *   Gate 1 — Rest-Pose Normal Integrity & Accessory Attachment (catches flipped grey skirts/chin & floating bows!)
 *   Gate 2 — 4x4 SpringBone Zero-Overlap, Leg-Collider Sanity & Skirt-Driver Continuity
 *   Gate 3 — True 4-Ray Skinned Hair-Body Solid Clipping across all 9 motions (REST, walk, VRMA_01..07)
 *   Gate 4 — Hair and full-body material primitive edge stretch
 *   Gate 5 — Deepest knee flexion and front skirt drape in VRMA_02 and VRMA_07
 *   Gate 6 — Weighted runtime hair chains, spin flare and walk swing
 *   Gate 7 — Shared-material unbaked pure-black texels & Face8K/BodySkin neck color match
 *   Gate 8 — Neck weight purity (no shoulder/arm pull) & duplicate overlapping neck-stump check
 *
 * Usage:
 *   node audit_vrm_full_gates.mjs <avatar.vrm> [polishModulePath] [motionsRootDir] [--quick=02,07]
 */
import { spawnSync } from 'node:child_process';
import { existsSync } from 'node:fs';
import { createRequire, register } from 'node:module';
import fs from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

globalThis.self = globalThis;
globalThis.window = globalThis;
globalThis.createImageBitmap = async () => ({ width: 1, height: 1, close() {} });
globalThis.document = {
  createElementNS: () => ({ width: 1, height: 1, getContext: () => null }),
  createElement: () => ({ width: 1, height: 1, getContext: () => null }),
};

const vrmPath = process.argv[2];
if (!vrmPath) {
  console.error('Usage: node audit_vrm_full_gates.mjs <avatar.vrm> [polishModulePath] [motionsRootDir] [--quick=02,07]');
  process.exit(1);
}
const args = process.argv.slice(3);
const quickArg = args.at(-1)?.startsWith('--quick=') ? args.pop() : null;
const quickSpec = quickArg && /^--quick=(REST|walk|0[1-7])(?:,(?:REST|walk|0[1-7]))*(?::(\d+))?$/.exec(quickArg);
if (args.length > 2 || args.some(a => a.startsWith('--')) || (quickArg && !quickSpec)) {
  throw Error('Use --quick=02,07 or --quick=02:142 as the last argument');
}
const quick = quickSpec ? quickArg.slice(8).split(':')[0].split(',') : null;
const stopFrame = quickSpec?.[2] ? Number(quickSpec[2]) : null;
if (stopFrame !== null && (!Number.isSafeInteger(stopFrame) || stopFrame < 1 || quick.includes('REST'))) throw Error('Invalid quick stop frame');
const polishPath = args[0] || 'D:/charakuru/public/app/three/vrm-dynamic-polish.mjs';
const motionsRoot = args[1] || 'D:/charakuru/public';
const vendorDir = path.join(motionsRoot, 'vendor');

const threeURL = pathToFileURL(path.join(vendorDir, 'three.module.js')).href;
const vrmURL = pathToFileURL(path.join(vendorDir, 'three-vrm.module.js')).href;
register(
  'data:text/javascript,' +
    encodeURIComponent(`export async function resolve(s, c, next) {
      if (s === 'three') return { url: ${JSON.stringify(threeURL)}, shortCircuit: true };
      if (s === '@pixiv/three-vrm') return { url: ${JSON.stringify(vrmURL)}, shortCircuit: true };
      return next(s, c);
    }`),
  import.meta.url,
);

const THREE = await import('three');
const { GLTFLoader } = await import(pathToFileURL(path.join(vendorDir, 'GLTFLoader.js')).href);
const { VRMLoaderPlugin } = await import(pathToFileURL(path.join(vendorDir, 'three-vrm.module.js')).href);
const { VRMAnimationLoaderPlugin, createVRMAnimationClip } = await import(
  pathToFileURL(path.join(vendorDir, 'three-vrm-animation.module.js')).href
);

let installDynamicPolish = null;
let polishLoadError = null;
try {
  const mod = await import(pathToFileURL(path.resolve(polishPath)).href);
  installDynamicPolish = mod.installDynamicPolish || null;
  if (!installDynamicPolish) polishLoadError = 'module does not export installDynamicPolish';
} catch (error) {
  polishLoadError = error.code || error.message;
}

const bytes = await fs.readFile(vrmPath);
const dv = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
const jsonLen = dv.getUint32(12, true);
const gltfJson = JSON.parse(bytes.subarray(20, 20 + jsonLen).toString('utf8'));
let meshoptDecoder;
if (gltfJson.bufferViews?.some((v) => v.extensions?.EXT_meshopt_compression)) {
  let modulePath;
  try {
    modulePath = createRequire(import.meta.url).resolve('meshoptimizer');
  } catch {
    throw new Error('This VRM uses EXT_meshopt_compression. Install meshoptimizer or set NODE_PATH to its installation.');
  }
  ({ MeshoptDecoder: meshoptDecoder } = await import(pathToFileURL(modulePath)));
  await meshoptDecoder.ready;
}

async function loadVRM(buf) {
  const loader = new GLTFLoader();
  if (meshoptDecoder) loader.setMeshoptDecoder(meshoptDecoder);
  loader.register((parser) => new VRMLoaderPlugin(parser));
  const ab = buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength);
  return new Promise((resolve, reject) => loader.parse(ab, '', resolve, reject));
}

async function loadVRMA(filePath) {
  const buf = await fs.readFile(filePath);
  const loader = new GLTFLoader();
  loader.register((parser) => new VRMAnimationLoaderPlugin(parser));
  const ab = buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength);
  const gltf = await new Promise((resolve, reject) => loader.parse(ab, '', resolve, reject));
  return gltf.userData.vrmAnimations[0];
}

const hairBoneName = /^(?:Hair_|FrontLock_|Fringe_)/i;
const skirtBoneName = /^Skirt_/i;
const skirtColumns = ['F', 'FL', 'L', 'BL', 'B', 'BR', 'R', 'FR'];
const lane = (attr, i, k) => (k === 0 ? attr.getX(i) : k === 1 ? attr.getY(i) : k === 2 ? attr.getZ(i) : attr.getW(i));

function findPrimaryMeshes(vrm) {
  let bodyMesh = null, bodyVerts = 0;
  let hairMesh = null, hairVerts = 0;
  const accessoryMeshes = [];
  const bodyPrimitives = [], hairPrimitives = [], skinMeshes = [];
  const headBone = vrm.humanoid.getRawBoneNode('head');
  const hipsBone = vrm.humanoid.getRawBoneNode('hips');
  const bodyBones = new Set(Object.entries(vrm.humanoid.humanBones)
    .filter(([role]) => !/^(?:head|jaw|leftEye|rightEye)$/.test(role)).map(([, entry]) => entry.node));

  vrm.scene.traverse((o) => {
    if (!o.isMesh || !o.geometry?.getAttribute('position')) return;
    const pos = o.geometry.getAttribute('position');
    const mn = (Array.isArray(o.material) ? o.material : [o.material]).filter((m) => !m?.isOutline).map((m) => m?.name || '').join(',');
    const facialDetail = mn.includes('VRM_EA_card_') || /Globe|Lash|Teeth|Tongue|Oral|Lip|Eyelid/i.test(mn);

    if (o.isSkinnedMesh && o.skeleton) {
      const si = o.geometry.getAttribute('skinIndex');
      const sw = o.geometry.getAttribute('skinWeight');
      if (!si || !sw || !pos.count) return;
      const bones = o.skeleton.bones;
      const weighted = new Set();
      for (let i = 0; i < pos.count; i++) {
        for (let k = 0; k < 4; k++) {
          if (lane(sw, i, k) > 1e-5) weighted.add(lane(si, i, k));
        }
      }
      const influence = Array.from(weighted, (i) => bones[i]).filter(Boolean);
      const weightedHair = influence.filter((b) => hairBoneName.test(b.name));
      const hasBodyBones = influence.some((b) => bodyBones.has(b) || skirtBoneName.test(b.name));
      const hasBowBones = influence.some((b) => /Bow|Ribbon/i.test(b.name));
      const id = skinMeshes.push(o) - 1;
      const primitive = { id, mesh: o, matName: mn || o.name || `mesh #${id}`, weightedHair };
      if (hasBodyBones) bodyPrimitives.push(primitive);
      if (weightedHair.length) hairPrimitives.push(primitive);
      if (facialDetail) return;
      if ((/Bow|Ribbon|Pin|Sunstone/i.test(o.name) || /Bow|Ribbon|Pin|Sunstone/i.test(mn) || hasBowBones) && pos.count < 25000) {
        accessoryMeshes.push({ mesh: o, name: o.name || mn, matName: mn });
      } else {
        if (hasBodyBones && pos.count > bodyVerts) {
          bodyMesh = o; bodyVerts = pos.count;
        }
        if ((weightedHair.length || /HeadHair/i.test(mn)) && pos.count > hairVerts) {
          hairMesh = o; hairVerts = pos.count;
        }
      }
    } else if (/Bow|Ribbon|Pin|Sunstone/i.test(o.name) || /Bow|Ribbon|Pin|Sunstone/i.test(mn)) {
      accessoryMeshes.push({ mesh: o, name: o.name || mn, matName: mn });
    }
  });
  return { bodyMesh, hairMesh, accessoryMeshes, headBone, hipsBone, bodyPrimitives, hairPrimitives, skinMeshes };
}

function skinAllVerts(mesh, outArr, subsetIdx, vertexOffset = 0) {
  const morphs = mesh.morphTargetInfluences;
  if (morphs?.some((w) => w !== 0)) {
    const p = new THREE.Vector3();
    for (const i of subsetIdx) {
      mesh.getVertexPosition(i, p).applyMatrix4(mesh.matrixWorld).toArray(outArr, (vertexOffset + i) * 3);
    }
    return;
  }
  const pos = mesh.geometry.getAttribute('position');
  const si = mesh.geometry.getAttribute('skinIndex');
  const sw = mesh.geometry.getAttribute('skinWeight');
  const bm = mesh.skeleton.boneMatrices;
  const bind = mesh.bindMatrix.elements;
  const toWorld = new THREE.Matrix4().multiplyMatrices(mesh.matrixWorld, mesh.bindMatrixInverse).elements;
  for (let idx = 0; idx < subsetIdx.length; idx++) {
    const i = subsetIdx[idx];
    const x = pos.getX(i), y = pos.getY(i), z = pos.getZ(i);
    const vx = bind[0] * x + bind[4] * y + bind[8] * z + bind[12];
    const vy = bind[1] * x + bind[5] * y + bind[9] * z + bind[13];
    const vz = bind[2] * x + bind[6] * y + bind[10] * z + bind[14];
    let sx = 0, sy = 0, sz = 0;
    for (let k = 0; k < 4; k++) {
      const w = k === 0 ? sw.getX(i) : k === 1 ? sw.getY(i) : k === 2 ? sw.getZ(i) : sw.getW(i);
      if (w <= 0) continue;
      const bi = (k === 0 ? si.getX(i) : k === 1 ? si.getY(i) : k === 2 ? si.getZ(i) : si.getW(i)) * 16;
      sx += w * (bm[bi] * vx + bm[bi + 4] * vy + bm[bi + 8] * vz + bm[bi + 12]);
      sy += w * (bm[bi + 1] * vx + bm[bi + 5] * vy + bm[bi + 9] * vz + bm[bi + 13]);
      sz += w * (bm[bi + 2] * vx + bm[bi + 6] * vy + bm[bi + 10] * vz + bm[bi + 14]);
    }
    const out = (vertexOffset + i) * 3;
    outArr[out] = toWorld[0] * sx + toWorld[4] * sy + toWorld[8] * sz + toWorld[12];
    outArr[out + 1] = toWorld[1] * sx + toWorld[5] * sy + toWorld[9] * sz + toWorld[13];
    outArr[out + 2] = toWorld[2] * sx + toWorld[6] * sy + toWorld[10] * sz + toWorld[14];
  }
}

function planEdges(primitives, budget, maxRestY = Infinity) {
  const plans = primitives.map(({ id, mesh, matName }) => {
    const pos = mesh.geometry.getAttribute('position');
    const index = mesh.geometry.getIndex();
    const rest = new Float32Array(pos.count * 3);
    const p = new THREE.Vector3();
    for (let i = 0; i < pos.count; i++) p.fromBufferAttribute(pos, i).applyMatrix4(mesh.matrixWorld).toArray(rest, i * 3);
    const size = index?.count ?? pos.count;
    const edges = [], seen = new Set();
    const add = (a, b) => {
      const u = Math.min(a, b), v = Math.max(a, b);
      if (rest[u * 3 + 1] >= maxRestY && rest[v * 3 + 1] >= maxRestY) return;
      const key = u * pos.count + v;
      if (seen.has(key)) return;
      seen.add(key);
      const length = edgeLength(rest, u, v);
      if (length > 0.002) edges.push(u, v, length);
    };
    for (let i = 0; i + 2 < size; i += 3) {
      const a = index ? index.getX(i) : i;
      const b = index ? index.getX(i + 1) : i + 1;
      const c = index ? index.getX(i + 2) : i + 2;
      add(a, b); add(b, c); add(c, a);
    }
    return { id, matName, rest, edges, total: edges.length / 3 };
  });
  // Give small trim pieces full coverage before allocating the rest by edge count.
  const total = plans.reduce((n, p) => n + p.total, 0);
  const reserved = plans.reduce((n, p) => n + Math.min(p.total, 256), 0);
  let carry = 0;
  return plans.map(({ edges, ...p }) => {
    const reserve = Math.min(p.total, 256);
    const remaining = total > reserved ? (p.total - reserve) / (total - reserved) : 0;
    carry += remaining * Math.max(0, budget - reserved);
    const extra = Math.min(p.total - reserve, Math.floor(carry));
    carry -= extra;
    const sample = total <= budget ? p.total : reserve + extra;
    const selected = new Float64Array(sample * 3), verts = new Set();
    for (let e = 0; e < sample; e++) {
      const src = 3 * Math.floor((e + 0.5) * p.total / sample);
      selected.set([edges[src], edges[src + 1], edges[src + 2]], e * 3);
      verts.add(edges[src]); verts.add(edges[src + 1]);
    }
    return { ...p, edges: selected, verts: Uint32Array.from(verts) };
  });
}

function edgeLength(points, u, v) {
  const a = u * 3, b = v * 3;
  const dx = points[a] - points[b], dy = points[a + 1] - points[b + 1], dz = points[a + 2] - points[b + 2];
  return Math.sqrt(dx * dx + dy * dy + dz * dz);
}

async function inspectSpringChains(gltf, hairPrimitives) {
  const vrm = gltf.userData.vrm;
  const nodes = gltfJson.nodes || [];
  const runtimeNodes = await gltf.parser.getDependencies('node');
  const runtimeJoints = new Map();
  for (const joint of vrm.springBoneManager?.joints || []) {
    if (!runtimeJoints.has(joint.bone)) runtimeJoints.set(joint.bone, []);
    runtimeJoints.get(joint.bone).push(joint);
  }
  const weightedHair = new Set(hairPrimitives.flatMap((p) => p.weightedHair));
  const torsoNodes = new Set(['hips', 'spine', 'chest', 'upperChest'].map((role) => vrm.humanoid.getRawBoneNode(role)).filter(Boolean));
  const runtimeNodeIds = new Map(runtimeNodes.map((node, i) => [node, i]));
  const skirt = new Map(), hair = [], errors = { skirt: [], hair: [] };
  const used = new Set(), coveredHairNodes = new Set();
  const specs = gltfJson.extensions?.VRMC_springBone?.springs || [];
  for (const spec of specs) {
    const ids = (spec.joints || []).map((j) => j.node);
    const rootName = nodes[ids[0]]?.name || '';
    const label = spec.name || rootName || '(unnamed)';
    const kind = [rootName, label].some((n) => skirtBoneName.test(n)) ? 'skirt' :
      [rootName, label].some((n) => hairBoneName.test(n)) ? 'hair' : null;
    if (!kind) continue;
    const reject = (reason) => errors[kind].push(`${label}: ${reason}`);
    const rootMatch = /^Skirt_([A-Z]+)_(01|02)$/i.exec(rootName);
    const column = rootMatch?.[1]?.toUpperCase();
    let waist = runtimeNodes[ids[0]];
    if (kind === 'skirt' && (!skirtColumns.includes(column) || ids.length < 4 || skirt.has(column))) {
      reject('expected a unique skirt column with at least three spring joints');
      continue;
    }
    if (kind === 'skirt' && rootMatch[2] === '02') {
      waist = waist?.parent;
      const waistId = runtimeNodeIds.get(waist);
      const waistName = nodes[waistId]?.name?.toUpperCase();
      if (waistName !== `SKIRT_${column}_01` || runtimeJoints.has(waist) || !nodes[waistId].children?.includes(ids[0])) {
        reject('missing the same-column, non-spring _01 rigid waist parent');
        continue;
      }
      let anchor = waist.parent;
      while (anchor && !runtimeJoints.has(anchor) && !torsoNodes.has(anchor)) anchor = anchor.parent;
      if (!torsoNodes.has(anchor)) {
        reject('rigid waist parent is not anchored to a humanoid torso bone');
        continue;
      }
    }
    if (ids.length < 2 || new Set(ids).size !== ids.length) {
      reject('missing or repeated chain nodes');
      continue;
    }
    const pairs = [];
    for (let i = 0; i + 1 < ids.length; i++) {
      const a = ids[i], b = ids[i + 1];
      const bone = runtimeNodes[a], child = runtimeNodes[b];
      if (!nodes[a]?.children?.includes(b) || !child || child.parent !== bone) {
        reject(`${nodes[a]?.name || a} -> ${nodes[b]?.name || b} is not a direct parent-child pair`);
        break;
      }
      const matches = (runtimeJoints.get(bone) || []).filter((j) => j.child === child);
      const length = new THREE.Vector3().setFromMatrixPosition(bone.matrixWorld)
        .distanceTo(new THREE.Vector3().setFromMatrixPosition(child.matrixWorld));
      if (matches.length !== 1 || used.has(matches[0]) || !(length > 1e-5)) {
        reject(`${nodes[a]?.name || a} -> ${nodes[b]?.name || b} has no unique, positive-length runtime joint`);
        break;
      }
      pairs.push(matches[0]);
    }
    if (pairs.length !== ids.length - 1) continue;
    const chain = { label, pairs, waist, end: pairs.at(-1).child };
    if (kind === 'hair' && !ids.some((i) => weightedHair.has(runtimeNodes[i]))) {
      reject('no loaded mesh carries skin weight on this chain');
      continue;
    }
    for (const j of pairs) used.add(j);
    if (kind === 'skirt') skirt.set(column, chain);
    else {
      hair.push(chain);
      for (const i of ids) coveredHairNodes.add(runtimeNodes[i]);
    }
  }
  const missingSkirt = skirtColumns.filter((k) => !skirt.has(k));
  if (missingSkirt.length) errors.skirt.push(`missing runtime skirt columns: ${missingSkirt.join(', ')}`);
  if (!hair.length) errors.hair.push('no weighted runtime hair chain');
  const unbound = [...weightedHair].filter((b) => /_\d+(?:_CharakitEnd)?$/i.test(b.name) && !coveredHairNodes.has(b));
  if (unbound.length) errors.hair.push(`weighted nodes without a runtime chain: ${unbound.map((b) => b.name).join(', ')}`);
  return { skirt, hair, errors };
}

const BINS = 28;
function buildTriRaycastAccel(vWorld, triIdx, triCount) {
  let yMin = 1e9, yMax = -1e9, zMin = 1e9, zMax = -1e9, xMin = 1e9, xMax = -1e9;
  for (let t = 0; t < triCount; t++) {
    for (let k = 0; k < 3; k++) {
      const vi = triIdx[t * 3 + k] * 3;
      const x = vWorld[vi], y = vWorld[vi + 1], z = vWorld[vi + 2];
      if (x < xMin) xMin = x; if (x > xMax) xMax = x;
      if (y < yMin) yMin = y; if (y > yMax) yMax = y;
      if (z < zMin) zMin = z; if (z > zMax) zMax = z;
    }
  }
  const dy = Math.max(1e-4, (yMax - yMin) / BINS);
  const dz = Math.max(1e-4, (zMax - zMin) / BINS);
  const dx = Math.max(1e-4, (xMax - xMin) / BINS);
  const yzGrid = Array.from({ length: BINS * BINS }, () => []);
  const xyGrid = Array.from({ length: BINS * BINS }, () => []);

  for (let t = 0; t < triCount; t++) {
    const i0 = triIdx[t * 3] * 3, i1 = triIdx[t * 3 + 1] * 3, i2 = triIdx[t * 3 + 2] * 3;
    const x0 = vWorld[i0], y0 = vWorld[i0 + 1], z0 = vWorld[i0 + 2];
    const x1 = vWorld[i1], y1 = vWorld[i1 + 1], z1 = vWorld[i1 + 2];
    const x2 = vWorld[i2], y2 = vWorld[i2 + 1], z2 = vWorld[i2 + 2];
    const ty0 = Math.max(0, Math.min(BINS - 1, Math.floor((Math.min(y0, y1, y2) - yMin) / dy)));
    const ty1 = Math.max(0, Math.min(BINS - 1, Math.floor((Math.max(y0, y1, y2) - yMin) / dy)));
    const tz0 = Math.max(0, Math.min(BINS - 1, Math.floor((Math.min(z0, z1, z2) - zMin) / dz)));
    const tz1 = Math.max(0, Math.min(BINS - 1, Math.floor((Math.max(z0, z1, z2) - zMin) / dz)));
    const tx0 = Math.max(0, Math.min(BINS - 1, Math.floor((Math.min(x0, x1, x2) - xMin) / dx)));
    const tx1 = Math.max(0, Math.min(BINS - 1, Math.floor((Math.max(x0, x1, x2) - xMin) / dx)));
    for (let iy = ty0; iy <= ty1; iy++) {
      for (let iz = tz0; iz <= tz1; iz++) yzGrid[iy * BINS + iz].push(t);
      for (let ix = tx0; ix <= tx1; ix++) xyGrid[iy * BINS + ix].push(t);
    }
  }

  function rayHitsX(px, py, pz, tris) {
    let cPos = 0, cNeg = 0, minExit = 1e9, minTri = -1;
    const qy = py + 1.13e-6, qz = pz + 1.37e-6;
    for (let n = 0; n < tris.length; n++) {
      const t = tris[n];
      const i0 = triIdx[t * 3] * 3, i1 = triIdx[t * 3 + 1] * 3, i2 = triIdx[t * 3 + 2] * 3;
      const ay = vWorld[i0 + 1], az = vWorld[i0 + 2];
      const by = vWorld[i1 + 1], bz = vWorld[i1 + 2];
      const cy = vWorld[i2 + 1], cz = vWorld[i2 + 2];
      const e1y = by - ay, e1z = bz - az, e2y = cy - ay, e2z = cz - az;
      const det = e1y * e2z - e1z * e2y;
      if (Math.abs(det) < 1e-12) continue;
      const inv = 1 / det, ry = qy - ay, rz = qz - az;
      const u = (ry * e2z - rz * e2y) * inv;
      if (u < 0 || u > 1) continue;
      const v = (e1y * rz - e1z * ry) * inv;
      if (v < 0 || u + v > 1) continue;
      const hx = vWorld[i0] + u * (vWorld[i1] - vWorld[i0]) + v * (vWorld[i2] - vWorld[i0]);
      const d = hx - px;
      if (d > 0) cPos++; else if (d < 0) cNeg++;
      const ad = Math.abs(d);
      if (ad < minExit) { minExit = ad; minTri = t; }
    }
    return { inPos: (cPos & 1) === 1, inNeg: (cNeg & 1) === 1, minExit, minTri };
  }

  function rayHitsZ(px, py, pz, tris) {
    let cPos = 0, cNeg = 0, minExit = 1e9, minTri = -1;
    const qx = px + 1.19e-6, qy = py + 1.43e-6;
    for (let n = 0; n < tris.length; n++) {
      const t = tris[n];
      const i0 = triIdx[t * 3] * 3, i1 = triIdx[t * 3 + 1] * 3, i2 = triIdx[t * 3 + 2] * 3;
      const ax = vWorld[i0], ay = vWorld[i0 + 1];
      const bx = vWorld[i1], by = vWorld[i1 + 1];
      const cx = vWorld[i2], cy = vWorld[i2 + 1];
      const e1x = bx - ax, e1y = by - ay, e2x = cx - ax, e2y = cy - ay;
      const det = e1x * e2y - e1y * e2x;
      if (Math.abs(det) < 1e-12) continue;
      const inv = 1 / det, rx = qx - ax, ry = qy - ay;
      const u = (rx * e2y - ry * e2x) * inv;
      if (u < 0 || u > 1) continue;
      const v = (e1x * ry - e1y * rx) * inv;
      if (v < 0 || u + v > 1) continue;
      const hz = vWorld[i0 + 2] + u * (vWorld[i1 + 2] - vWorld[i0 + 2]) + v * (vWorld[i2 + 2] - vWorld[i0 + 2]);
      const d = hz - pz;
      if (d > 0) cPos++; else if (d < 0) cNeg++;
      const ad = Math.abs(d);
      if (ad < minExit) { minExit = ad; minTri = t; }
    }
    return { inPos: (cPos & 1) === 1, inNeg: (cNeg & 1) === 1, minExit, minTri };
  }

  return (px, py, pz) => {
    if (px < xMin || px > xMax || py < yMin || py > yMax || pz < zMin || pz > zMax) return null;
    const ix = Math.max(0, Math.min(BINS - 1, Math.floor((px - xMin) / dx)));
    const iy = Math.max(0, Math.min(BINS - 1, Math.floor((py - yMin) / dy)));
    const iz = Math.max(0, Math.min(BINS - 1, Math.floor((pz - zMin) / dz)));
    const rx = rayHitsX(px, py, pz, yzGrid[iy * BINS + iz]);
    const rz = rayHitsZ(px, py, pz, xyGrid[iy * BINS + ix]);
    const votes = (rx.inPos ? 1 : 0) + (rx.inNeg ? 1 : 0) + (rz.inPos ? 1 : 0) + (rz.inNeg ? 1 : 0);
    if (votes < 3) return null;
    const depthM = Math.min(rx.minExit, rz.minExit);
    if (depthM < 0.003) return null;
    return { depthMm: depthM * 1000, tri: rx.minExit < rz.minExit ? rx.minTri : rz.minTri };
  };
}

const issues = [];
const warnings = [];
const fail = (gate, msg) => { issues.push(`[FAIL ${gate}] ${msg}`); console.log(`  [FAIL] ${msg}`); };
const warn = (gate, msg) => { warnings.push(`[WARN ${gate}] ${msg}`); console.log(`  [WARN] ${msg}`); };
const pass = (msg) => console.log(`  [OK] ${msg}`);

console.log(`========================================================================`);
console.log(`${quick ? 'MOTION PREVIEW ONLY' : '8-GATE FULL VRM AUDIT'}: ${path.basename(vrmPath)} | POLISH=${installDynamicPolish ? path.basename(polishPath) : 'NONE'}`);
console.log('CPU geometry/spring audit; shader deformation and visual quality require browser review.');
if (polishLoadError) warn('Motion-Polish', `Runtime polish not loaded (${polishLoadError}); checking native VRM only.`);

if (!quick) await auditRest();

async function auditRest() {
const restGltf = await loadVRM(bytes);
const restVRM = restGltf.userData.vrm;
restVRM.scene.updateMatrixWorld(true);
const restMeshes = findPrimaryMeshes(restVRM);
const restChains = await inspectSpringChains(restGltf, restMeshes.hairPrimitives);
console.log(`========================================================================`);

// ============================================================================
// GATE 1: Rest-Pose Normal Integrity & Accessory Attachment
// ============================================================================
console.log('\n[GATE 1] Rest-Pose Normal Integrity & Accessory Attachment');
{
  const { bodyMesh, hairMesh, accessoryMeshes, headBone, hipsBone } = restMeshes;

  const hipsY = hipsBone ? new THREE.Vector3().setFromMatrixPosition(hipsBone.matrixWorld).y : 0.92;
  const headPos = headBone ? new THREE.Vector3().setFromMatrixPosition(headBone.matrixWorld) : new THREE.Vector3(0, 1.40, 0);

  // 1a. Check Skirt / Lower-Coat outward radial normal consistency (catches recalc_face_normals flipping 48% grey!)
  if (bodyMesh?.geometry.getAttribute('normal')) {
    const pos = bodyMesh.geometry.getAttribute('position');
    const nrm = bodyMesh.geometry.getAttribute('normal');
    let outCnt = 0, totCnt = 0;
    const step = Math.max(1, Math.floor(pos.count / 12000));
    for (let i = 0; i < pos.count; i += step) {
      const x = pos.getX(i), y = pos.getY(i), z = pos.getZ(i);
      const r = Math.hypot(x, z);
      if (y > 0.40 && y < hipsY + 0.02 && r > 0.14) {
        const dot = (x * nrm.getX(i) + z * nrm.getZ(i)) / r;
        if (Math.abs(dot) > 0.15) {
          totCnt++;
          if (dot > 0) outCnt++;
        }
      }
    }
    const outPct = totCnt ? (100 * outCnt) / totCnt : 100;
    if (outPct < 60) {
      fail('G1-Normals', `Body skirt outward-facing normals only ${outPct.toFixed(1)}% (<60%) — likely flipped inside-out by recalc_face_normals!`);
    } else {
      if (totCnt) pass(`Body skirt outward normal proxy: ${outPct.toFixed(1)}% (${totCnt} sampled normals)`);
      else warn('G1-Normals', 'No qualifying skirt normals for the radial orientation proxy.');
    }
  }

  // 1b. Check Chin underside normal orientation in HeadHair (catches open-mesh recalc flipping chin inside-out!)
  if (hairMesh?.geometry.getAttribute('normal')) {
    const pos = hairMesh.geometry.getAttribute('position');
    const nrm = hairMesh.geometry.getAttribute('normal');
    let chinTot = 0, chinDown = 0;
    for (let i = 0; i < pos.count; i++) {
      const x = pos.getX(i), y = pos.getY(i), z = pos.getZ(i);
      // In glTF Y-up (+Z forward): chin underside sits just below headPos.y, front (+Z > 0.03), |x| < 0.055
      if (Math.abs(x - headPos.x) < 0.052 && z > headPos.z + 0.035 && y > headPos.y - 0.025 && y < headPos.y + 0.028) {
        const ny = nrm.getY(i);
        if (Math.abs(ny) > 0.25) {
          chinTot++;
          if (ny < 0) chinDown++;
        }
      }
    }
    if (chinTot >= 20) {
      const downPct = (100 * chinDown) / chinTot;
      if (downPct < 60) {
        fail('G1-ChinNormals', `Chin underside normals pointing down: only ${downPct.toFixed(1)}% (${chinDown}/${chinTot}) — likely flipped inside-out (grey chin band)!`);
      } else {
        pass(`Chin underside normals: ${downPct.toFixed(1)}% downward (${chinTot} verts, zero chin flip)`);
      }
    }
  }

  // 1c. Check Accessory attachment gaps against nearest Body/Hair surface (catches floating bows/ribbons!)
  const refPts = [];
  for (const m of [bodyMesh, hairMesh]) {
    if (!m) continue;
    const pos = m.geometry.getAttribute('position');
    const step = Math.max(1, Math.floor(pos.count / 15000));
    for (let i = 0; i < pos.count; i += step) {
      refPts.push(pos.getX(i), pos.getY(i), pos.getZ(i));
    }
  }
  if (!refPts.length && accessoryMeshes.length) warn('G1-Accessory', 'No body/head reference surface for accessory gaps.');
  for (const acc of refPts.length ? accessoryMeshes : []) {
    const pos = acc.mesh.geometry.getAttribute('position');
    const step = Math.max(1, Math.floor(pos.count / 400));
    const minDists = [];
    for (let i = 0; i < pos.count; i += step) {
      const x = pos.getX(i), y = pos.getY(i), z = pos.getZ(i);
      let best = 1e9;
      for (let j = 0; j < refPts.length; j += 3) {
        const d2 = (x - refPts[j]) ** 2 + (y - refPts[j + 1]) ** 2 + (z - refPts[j + 2]) ** 2;
        if (d2 < best) best = d2;
      }
      minDists.push(Math.sqrt(best) * 1000);
    }
    minDists.sort((a, b) => a - b);
    const p10 = minDists[Math.floor(minDists.length * 0.10)] || 0;
    const p90 = minDists[Math.floor(minDists.length * 0.90)] || 0;
    if (p10 > 18 || p90 > 45) {
      warn('G1-Accessory', `${acc.name}: surface gap p10=${p10.toFixed(1)}mm, p90=${p90.toFixed(1)}mm (possible floating accessory/tail)`);
    } else {
      pass(`Accessory ${acc.name}: surface clearance p10=${p10.toFixed(1)}mm, p90=${p90.toFixed(1)}mm (snug)`);
    }
  }
}

// ============================================================================
// GATE 2: SpringBone 4x4 Rest Clearance, Leg Collider Sanity & Skirt Driver Continuity
// ============================================================================
console.log('\n[GATE 2] SpringBone Rest Clearance, Collider Sanity & Skirt Driver Continuity');
{
  const { skirt, hair, errors } = restChains;
  const skirtJoints = [...skirt.values()].flatMap((c) => c.pairs);
  const hairJoints = hair.flatMap((c) => c.pairs);
  console.log(`  SpringBone coverage: ${skirt.size}/8 skirt columns (${skirtJoints.length} joints), ${hair.length} hair chains (${hairJoints.length} joints)`);
  for (const error of errors.skirt) fail('G2-SkirtCoverage', error);
  for (const error of errors.hair) fail('G6-HairCoverage', error);

  const boundColliders = (j) => (j.colliderGroups || []).flatMap((g) => g.colliders || []);
  for (const [kind, joints] of [['skirt', skirtJoints], ['hair', hairJoints]]) {
    const missing = joints.filter((j) => !boundColliders(j).length);
    if (missing.length) fail('G2-ColliderCoverage', `${kind}: ${missing.length}/${joints.length} joints have no bound collider (${missing.map((j) => j.bone.name).join(', ')}).`);
  }
  let restPen = 0, minClearMm = Infinity, measured = 0;
  const tmpP = new THREE.Vector3(), tmpDir = new THREE.Vector3();
  const prepared = new Set();
  for (const j of restVRM.springBoneManager?.joints || []) {
    if (!j.child) continue;
    tmpP.setFromMatrixPosition(j.child.matrixWorld);
    let jointClearMm = Infinity;
    for (const col of new Set(boundColliders(j))) {
      if (!prepared.has(col)) {
        // updateMatrixWorld alone does not refresh the offsets in colliderMatrix.
        col.updateWorldMatrix(true, false);
        prepared.add(col);
      }
      const mm = 1000 * col.shape.calculateCollision(col.colliderMatrix, tmpP, j.settings.hitRadius, tmpDir);
      if (!Number.isFinite(mm)) {
        fail('G2-ColliderCoverage', `${j.bone.name}: non-finite collider clearance.`);
        continue;
      }
      measured++;
      jointClearMm = Math.min(jointClearMm, mm);
    }
    minClearMm = Math.min(minClearMm, jointClearMm);
    if (jointClearMm < -0.5) restPen++;
  }
  if (!measured) fail('G2-ColliderCoverage', 'No joint-collider pairs could be measured at rest.');
  else if (restPen > 0) fail('G2-RestOverlap', `${restPen} SpringBone joints penetrate bound colliders at rest (min=${minClearMm.toFixed(2)}mm across ${measured} pairs).`);
  else pass(`SpringBone rest clearance: 0 measured penetrations (min clearance = ${minClearMm.toFixed(2)}mm across ${measured} pairs)`);

  // Check leg/knee collider radii (catches >9.5cm "beach-ball" knee colliders!)
  const nodes = gltfJson.nodes || [];
  const legBones = new Set(['leftUpperLeg', 'rightUpperLeg', 'leftLowerLeg', 'rightLowerLeg'].map((role) => restVRM.humanoid.getRawBoneNode(role)).filter(Boolean));
  const skirtColliders = new Set(skirtJoints.flatMap(boundColliders));
  const legRadii = [...skirtColliders].filter((col) => legBones.has(col.parent)).map((col) => col.shape.radius);
  const maxLegR = Math.max(...legRadii);
  if (!legRadii.length || legRadii.some((r) => !Number.isFinite(r) || r <= 0)) fail('G2-LegCollider', 'No valid positive-radius leg/knee collider bound to the runtime skirt, or a bound leg collider has an invalid radius.');
  else if (maxLegR > 0.095) fail('G2-LegCollider', `Oversized leg/knee collider radius ${(maxLegR * 100).toFixed(1)}cm (>9.5cm).`);
  else pass(`Leg/knee collider max radius: ${(maxLegR * 100).toFixed(1)}cm (${legRadii.length} bound)`);

  // Check 8-column skirt roll-driver azimuthal continuity (catches 0.94->0.00 seam cliffs!)
  const drvW = {};
  for (const nd of nodes) {
    const rc = nd.extensions?.VRMC_node_constraint?.constraint?.roll;
    if (!rc || !/^Skirt_/i.test(nd.name || '')) continue;
    const m = /^Skirt_([A-Z]+)_(?:\d+_)?Driver/i.exec(nd.name);
    if (m) drvW[m[1]] = (drvW[m[1]] || 0) + rc.weight;
  }
  if (Object.keys(drvW).length) {
    const ring = skirtColumns.map((k) => drvW[k] || 0);
    let maxStep = 0;
    for (let i = 0; i < ring.length; i++) {
      maxStep = Math.max(maxStep, Math.abs(ring[i] - ring[(i + 1) % ring.length]));
    }
    if (maxStep > 0.50) fail('G2-SkirtDriverCliff', `Skirt roll-driver adjacent step ${maxStep.toFixed(2)} (>0.50 causes crouch seam tearing)! Ring=${ring.map((x) => x.toFixed(2)).join(',')}`);
    else pass(`Skirt 8-column roll-driver max step: ${maxStep.toFixed(2)} (smooth ring: ${ring.map((x) => x.toFixed(2)).join(',')})`);
  } else console.log('  Skirt roll drivers: none declared; front hem drape is checked separately.');
}
}

// ============================================================================
// GATES 3, 4, 5, 6: Multi-Motion Simulation (REST, walk, VRMA_01..07)
// ============================================================================
console.log('\n[GATES 3–6] Multi-Motion Clipping, Edge-Stretch Tearing, Crouch Knees & Physics Liveliness');
const motionSpecs = [
  { key: 'REST', name: 'REST (静态初始)', path: null },
  { key: 'walk', name: 'walk (走路)', path: path.join(motionsRoot, 'elyth_base_walk_v1.vrma') },
  { key: 'VRMA_01', name: 'VRMA_01 (全身展示)', path: path.join(motionsRoot, 'motions/VRMA_MotionPack/VRMA_01.vrma') },
  { key: 'VRMA_02', name: 'VRMA_02 (打招呼)', path: path.join(motionsRoot, 'motions/VRMA_MotionPack/VRMA_02.vrma') },
  { key: 'VRMA_03', name: 'VRMA_03 (比耶)', path: path.join(motionsRoot, 'motions/VRMA_MotionPack/VRMA_03.vrma') },
  { key: 'VRMA_04', name: 'VRMA_04 (射击姿势)', path: path.join(motionsRoot, 'motions/VRMA_MotionPack/VRMA_04.vrma') },
  { key: 'VRMA_05', name: 'VRMA_05 (转圈)', path: path.join(motionsRoot, 'motions/VRMA_MotionPack/VRMA_05.vrma') },
  { key: 'VRMA_06', name: 'VRMA_06 (模特摆姿)', path: path.join(motionsRoot, 'motions/VRMA_MotionPack/VRMA_06.vrma') },
  { key: 'VRMA_07', name: 'VRMA_07 (下蹲)', path: path.join(motionsRoot, 'motions/VRMA_MotionPack/VRMA_07.vrma') },
];

for (const m of motionSpecs) {
  if (quick && !quick.includes(m.key.replace('VRMA_', ''))) continue;
  if (m.path) {
    try { await fs.access(m.path); } catch {
      fail('Motion-Coverage', `${m.key}: missing required motion ${m.path}`);
      continue;
    }
  }
  const gltf = await loadVRM(bytes);
  const vrm = gltf.userData.vrm;
  vrm.scene.updateMatrixWorld(true);
  const polish = installDynamicPolish ? installDynamicPolish(vrm) : null;
  const { bodyMesh, hairMesh, bodyPrimitives, hairPrimitives } = findPrimaryMeshes(vrm);
  if (!bodyMesh) {
    fail('Motion-Coverage', `${m.key}: no body mesh`);
    continue;
  }
  const checkHem = ['VRMA_02', 'VRMA_07'].includes(m.key);
  const frontHem = checkHem && (await inspectSpringChains(gltf, hairPrimitives)).skirt.get('F')?.end;
  const knee = checkHem && vrm.humanoid.getRawBoneNode('rightLowerLeg');
  if (checkHem && (!frontHem || !knee)) fail('G5-Coverage', `${m.key}: missing front skirt endpoint or right knee`);

  const bPos = bodyMesh.geometry.getAttribute('position');
  const bIdxAttr = bodyMesh.geometry.getIndex();
  const bSi = bodyMesh.geometry.getAttribute('skinIndex');
  const bSw = bodyMesh.geometry.getAttribute('skinWeight');
  const bBones = bodyMesh.skeleton.bones.map((b) => b.name);
  const hipsY = new THREE.Vector3().setFromMatrixPosition(vrm.humanoid.getRawBoneNode('hips').matrixWorld).y;

  // Prepare Body upper triangles for Gate 3 (4-ray hair-body clipping)
  const activeTriList = [];
  const usedBodyVertSet = new Set();
  const rawTriCount = bIdxAttr ? bIdxAttr.count / 3 : bPos.count / 3;
  for (let t = 0; t < rawTriCount; t++) {
    const i0 = bIdxAttr ? bIdxAttr.getX(t * 3) : t * 3;
    const i1 = bIdxAttr ? bIdxAttr.getX(t * 3 + 1) : t * 3 + 1;
    const i2 = bIdxAttr ? bIdxAttr.getX(t * 3 + 2) : t * 3 + 2;
    if (bPos.getY(i0) < hipsY - 0.16 && bPos.getY(i1) < hipsY - 0.16 && bPos.getY(i2) < hipsY - 0.16) continue;
    activeTriList.push(i0, i1, i2);
    usedBodyVertSet.add(i0); usedBodyVertSet.add(i1); usedBodyVertSet.add(i2);
  }
  const activeTriArr = new Uint32Array(activeTriList);
  const activeTriCount = activeTriArr.length / 3;

  const plans = planEdges(bodyPrimitives, 28000).map(plan => {
    const mesh = bodyPrimitives.find(p => p.id === plan.id).mesh;
    return { ...plan, mesh, world: mesh === bodyMesh ? null : new Float32Array(plan.rest.length) };
  });
  const allBodyCheckVerts = Array.from(new Set([...usedBodyVertSet, ...(plans.find(p => p.mesh === bodyMesh)?.verts ?? [])]));
  const bodyWorld = new Float32Array(bPos.count * 3);
  if (!plans.some(p => p.edges.length)) fail('G4-BodyCoverage', `${m.key}: no body edges to audit.`);

  // Prepare Hair sample verts & edges (if character has dynamic hair)
  let hairSampleIdx = [], hairEdges = [], hairWorld = null;
  if (hairMesh) {
    const hPos = hairMesh.geometry.getAttribute('position');
    const hIdxAttr = hairMesh.geometry.getIndex();
    const hSi = hairMesh.geometry.getAttribute('skinIndex');
    const hSw = hairMesh.geometry.getAttribute('skinWeight');
    const hBones = hairMesh.skeleton.bones.map((b) => b.name);
    const isDyn = hBones.map((bn) => /^Hair_|^FrontLock_/i.test(bn));
    const headY = new THREE.Vector3().setFromMatrixPosition(vrm.humanoid.getRawBoneNode('head').matrixWorld).y;
    const dynHair = [];
    for (let i = 0; i < hPos.count; i++) {
      if (hPos.getY(i) >= headY + 0.04) continue;
      let wDyn = 0;
      for (let k = 0; k < 4; k++) {
        const bi = k === 0 ? hSi.getX(i) : k === 1 ? hSi.getY(i) : k === 2 ? hSi.getZ(i) : hSi.getW(i);
        const w = k === 0 ? hSw.getX(i) : k === 1 ? hSw.getY(i) : k === 2 ? hSw.getZ(i) : hSw.getW(i);
        if (isDyn[bi]) wDyn += w;
      }
      if (wDyn > 0.08) dynHair.push(i);
    }
    const hStep = Math.max(1, Math.floor(dynHair.length / 4000));
    for (let i = 0; i < dynHair.length; i += hStep) hairSampleIdx.push(dynHair[i]);
    const hSet = new Set(hairSampleIdx);
    const hTriCount = hIdxAttr ? hIdxAttr.count / 3 : hPos.count / 3;
    const eStep = Math.max(1, Math.floor(hTriCount / 10000));
    for (let t = 0; t < hTriCount; t += eStep) {
      const a = hIdxAttr ? hIdxAttr.getX(t * 3) : t * 3;
      const b = hIdxAttr ? hIdxAttr.getX(t * 3 + 1) : t * 3 + 1;
      const c = hIdxAttr ? hIdxAttr.getX(t * 3 + 2) : t * 3 + 2;
      if (hPos.getY(a) >= headY + 0.04) continue;
      for (const [u, v] of [[a, b], [b, c], [c, a]]) {
        const r0 = Math.hypot(hPos.getX(u) - hPos.getX(v), hPos.getY(u) - hPos.getY(v), hPos.getZ(u) - hPos.getZ(v));
        if (r0 > 0.002) { hairEdges.push(u, v, r0); hSet.add(u); hSet.add(v); }
      }
    }
    hairSampleIdx = Array.from(hSet);
    hairWorld = new Float32Array(hPos.count * 3);
  }

  // Record hair chain rest quaternions & rest radial spread for Gate 6 (liveliness)
  const hairChains = [];
  vrm.scene.traverse((o) => {
    if (o.isBone && /^(?:Hair_Back_[A-Za-z0-9]+|FrontLock_[LR])_03$/.test(o.name)) {
      const endBone = vrm.scene.getObjectByName(o.name.replace(/_03$/, '_04_CharakitEnd')) || o;
      hairChains.push({ mid: o, end: endBone, restQ: o.quaternion.clone() });
    }
  });
  const restHipsPos = new THREE.Vector3().setFromMatrixPosition(vrm.humanoid.getRawBoneNode('hips').matrixWorld);
  let restMaxR = 0;
  for (const ch of hairChains) {
    const p = new THREE.Vector3().setFromMatrixPosition(ch.end.matrixWorld);
    restMaxR = Math.max(restMaxR, Math.hypot(p.x - restHipsPos.x, p.z - restHipsPos.z));
  }

  let worstClip = 0, worstHairStretch = 1.0, worstSkirtStretch = 1.0, worstSkirtOver4 = 0;
  let maxFlareR = 0, swingSum = 0, swingN = 0, worstBodyEdge = '';
  let crouchInfo = '', clipFrame = null;

  const evalFrame = frameIdx => {
    vrm.scene.updateMatrixWorld(true);
    bodyMesh.skeleton.update();
    skinAllVerts(bodyMesh, bodyWorld, allBodyCheckVerts);

    // Gate 4b: Full-body edge stretch across all material primitives.
    let skOver4 = 0, skMax = 1.0;
    for (const p of plans) {
      if (p.world) {
        p.mesh.skeleton.update();
        skinAllVerts(p.mesh, p.world, p.verts);
      }
      for (let e = 0; e < p.edges.length; e += 3) {
        const [u, v, r0] = p.edges.subarray(e, e + 3);
        const rat = edgeLength(p.world ?? bodyWorld, u, v) / r0;
        if (rat > worstSkirtStretch && rat > skMax) {
          const si = p.mesh.geometry.getAttribute('skinIndex'), sw = p.mesh.geometry.getAttribute('skinWeight');
          const influences = [u, v].map(i => Array.from({ length: 4 }, (_, k) =>
            [p.mesh.skeleton.bones[lane(si, i, k)]?.name, lane(sw, i, k)])
            .filter(([, w]) => w > .001).map(([name, w]) => `${name}:${w.toFixed(2)}`).join('+'));
          worstBodyEdge = `${p.matName} (${p.rest.subarray(u * 3, u * 3 + 3).join(',')}) [${influences.join(' | ')}]`;
        }
        if (rat > skMax) skMax = rat;
        if (rat > 4.0) skOver4++;
      }
    }
    if (skOver4 > worstSkirtOver4) worstSkirtOver4 = skOver4;
    if (skMax > worstSkirtStretch) worstSkirtStretch = skMax;

    // Gate 3 & 4a: Hair clipping + hair edge stretch
    if (hairMesh && hairSampleIdx.length) {
      hairMesh.skeleton.update();
      skinAllVerts(hairMesh, hairWorld, hairSampleIdx);
      const queryInside = buildTriRaycastAccel(bodyWorld, activeTriArr, activeTriCount);
      let clipCnt = 0;
      for (let i = 0; i < hairSampleIdx.length; i++) {
        const vi = hairSampleIdx[i] * 3;
        if (queryInside(hairWorld[vi], hairWorld[vi + 1], hairWorld[vi + 2])) clipCnt++;
      }
      if (clipCnt > worstClip) {
        worstClip = clipCnt;
        clipFrame = frameIdx;
      }

      const ratios = [];
      for (let e = 0; e < hairEdges.length; e += 3) {
        const u = hairEdges[e] * 3, v = hairEdges[e + 1] * 3, r0 = hairEdges[e + 2];
        const r1 = Math.hypot(hairWorld[u] - hairWorld[v], hairWorld[u + 1] - hairWorld[v + 1], hairWorld[u + 2] - hairWorld[v + 2]);
        ratios.push(r1 / r0);
      }
      ratios.sort((a, b) => a - b);
      const p999 = ratios[Math.min(ratios.length - 1, Math.floor(ratios.length * 0.999))] || 1.0;
      if (p999 > worstHairStretch) worstHairStretch = p999;
    }

  };

  if (!m.path) {
    polish?.beforeUpdate(); vrm.update(1 / 60); polish?.afterUpdate();
    evalFrame(0);
  } else {
    const vrma = await loadVRMA(m.path);
    const clip = createVRMAnimationClip(vrma, vrm);
    const mixer = new THREE.AnimationMixer(vrm.scene);
    const action = mixer.clipAction(clip).setLoop(THREE.LoopOnce, 1);
    action.clampWhenFinished = true;
    action.play();
    const clipFrames = Math.ceil(clip.duration * 60);
    if (!Number.isSafeInteger(clipFrames) || clipFrames < 1) throw Error(`${m.key}: invalid clip duration`);
    const totalF = Math.min(stopFrame ?? clipFrames, clipFrames);
    const stride = Math.max(1, Math.floor(totalF / 16));
    let deepest = null, minBelow = Infinity, hemFrame = null;
    for (let f = 0; f <= totalF; f++) {
      polish?.beforeUpdate();
      mixer.update(f ? 1 / 60 : 0);
      vrm.update(f ? 1 / 60 : 0);
      polish?.afterUpdate();
      // Use the bound chain endpoint, not a rig-specific segment number.
      if (frontHem && knee) {
        const k = knee.getWorldPosition(new THREE.Vector3());
        const hem = frontHem.getWorldPosition(new THREE.Vector3());
        const thigh = vrm.humanoid.getRawBoneNode('rightUpperLeg').getWorldPosition(new THREE.Vector3());
        const foot = vrm.humanoid.getRawBoneNode('rightFoot').getWorldPosition(new THREE.Vector3());
        const flex = k.clone().sub(thigh).angleTo(foot.sub(k));
        const below = (k.y - hem.y) * 100, fwd = (hem.z - k.z) * 100;
        if (![flex, below, fwd].every(Number.isFinite)) {
          fail('G5-Coverage', `${m.key}: invalid knee/hem sample at ${f}`);
          break;
        }
        if (below < minBelow) { minBelow = below; hemFrame = f; }
        if (!deepest || flex > deepest.flex) deepest = { f, flex, below, fwd };
      }
      if (f >= 15 && hairChains.length) {
        const hp = new THREE.Vector3().setFromMatrixPosition(vrm.humanoid.getRawBoneNode('hips').matrixWorld);
        for (const ch of hairChains) {
          const pe = new THREE.Vector3().setFromMatrixPosition(ch.end.matrixWorld);
          maxFlareR = Math.max(maxFlareR, Math.hypot(pe.x - hp.x, pe.z - hp.z));
          swingSum += (ch.mid.quaternion.angleTo(ch.restQ) * 180) / Math.PI;
          swingN++;
        }
      }
      if (f % stride === 0 || f === totalF) {
        evalFrame(f);
      }
    }
    if (deepest) {
      crouchInfo = `hemProbe(flexFrame=${deepest.f}, belowKnee=${deepest.below.toFixed(1)}cm, fwd=${deepest.fwd.toFixed(1)}cm, minBelow=${minBelow.toFixed(1)}cm @${hemFrame}; visual check required)`;
    }
  }
  if (clipFrame !== null) console.log(`  ${m.key}: sampled HairClip peak at frame ${clipFrame} (${(clipFrame / 60).toFixed(3)} s)`);
  const avgSwing = swingN ? swingSum / swingN : 0;
  const flareDeltaCm = (maxFlareR - restMaxR) * 100;
  const extra = m.key === 'VRMA_05' ? ` | spinFlare=+${flareDeltaCm.toFixed(1)}cm` :
                m.key === 'walk' ? ` | walkSwing=${avgSwing.toFixed(1)}°` :
                crouchInfo ? ` | ${crouchInfo}` : '';
  console.log(
    `  ${m.name.padEnd(20)} | HairClip=${String(hairSampleIdx.length ? worstClip : 'n/a').padEnd(4)} | HairStr=${hairSampleIdx.length ? `${worstHairStretch.toFixed(2)}x` : 'n/a'} | Body>4x=${String(worstSkirtOver4).padEnd(4)}(max ${worstSkirtStretch.toFixed(1)}x, ${plans.reduce((n, p) => n + p.edges.length / 3, 0)} edges)${extra}`,
  );

  if (m.key === 'REST' && worstClip > 300) fail('G3-RestClip', `Static REST hair-body clipping too high (${worstClip} > 300) — run Gate 3 long-hair drape!`);
  if (worstHairStretch > 9.0) fail('G4-HairSpike', `${m.key} severe hair edge stretching (${worstHairStretch.toFixed(2)}x > 9.0x)!`);
  if (worstSkirtOver4 > 35 || worstSkirtStretch > 15.0) fail('G4-BodyTear', `${m.key} severe full-body tearing (${worstSkirtOver4} sampled edges >4x, max ${worstSkirtStretch.toFixed(1)}x): ${worstBodyEdge}`);
  if (stopFrame === null && m.key === 'VRMA_05' && hairChains.length && flareDeltaCm < 3.0) {
    warn('G6-StiffSpin', `VRMA_05 hair centrifugal flare only +${flareDeltaCm.toFixed(1)}cm (<3.0cm) — hair may feel stiff/over-damped!`);
  }
  if (stopFrame === null && m.key === 'walk' && hairChains.length && avgSwing < 2.5) {
    warn('G6-DeadWalk', `Walk hair mid-swing only ${avgSwing.toFixed(1)}° (<2.5°) — hair may look glued!`);
  }
}

// -----------------------------------------------------------------------------
// GATES 7–8: Shared-Material Unbaked Texels, Face/Neck Skin Match & Neck Hygiene
// -----------------------------------------------------------------------------
if (quick) {
  console.log(`PREVIEW ONLY: ${quick.join(',')}${stopFrame ? ` through frame ${stopFrame}` : ''} | ${issues.length} issues, ${warnings.length} warnings. Not a release audit.`);
  process.exit(issues.length || warnings.length ? 1 : 0);
}
const texAuditPy = path.join(path.dirname(fileURLToPath(import.meta.url)), 'audit_vrm_textures.py');
if (existsSync(texAuditPy)) {
  const pyRes = spawnSync('python', ['-X', 'utf8', texAuditPy, vrmPath], { encoding: 'utf-8' });
  const marker = '__G78_JSON__:';
  const lines = (pyRes.stdout || '').split(/\r?\n/);
  const reports = lines.filter(line => line.startsWith(marker));
  for (const line of lines) if (line.trim() && !line.startsWith(marker)) console.log(line);
  if (pyRes.stderr) console.error(pyRes.stderr);
  try {
    if (pyRes.error) throw pyRes.error;
    if (reports.length !== 1) throw Error('expected exactly one texture audit report');
    const parsed = JSON.parse(reports[0].slice(marker.length));
    for (const entries of [parsed.issues, parsed.warnings]) {
      if (!Array.isArray(entries) || entries.some(s => typeof s !== 'string')) throw Error('invalid texture report');
    }
    if (pyRes.status !== (parsed.issues.length ? 1 : 0)) throw Error(`unexpected exit status ${pyRes.status}`);
    issues.push(...parsed.issues);
    warnings.push(...parsed.warnings);
  } catch (err) {
    issues.push(`[FAIL G7/G8] ${err.message}`);
  }
} else {
  issues.push('[FAIL G7/G8] audit_vrm_textures.py not found');
}

console.log('\n========================================================================');
if (issues.length === 0 && warnings.length === 0) {
  console.log(`ALL 8 AUTOMATED GATES PASSED (${warnings.length} warnings). Ready for X-ray + close-up + full-body browser QA!`);
  process.exit(0);
} else {
  console.log(`AUDIT FAILED: ${issues.length} blocking issue(s), ${warnings.length} warning(s):`);
  for (const s of issues) console.log('  ' + s);
  process.exit(1);
}
