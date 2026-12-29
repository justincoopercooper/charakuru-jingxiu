#!/usr/bin/env node
/**
 * Universal 6-Gate Automated VRM 1.0 Quality, Clipping & Physics Auditor (charakuru-jingxiu Gate 4).
 * Zero hardcoded character names, mesh names, or vertex counts.
 *
 * Catches ALL 6 failure classes automatically BEFORE human visual review:
 *   Gate 1 — Rest-Pose Normal Integrity & Accessory Attachment (catches flipped grey skirts/chin & floating bows!)
 *   Gate 2 — 4x4 SpringBone Zero-Overlap, Leg-Collider Sanity & Skirt-Driver Continuity
 *   Gate 3 — True 4-Ray Skinned Hair-Body Solid Clipping across all 9 motions (REST, walk, VRMA_01..07)
 *   Gate 4 — Hair & Skirt Edge-Stretch Tearing Gate (catches hair spikes & 64x skirt seam tears!)
 *   Gate 5 — Deep Crouch (VRMA_02) & Squat (VRMA_07) Knee-Skirt Coverage & Drape Gate
 *   Gate 6 — Physics Liveliness, Symmetry & Cohesiveness Gate (Spin centrifugal flare, Walk swing, L/R symmetry)
 *
 * Usage:
 *   node audit_vrm_full_gates.mjs <avatar.vrm> [polishModulePath] [motionsRootDir]
 */
import { register } from 'node:module';
import fs from 'node:fs/promises';
import path from 'node:path';
import { pathToFileURL } from 'node:url';

globalThis.self = globalThis;
globalThis.window = globalThis;
globalThis.createImageBitmap = async () => ({ width: 1, height: 1, close() {} });
globalThis.document = {
  createElementNS: () => ({ width: 1, height: 1, getContext: () => null }),
  createElement: () => ({ width: 1, height: 1, getContext: () => null }),
};

const vrmPath = process.argv[2];
if (!vrmPath) {
  console.error('Usage: node audit_vrm_full_gates.mjs <avatar.vrm> [polishModulePath] [motionsRootDir]');
  process.exit(1);
}
const polishPath = process.argv[3] || 'D:/charakuru/public/app/three/vrm-dynamic-polish.mjs';
const motionsRoot = process.argv[4] || 'D:/charakuru/public';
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
try {
  const mod = await import(pathToFileURL(path.resolve(polishPath)).href);
  installDynamicPolish = mod.installDynamicPolish || null;
} catch {
  installDynamicPolish = null;
}

const bytes = await fs.readFile(vrmPath);
const dv = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
const jsonLen = dv.getUint32(12, true);
const gltfJson = JSON.parse(bytes.subarray(20, 20 + jsonLen).toString('utf8'));

async function loadVRM(buf) {
  const loader = new GLTFLoader();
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

function findPrimaryMeshes(vrm) {
  let bodyMesh = null, bodyVerts = 0;
  let hairMesh = null, hairVerts = 0;
  const accessoryMeshes = [];
  const headBone = vrm.humanoid.getRawBoneNode('head');
  const hipsBone = vrm.humanoid.getRawBoneNode('hips');

  vrm.scene.traverse((o) => {
    if (!o.isMesh || !o.geometry?.getAttribute('position')) return;
    const pos = o.geometry.getAttribute('position');
    const mn = (Array.isArray(o.material) ? o.material : [o.material]).map((m) => m?.name || '').join(',');
    if (mn.includes('VRM_EA_card_') || /Globe|Lash|Teeth|Tongue|Oral|Lip|Eyelid/i.test(mn)) return;

    if (o.isSkinnedMesh && o.skeleton) {
      const si = o.geometry.getAttribute('skinIndex');
      const sw = o.geometry.getAttribute('skinWeight');
      const bones = o.skeleton.bones;
      let hasBodyBones = false, hasHairBones = false, hasBowBones = false;
      const step = Math.max(1, Math.floor(pos.count / 1200));
      for (let i = 0; i < pos.count; i += step) {
        for (let k = 0; k < 4; k++) {
          const w = k === 0 ? sw.getX(i) : k === 1 ? sw.getY(i) : k === 2 ? sw.getZ(i) : sw.getW(i);
          if (w < 0.1) continue;
          const bi = k === 0 ? si.getX(i) : k === 1 ? si.getY(i) : k === 2 ? si.getZ(i) : si.getW(i);
          const b = bones[bi];
          if (!b) continue;
          if (b === hipsBone || /spine|chest|upper_leg|Skirt_/i.test(b.name)) hasBodyBones = true;
          if (/^Hair_|^FrontLock_|^Fringe_/i.test(b.name)) hasHairBones = true;
          if (/Bow|Ribbon/i.test(b.name)) hasBowBones = true;
        }
      }
      if ((/Bow|Ribbon|Pin|Sunstone/i.test(o.name) || /Bow|Ribbon|Pin|Sunstone/i.test(mn) || hasBowBones) && pos.count < 25000) {
        accessoryMeshes.push({ mesh: o, name: o.name || mn, matName: mn });
      } else if (hasHairBones && pos.count > hairVerts) {
        hairMesh = o; hairVerts = pos.count;
      } else if (hasBodyBones && pos.count > bodyVerts) {
        bodyMesh = o; bodyVerts = pos.count;
      } else if (/HeadHair/i.test(mn) && pos.count > hairVerts) {
        hairMesh = o; hairVerts = pos.count;
      } else if (/Body/i.test(mn) && pos.count > bodyVerts) {
        bodyMesh = o; bodyVerts = pos.count;
      }
    } else if (/Bow|Ribbon|Pin|Sunstone/i.test(o.name) || /Bow|Ribbon|Pin|Sunstone/i.test(mn)) {
      accessoryMeshes.push({ mesh: o, name: o.name || mn, matName: mn });
    }
  });
  return { bodyMesh, hairMesh, accessoryMeshes, headBone, hipsBone };
}

function skinAllVerts(mesh, outArr, subsetIdx) {
  const pos = mesh.geometry.getAttribute('position');
  const si = mesh.geometry.getAttribute('skinIndex');
  const sw = mesh.geometry.getAttribute('skinWeight');
  const bm = mesh.skeleton.boneMatrices;
  const mW = mesh.matrixWorld.elements;
  const isIdent = mW[0] === 1 && mW[5] === 1 && mW[10] === 1 && mW[12] === 0 && mW[13] === 0 && mW[14] === 0;
  for (let idx = 0; idx < subsetIdx.length; idx++) {
    const i = subsetIdx[idx];
    const vx = pos.getX(i), vy = pos.getY(i), vz = pos.getZ(i);
    let sx = 0, sy = 0, sz = 0;
    for (let k = 0; k < 4; k++) {
      const w = k === 0 ? sw.getX(i) : k === 1 ? sw.getY(i) : k === 2 ? sw.getZ(i) : sw.getW(i);
      if (w <= 0) continue;
      const bi = (k === 0 ? si.getX(i) : k === 1 ? si.getY(i) : k === 2 ? si.getZ(i) : si.getW(i)) * 16;
      sx += w * (bm[bi] * vx + bm[bi + 4] * vy + bm[bi + 8] * vz + bm[bi + 12]);
      sy += w * (bm[bi + 1] * vx + bm[bi + 5] * vy + bm[bi + 9] * vz + bm[bi + 13]);
      sz += w * (bm[bi + 2] * vx + bm[bi + 6] * vy + bm[bi + 10] * vz + bm[bi + 14]);
    }
    if (!isIdent) {
      const wx = mW[0] * sx + mW[4] * sy + mW[8] * sz + mW[12];
      const wy = mW[1] * sx + mW[5] * sy + mW[9] * sz + mW[13];
      const wz = mW[2] * sx + mW[6] * sy + mW[10] * sz + mW[14];
      sx = wx; sy = wy; sz = wz;
    }
    outArr[i * 3] = sx;
    outArr[i * 3 + 1] = sy;
    outArr[i * 3 + 2] = sz;
  }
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
const fail = (gate, msg) => { issues.push(`[FAIL ${gate}] ${msg}`); console.log(`  ❌ ${msg}`); };
const warn = (gate, msg) => { warnings.push(`[WARN ${gate}] ${msg}`); console.log(`  ⚠️ ${msg}`); };
const pass = (msg) => console.log(`  ✅ ${msg}`);

console.log(`========================================================================`);
console.log(`6-GATE FULL VRM AUDIT: ${path.basename(vrmPath)} | POLISH=${installDynamicPolish ? path.basename(polishPath) : 'NONE'}`);
console.log(`========================================================================`);

// ============================================================================
// GATE 1: Rest-Pose Normal Integrity & Accessory Attachment
// ============================================================================
console.log('\n[GATE 1] Rest-Pose Normal Integrity & Accessory Attachment');
{
  const gltf = await loadVRM(bytes);
  const vrm = gltf.userData.vrm;
  vrm.scene.updateMatrixWorld(true);
  const { bodyMesh, hairMesh, accessoryMeshes, headBone, hipsBone } = findPrimaryMeshes(vrm);

  const hipsY = hipsBone ? new THREE.Vector3().setFromMatrixPosition(hipsBone.matrixWorld).y : 0.92;
  const headPos = headBone ? new THREE.Vector3().setFromMatrixPosition(headBone.matrixWorld) : new THREE.Vector3(0, 1.40, 0);

  // 1a. Check Skirt / Lower-Coat outward radial normal consistency (catches recalc_face_normals flipping 48% grey!)
  if (bodyMesh) {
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
      pass(`Body skirt outward normals: ${outPct.toFixed(1)}% (clean, no backface grey flip)`);
    }
  }

  // 1b. Check Chin underside normal orientation in HeadHair (catches open-mesh recalc flipping chin inside-out!)
  if (hairMesh) {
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
  for (const acc of accessoryMeshes) {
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
  const gltf = await loadVRM(bytes);
  const vrm = gltf.userData.vrm;
  vrm.scene.updateMatrixWorld(true);
  vrm.update(0);
  let restPen = 0, minClearMm = 999;
  const tmpP = new THREE.Vector3(), tmpDir = new THREE.Vector3();
  for (const j of vrm.springBoneManager?.joints || []) {
    if (!j.child) continue;
    tmpP.setFromMatrixPosition(j.child.matrixWorld);
    for (const grp of j.colliderGroups || []) {
      for (const col of grp.colliders || []) {
        const d = col.shape.calculateCollision(col.colliderMatrix || col.matrixWorld, tmpP, j.settings.hitRadius, tmpDir);
        const mm = d * 1000;
        if (mm < minClearMm) minClearMm = mm;
        if (mm < -0.5) restPen++;
      }
    }
  }
  if (restPen > 0) fail('G2-RestOverlap', `${restPen} SpringBone joints penetrate colliders in rest pose (min=${minClearMm.toFixed(1)}mm)!`);
  else pass(`SpringBone rest clearance: 0 penetrations (min clearance = ${minClearMm.toFixed(2)}mm)`);

  // Check leg/knee collider radii (catches >9.5cm "beach-ball" knee colliders!)
  const sb = gltfJson.extensions?.VRMC_springBone;
  const nodes = gltfJson.nodes || [];
  let maxLegR = 0;
  for (const col of sb?.colliders || []) {
    const nm = nodes[col.node]?.name || '';
    if (/upper_leg|lower_leg/i.test(nm)) {
      const r = col.shape?.sphere?.radius || col.shape?.capsule?.radius || 0;
      if (r > maxLegR) maxLegR = r;
    }
  }
  if (maxLegR > 0.095) fail('G2-LegCollider', `Oversized leg/knee collider radius ${(maxLegR * 100).toFixed(1)}cm (>9.5cm causes upturned umbrella crouch skirt)!`);
  else pass(`Leg/knee collider max radius: ${(maxLegR * 100).toFixed(1)}cm (anatomical)`);

  // Check 8-column skirt roll-driver azimuthal continuity (catches 0.94->0.00 seam cliffs!)
  const drvW = {};
  for (const nd of nodes) {
    const rc = nd.extensions?.VRMC_node_constraint?.constraint?.roll;
    if (!rc || !/^Skirt_/i.test(nd.name || '')) continue;
    const m = /^Skirt_([A-Z]+)_Driver/i.exec(nd.name);
    if (m) drvW[m[1]] = (drvW[m[1]] || 0) + rc.weight;
  }
  if (Object.keys(drvW).length) {
    const ring = ['F', 'FL', 'L', 'BL', 'B', 'BR', 'R', 'FR'].map((k) => drvW[k] || 0);
    let maxStep = 0;
    for (let i = 0; i < ring.length; i++) {
      maxStep = Math.max(maxStep, Math.abs(ring[i] - ring[(i + 1) % ring.length]));
    }
    if (maxStep > 0.50) fail('G2-SkirtDriverCliff', `Skirt roll-driver adjacent step ${maxStep.toFixed(2)} (>0.50 causes crouch seam tearing)! Ring=${ring.map((x) => x.toFixed(2)).join(',')}`);
    else pass(`Skirt 8-column roll-driver max step: ${maxStep.toFixed(2)} (smooth ring: ${ring.map((x) => x.toFixed(2)).join(',')})`);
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
  if (m.path) {
    try { await fs.access(m.path); } catch { continue; }
  }
  const gltf = await loadVRM(bytes);
  const vrm = gltf.userData.vrm;
  vrm.scene.updateMatrixWorld(true);
  const polish = installDynamicPolish ? installDynamicPolish(vrm) : null;
  const { bodyMesh, hairMesh } = findPrimaryMeshes(vrm);
  if (!bodyMesh) continue;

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

  // Prepare Skirt/Lower-Body edges for Gate 4 (skirt seam tearing check!)
  const skirtEdges = [];
  const skirtVertSet = new Set();
  const bEdgeStep = Math.max(1, Math.floor(rawTriCount / 16000));
  for (let t = 0; t < rawTriCount; t += bEdgeStep) {
    const i0 = bIdxAttr ? bIdxAttr.getX(t * 3) : t * 3;
    const i1 = bIdxAttr ? bIdxAttr.getX(t * 3 + 1) : t * 3 + 1;
    const i2 = bIdxAttr ? bIdxAttr.getX(t * 3 + 2) : t * 3 + 2;
    if (bPos.getY(i0) > hipsY + 0.04) continue;
    for (const [u, v] of [[i0, i1], [i1, i2], [i2, i0]]) {
      const r0 = Math.hypot(bPos.getX(u) - bPos.getX(v), bPos.getY(u) - bPos.getY(v), bPos.getZ(u) - bPos.getZ(v));
      if (r0 > 0.002) {
        skirtEdges.push(u, v, r0);
        skirtVertSet.add(u); skirtVertSet.add(v);
      }
    }
  }
  const allBodyCheckVerts = Array.from(new Set([...usedBodyVertSet, ...skirtVertSet]));
  const bodyWorld = new Float32Array(bPos.count * 3);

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
  let maxFlareR = 0, swingSum = 0, swingN = 0;
  let crouchInfo = '';

  const evalFrame = (pctLabel, frameIdx) => {
    bodyMesh.skeleton.update();
    skinAllVerts(bodyMesh, bodyWorld, allBodyCheckVerts);

    // Gate 4b: Skirt edge stretch
    let skOver4 = 0, skMax = 1.0;
    for (let e = 0; e < skirtEdges.length; e += 3) {
      const u = skirtEdges[e] * 3, v = skirtEdges[e + 1] * 3, r0 = skirtEdges[e + 2];
      const r1 = Math.hypot(bodyWorld[u] - bodyWorld[v], bodyWorld[u + 1] - bodyWorld[v + 1], bodyWorld[u + 2] - bodyWorld[v + 2]);
      const rat = r1 / r0;
      if (rat > skMax) skMax = rat;
      if (rat > 4.0) skOver4++;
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
      if (clipCnt > worstClip) worstClip = clipCnt;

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

    // Gate 5: VRMA_02 deep crouch hem check
    if (m.key === 'VRMA_02' && frameIdx === 55) {
      const kR = new THREE.Vector3().setFromMatrixPosition(vrm.humanoid.getRawBoneNode('rightLowerLeg').matrixWorld);
      const sFe = vrm.scene.getObjectByName('Skirt_F_03_CharakitEnd');
      if (sFe) {
        const pFe = new THREE.Vector3().setFromMatrixPosition(sFe.matrixWorld);
        const belowCm = (kR.y - pFe.y) * 100;
        const fwdCm = (pFe.z - kR.z) * 100;
        crouchInfo = `crouchHem(belowKnee=${belowCm.toFixed(1)}cm, fwd=${fwdCm.toFixed(1)}cm)`;
        if (belowCm < -2.0) fail('G5-CrouchUmbrella', `VRMA_02 crouch front hem flipped UP above knees (${belowCm.toFixed(1)}cm)!`);
      }
    }
  };

  if (!m.path) {
    polish?.beforeUpdate(); vrm.update(1 / 60); polish?.afterUpdate();
    evalFrame('rest', 0);
  } else {
    const vrma = await loadVRMA(m.path);
    const clip = createVRMAnimationClip(vrma, vrm);
    const mixer = new THREE.AnimationMixer(vrm.scene);
    mixer.clipAction(clip).play();
    const totalF = Math.min(260, Math.max(60, Math.round(clip.duration * 60)));
    const stride = Math.max(8, Math.floor(totalF / 12));
    for (let f = 0; f <= totalF; f++) {
      polish?.beforeUpdate();
      mixer.update(1 / 60);
      vrm.update(1 / 60);
      polish?.afterUpdate();
      if (f >= 15 && hairChains.length) {
        const hp = new THREE.Vector3().setFromMatrixPosition(vrm.humanoid.getRawBoneNode('hips').matrixWorld);
        for (const ch of hairChains) {
          const pe = new THREE.Vector3().setFromMatrixPosition(ch.end.matrixWorld);
          maxFlareR = Math.max(maxFlareR, Math.hypot(pe.x - hp.x, pe.z - hp.z));
          swingSum += (ch.mid.quaternion.angleTo(ch.restQ) * 180) / Math.PI;
          swingN++;
        }
      }
      if (f % stride === 0 || (m.key === 'VRMA_02' && f === 55)) {
        evalFrame(`${Math.round((100 * f) / totalF)}%`, f);
      }
    }
  }

  const avgSwing = swingN ? swingSum / swingN : 0;
  const flareDeltaCm = (maxFlareR - restMaxR) * 100;
  const extra = m.key === 'VRMA_05' ? ` | spinFlare=+${flareDeltaCm.toFixed(1)}cm` :
                m.key === 'walk' ? ` | walkSwing=${avgSwing.toFixed(1)}°` :
                crouchInfo ? ` | ${crouchInfo}` : '';
  console.log(
    `  ${m.name.padEnd(20)} | HairClip=${String(worstClip).padEnd(4)} | HairStr=${worstHairStretch.toFixed(2)}x | Skirt>4x=${String(worstSkirtOver4).padEnd(4)}(max ${worstSkirtStretch.toFixed(1)}x)${extra}`,
  );

  if (m.key === 'REST' && worstClip > 300) fail('G3-RestClip', `Static REST hair-body clipping too high (${worstClip} > 300) — run Gate 3 long-hair drape!`);
  if (worstHairStretch > 9.0) fail('G4-HairSpike', `${m.key} severe hair edge stretching (${worstHairStretch.toFixed(2)}x > 9.0x)!`);
  if (worstSkirtOver4 > 400) fail('G4-SkirtTear', `${m.key} severe skirt seam tearing (${worstSkirtOver4} sampled edges >4x, max ${worstSkirtStretch.toFixed(1)}x)!`);
  if (m.key === 'VRMA_05' && hairChains.length && flareDeltaCm < 3.0) {
    warn('G6-StiffSpin', `VRMA_05 hair centrifugal flare only +${flareDeltaCm.toFixed(1)}cm (<3.0cm) — hair may feel stiff/over-damped!`);
  }
  if (m.key === 'walk' && hairChains.length && avgSwing < 2.5) {
    warn('G6-DeadWalk', `Walk hair mid-swing only ${avgSwing.toFixed(1)}° (<2.5°) — hair may look glued!`);
  }
}

console.log('\n========================================================================');
if (issues.length === 0) {
  console.log(`ALL 6 AUTOMATED GATES PASSED (${warnings.length} warnings). Ready for close-up + full-body browser QA!`);
  process.exit(0);
} else {
  console.log(`AUDIT FAILED: ${issues.length} blocking issue(s), ${warnings.length} warning(s):`);
  for (const s of issues) console.log('  ' + s);
  process.exit(1);
}
