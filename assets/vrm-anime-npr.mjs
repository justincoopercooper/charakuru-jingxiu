import * as THREE from 'three';

/**
 * Universal Three.js Refined Anime Illustration NPR Module for VRM 1.0 (@pixiv/three-vrm) — v6.
 * Designed for CLEAN, LUMINOUS, 2D-ILLUSTRATION-GRADE CEL SHADING (zero muddy dark blocks!):
 *
 *  1. High-Key Airy Anime Studio Lighting (porcelain-clean face & cloth, zero harsh half-black split!)
 *     with optional 360° light slider for previewing SDF sweeps.
 *  2. Soft Chromatic Face SDF + Delicate Warm Sakura-Coral SSS Halo + Subtle Under-Eye Cheek Blush.
 *  3. Whisper-Soft Dynamic Screen-Space Bangs Shadow on Forehead (moves live with hair physics).
 *  4. Delicate See-Through Bangs (GreaterDepth overlay for 3D lashes + painted brows occluded by hair).
 *  5. Silky Multi-Band Hair Angel-Ring Sheen + Clean Pastel Chromatic Shadows (never grey/black!).
 *  6. Luminous Anime Jewel Eyes (soft upper-lid depth + glowing lower-iris caustic + pinpoint catchlight).
 *  7. Refined Screen-Space Silhouette Rim Light (delicate luminous edge glow).
 *  8. Real WebGL2 4× MSAA + Selective Highlight Bloom Post-Processing (soft anime airglow on eyes,
 *     hair highlights, gold accessories & rim light — zero external dependencies, full viewport/scissor support!).
 */

const DEPTH_MAT = new THREE.MeshBasicMaterial({
  colorWrite: false,
  side: THREE.DoubleSide,
});

const ANIME_POST_GLSL = /* glsl */ `
float nprLinearizeDepth(float d, vec2 nf) {
  float z = d * 2.0 - 1.0;
  return (2.0 * nf.x * nf.y) / max(nf.y + nf.x - z * (nf.y - nf.x), 1e-4);
}
`;

// Fullscreen triangle vertex shader for WebGL2 MSAA + Selective Highlight Bloom post-processing
const POST_VERT = /* glsl */ `
varying vec2 vUv;
void main() {
  vUv = uv;
  gl_Position = vec4(position.xy, 0.0, 1.0);
}
`;

// Pass 1: Extract bright anime highlights ONLY (eyes, hair sheen, gold trim, rim) with soft knee
const BLOOM_EXTRACT_FRAG = /* glsl */ `
uniform sampler2D tScene;
uniform float uThreshold;
uniform float uKnee;
varying vec2 vUv;
void main() {
  vec4 c = texture2D(tScene, vUv);
  float br = max(c.r, max(c.g, c.b));
  float soft = clamp((br - uThreshold + uKnee) / max(2.0 * uKnee, 1e-4), 0.0, 1.0);
  soft = soft * soft * (3.0 - 2.0 * soft);
  float contrib = max(br - uThreshold, 0.0) + soft * uKnee * 0.45;
  float factor = (br > 1e-4) ? (contrib / br) : 0.0;
  gl_FragColor = vec4(c.rgb * factor * c.a, 1.0);
}
`;

// Pass 2 & 3: Separable 9-tap Gaussian blur for silky-smooth anime airglow
const BLOOM_BLUR_FRAG = /* glsl */ `
uniform sampler2D tInput;
uniform vec2 uDir;
varying vec2 vUv;
void main() {
  vec3 acc = texture2D(tInput, vUv).rgb * 0.227027;
  acc += (texture2D(tInput, vUv + uDir * 1.384615).rgb + texture2D(tInput, vUv - uDir * 1.384615).rgb) * 0.316216;
  acc += (texture2D(tInput, vUv + uDir * 3.230769).rgb + texture2D(tInput, vUv - uDir * 3.230769).rgb) * 0.070270;
  gl_FragColor = vec4(acc, 1.0);
}
`;

// Pass 4: Final anime composite (FidelityFX CAS razor sharpening + selective silk bloom + gentle GT vibrance)
const BLOOM_COMPOSITE_FRAG = /* glsl */ `
uniform sampler2D tScene;
uniform sampler2D tBloom;
uniform vec2 uTexelSize;
uniform float uBloomStrength;
uniform float uCasSharpness;
varying vec2 vUv;

float gtTone(float x) {
  const float P = 1.12;
  const float a = 1.02;
  const float m = 0.24;
  const float l = 0.48;
  const float c = 1.03;
  float l0 = ((P - m) * l) / a;
  float S0 = m + l0;
  float S1 = m + a * l0;
  float C2 = (a * P) / (P - S1);
  float CP = -C2 / P;
  float w0 = 1.0 - smoothstep(0.0, m, x);
  float w2 = step(m + l0, x);
  float w1 = 1.0 - w0 - w2;
  float T = m * pow(max(x / m, 0.0), c);
  float L = m + a * (x - m);
  float S = P - (P - S1) * exp(CP * (x - S0));
  return T * w0 + L * w1 + S * w2;
}

// Anti-Aliasing Safe CAS + Subtle FXAA Edge Guard (razor-clear textures with ZERO stair-step jaggies!)
vec3 casSample(sampler2D tex, vec2 uv, vec2 ts, float sharpness) {
  vec3 c = texture2D(tex, uv).rgb;
  vec3 n = texture2D(tex, uv + vec2(0.0, ts.y)).rgb;
  vec3 s = texture2D(tex, uv - vec2(0.0, ts.y)).rgb;
  vec3 e = texture2D(tex, uv + vec2(ts.x, 0.0)).rgb;
  vec3 w = texture2D(tex, uv - vec2(ts.x, 0.0)).rgb;
  vec3 nw = texture2D(tex, uv + vec2(-ts.x, ts.y)).rgb;
  vec3 ne = texture2D(tex, uv + vec2(ts.x, ts.y)).rgb;
  vec3 sw = texture2D(tex, uv + vec2(-ts.x, -ts.y)).rgb;
  vec3 se = texture2D(tex, uv + vec2(ts.x, -ts.y)).rgb;

  // Lightweight directional FXAA pass ONLY along high-contrast diagonal silhouettes/lace/gold trim
  const vec3 LUMA = vec3(0.299, 0.587, 0.114);
  float lC = dot(c, LUMA);
  float lNW = dot(nw, LUMA), lNE = dot(ne, LUMA), lSW = dot(sw, LUMA), lSE = dot(se, LUMA);
  float lMin = min(lC, min(min(lNW, lNE), min(lSW, lSE)));
  float lMax = max(lC, max(max(lNW, lNE), max(lSW, lSE)));
  float contrast = lMax - lMin;

  vec3 aaCol = c;
  if (contrast > 0.08) {
    vec2 dir;
    dir.x = -((lNW + lNE) - (lSW + lSE));
    dir.y =  ((lNW + lSW) - (lNE + lSE));
    float dirReduce = max((lNW + lNE + lSW + lSE) * 0.03125, 0.0078125);
    float rcpDirMin = 1.0 / (min(abs(dir.x), abs(dir.y)) + dirReduce);
    dir = clamp(dir * rcpDirMin, vec2(-4.0), vec2(4.0)) * ts;
    vec3 rgbA = 0.5 * (
      texture2D(tex, uv + dir * (1.0 / 3.0 - 0.5)).rgb +
      texture2D(tex, uv + dir * (2.0 / 3.0 - 0.5)).rgb
    );
    vec3 rgbB = rgbA * 0.5 + 0.25 * (
      texture2D(tex, uv + dir * -0.5).rgb +
      texture2D(tex, uv + dir * 0.5).rgb
    );
    float lB = dot(rgbB, LUMA);
    aaCol = (lB < lMin || lB > lMax) ? rgbA : rgbB;
  }

  if (sharpness <= 0.001) return aaCol;
  // Guard: gently sharpen interior hair/face/fabric details, NEVER re-sharpen high-contrast silhouette edges!
  float edgeGuard = 1.0 - smoothstep(0.14, 0.38, contrast);
  float effSharp = sharpness * edgeGuard;
  if (effSharp <= 0.001) return aaCol;

  vec3 mn = min(aaCol, min(min(n, s), min(e, w)));
  vec3 mx = max(aaCol, max(max(n, s), max(e, w)));
  vec3 amp = clamp(min(mn, 1.0 - mx) / max(mx, vec3(1e-4)), 0.0, 1.0);
  amp = sqrt(amp);
  float peak = -1.0 / mix(8.5, 5.5, effSharp);
  vec3 wt = amp * peak;
  return clamp((aaCol + (n + s + e + w) * wt) / max(1.0 + 4.0 * wt, vec3(1e-4)), 0.0, 4.0);
}

void main() {
  vec4 base = texture2D(tScene, vUv);
  vec3 sharp = casSample(tScene, vUv, uTexelSize, uCasSharpness);
  vec3 bloom = texture2D(tBloom, vUv).rgb * uBloomStrength;
  vec3 col = sharp + bloom * (1.0 - sharp * 0.38);
  col = vec3(gtTone(col.r), gtTone(col.g), gtTone(col.b));
  float luma = dot(col, vec3(0.2126, 0.7152, 0.0722));
  col = mix(vec3(luma), col, 1.09);
  gl_FragColor = vec4(clamp(col, 0.0, 1.0), base.a);
  #include <colorspace_fragment>
}
`;

function classifyMaterial(mat, meshName = '', sdfHintName = '') {
  const name = `${mat?.name || ''} ${meshName || ''}`.toLowerCase();
  if (name.includes('ea_card')) return 'card';
  if (name.includes('lash') || name.includes('eyelid')) return 'lash';
  if (name.includes('globe') || name.includes('iris') || name.includes('cornea') || name.includes('eye')) return 'eye';
  if (name.includes('tongue') || name.includes('teeth') || name.includes('oral') || name.includes('lip')) return 'mouth';
  if (sdfHintName && mat?.name === sdfHintName) return 'face';
  if (name.includes('face')) return 'face';
  if (name.includes('hair') && !name.includes('bow')) return 'hair';
  if (name.includes('bow') || name.includes('sunstone') || name.includes('clip') || name.includes('ribbon') || name.includes('gold')) return 'acc';
  return 'body';
}

async function loadEmbeddedImage(gltf, imageIndex, useMipmaps = false) {
  if (imageIndex == null) return null;
  try {
    const imgDef = gltf.parser.json.images?.[imageIndex];
    if (!imgDef || imgDef.bufferView == null) return null;
    const rawBuf = await gltf.parser.getDependency('bufferView', imgDef.bufferView);
    const blob = new Blob([rawBuf], { type: imgDef.mimeType || 'image/png' });
    const bitmap = await createImageBitmap(blob);
    const tex = new THREE.Texture(bitmap);
    tex.colorSpace = THREE.NoColorSpace;
    tex.flipY = false;
    tex.wrapS = THREE.ClampToEdgeWrapping;
    tex.wrapT = THREE.ClampToEdgeWrapping;
    tex.minFilter = useMipmaps ? THREE.LinearMipmapLinearFilter : THREE.LinearFilter;
    tex.magFilter = THREE.LinearFilter;
    tex.generateMipmaps = useMipmaps;
    tex.needsUpdate = true;
    return tex;
  } catch (err) {
    console.warn('[AnimeNPR] Failed to load embedded image', imageIndex, err);
    return null;
  }
}

async function loadEmbeddedFaceSdf(gltf) {
  const meta = gltf?.parser?.json?.extras?.animeFaceSdf;
  if (!meta || meta.imageIndex == null) return null;
  const tex = await loadEmbeddedImage(gltf, meta.imageIndex, false);
  return tex ? { tex, meta } : null;
}

async function loadEmbeddedNprMasks(gltf) {
  const meta = gltf?.parser?.json?.extras?.animeNprMasks;
  if (!meta) return { bodyMaskTex: null, hairMaskTex: null };
  const [bodyMaskTex, hairMaskTex] = await Promise.all([
    loadEmbeddedImage(gltf, meta.bodyMaskImageIndex, true),
    loadEmbeddedImage(gltf, meta.hairMaskImageIndex, true),
  ]);
  return { bodyMaskTex, hairMaskTex };
}

function calibrateHeadLocalAxes(vrm, headBone) {
  const fallback = {
    localFwd: new THREE.Vector3(0, 0, 1),
    localRight: new THREE.Vector3(1, 0, 0),
    localUp: new THREE.Vector3(0, 1, 0),
  };
  if (!headBone) return fallback;

  vrm.scene.updateMatrixWorld(true);
  const headPos = new THREE.Vector3();
  const headQuat = new THREE.Quaternion();
  headBone.getWorldPosition(headPos);
  headBone.getWorldQuaternion(headQuat);
  const invHeadQuat = headQuat.clone().invert();

  const leftEye = vrm.humanoid?.getRawBoneNode('leftEye');
  const rightEye = vrm.humanoid?.getRawBoneNode('rightEye');

  let worldFwd = new THREE.Vector3(0, 0, 1);
  let worldUp = new THREE.Vector3(0, 1, 0);
  let worldViewerRight = new THREE.Vector3(1, 0, 0);

  if (leftEye && rightEye) {
    const lPos = new THREE.Vector3();
    const rPos = new THREE.Vector3();
    leftEye.getWorldPosition(lPos);
    rightEye.getWorldPosition(rPos);
    const eyeMid = lPos.clone().add(rPos).multiplyScalar(0.5);
    const toEyes = eyeMid.sub(headPos);
    toEyes.y = 0;
    if (toEyes.lengthSq() > 1e-6) worldFwd.copy(toEyes).normalize();
    const toCharLeft = lPos.clone().sub(rPos);
    toCharLeft.y = 0;
    if (toCharLeft.lengthSq() > 1e-6) worldViewerRight.copy(toCharLeft).normalize();
    else worldViewerRight.crossVectors(worldUp, worldFwd).normalize();
    worldUp.crossVectors(worldFwd, worldViewerRight).normalize();
    if (worldUp.y < 0) {
      worldUp.negate();
      worldViewerRight.negate();
    }
  } else {
    worldViewerRight.crossVectors(worldUp, worldFwd).normalize();
  }

  return {
    localFwd: worldFwd.clone().applyQuaternion(invHeadQuat).normalize(),
    localRight: worldViewerRight.clone().applyQuaternion(invHeadQuat).normalize(),
    localUp: worldUp.clone().applyQuaternion(invHeadQuat).normalize(),
  };
}

function detectSoftwareRenderer(renderer) {
  try {
    const gl = renderer.getContext();
    const dbg = gl.getExtension('WEBGL_debug_renderer_info');
    const name = dbg ? String(gl.getParameter(dbg.UNMASKED_RENDERER_WEBGL) || '') : String(gl.getParameter(gl.RENDERER) || '');
    const isSoftware = /warp|swiftshader|llvmpipe|software|basic render/i.test(name);
    return { isSoftware, name };
  } catch {
    return { isSoftware: false, name: '' };
  }
}

function mountStudioControlPill(controller, initialEnabled, initialYaw, initialStudioBg, initialBloom, hasSdf, swInfo) {
  const ID = 'charakuru-anime-npr-pill';
  document.getElementById(ID)?.remove();

  const el = document.createElement('div');
  el.id = ID;
  el.style.cssText = [
    'position:fixed',
    'left:50%',
    'bottom:68px',
    'transform:translateX(-50%)',
    'z-index:40',
    'display:flex',
    'align-items:center',
    'gap:6px',
    'padding:5px 10px',
    'border-radius:999px',
    'background:rgba(255,255,255,0.93)',
    'backdrop-filter:blur(10px)',
    'box-shadow:0 4px 18px rgba(24,30,54,0.16)',
    'border:1px solid rgba(110,125,180,0.28)',
    'font:600 12px/1.2 "Segoe UI",system-ui,sans-serif',
    'color:#1f2740',
    'user-select:none',
  ].join(';');

  const btnStyle = (active) =>
    `border:0;outline:none;border-radius:999px;padding:4px 9px;cursor:pointer;font:600 12px/1.2 "Segoe UI",system-ui,sans-serif;transition:all .15s;` +
    (active
      ? 'background:linear-gradient(135deg,#526ef0,#7a56e8) !important;color:#ffffff !important;'
      : 'background:#e5e9f4 !important;color:#1f2740 !important;');

  el.innerHTML = `
    <button type="button" data-npr-toggle style="${btnStyle(initialEnabled)}">✨ 精致三渲二: ${initialEnabled ? '开' : '关'}</button>
    <button type="button" data-npr-bloom style="${btnStyle(initialBloom)}">💫 柔光</button>
    <button type="button" data-npr-bg style="${btnStyle(initialStudioBg)}">🎨 灰底</button>
    <span style="opacity:.35;font-size:11px">|</span>
    <label style="display:flex;align-items:center;gap:4px;cursor:pointer">
      <span>光向</span>
      <input type="range" data-npr-yaw min="-100" max="100" step="1" value="${initialYaw}" style="width:68px;accent-color:#5a6ee8;cursor:pointer" />
      <span data-npr-yaw-val style="min-width:30px;text-align:right;font-variant-numeric:tabular-nums">${initialYaw}°</span>
    </label>
    <button type="button" data-npr-preset="14" style="${btnStyle(false)}">清透正光</button>
    <button type="button" data-npr-preset="52" style="${btnStyle(false)}">柔和侧光</button>
    <span style="font-size:10px;opacity:.68;padding:0 2px">${hasSdf ? 'SDF✓' : 'MToon'}</span>
    <span data-npr-perf style="display:${swInfo?.isSoftware ? 'inline' : 'none'};font-size:11px;padding:2px 7px;border-radius:999px;background:#fff1e0;color:#b45309;border:1px solid #f59e0b;cursor:help" title="当前浏览器未开启硬件加速（纯CPU软渲染），已自动切换极速流畅模式。开启硬件加速可解锁完整柔光画质。">⚡ 极速(软渲染)</span>
  `;

  const toggleBtn = el.querySelector('[data-npr-toggle]');
  const bloomBtn = el.querySelector('[data-npr-bloom]');
  const bgBtn = el.querySelector('[data-npr-bg]');
  const yawInput = el.querySelector('[data-npr-yaw]');
  const yawVal = el.querySelector('[data-npr-yaw-val]');
  const perfBadge = el.querySelector('[data-npr-perf]');

  const syncUI = () => {
    const on = controller.enabled;
    toggleBtn.textContent = `✨ 精致三渲二: ${on ? '开' : '关'}`;
    toggleBtn.style.cssText = btnStyle(on);
    bloomBtn.style.cssText = btnStyle(on && controller.bloom);
    bgBtn.style.cssText = btnStyle(controller.studioBg);
    yawInput.value = String(controller.lightYaw);
    yawVal.textContent = `${controller.lightYaw}°`;
    if (perfBadge) {
      if (swInfo?.isSoftware) {
        perfBadge.style.display = 'inline';
        perfBadge.textContent = '⚡ 极速(软渲染)';
      } else if (controller.autoFast) {
        perfBadge.style.display = 'inline';
        perfBadge.textContent = '⚡ 自动流畅';
        perfBadge.title = '检测到当前设备帧率偏低，已自动切换流畅直出模式（点击「柔光」可随时切回高画质）。';
      } else {
        perfBadge.style.display = 'none';
      }
    }
  };

  toggleBtn.addEventListener('click', () => {
    controller.setEnabled(!controller.enabled);
    toggleBtn.blur();
    syncUI();
  });
  bloomBtn.addEventListener('click', () => {
    if (!controller.enabled) controller.setEnabled(true);
    controller.setBloom(!controller.bloom);
    bloomBtn.blur();
    syncUI();
  });
  bgBtn.addEventListener('click', () => {
    controller.setStudioBg(!controller.studioBg);
    bgBtn.blur();
    syncUI();
  });
  yawInput.addEventListener('input', () => {
    if (!controller.enabled) controller.setEnabled(true);
    controller.setLightYaw(Number(yawInput.value));
    syncUI();
  });
  el.querySelectorAll('[data-npr-preset]').forEach((b) => {
    b.addEventListener('click', () => {
      if (!controller.enabled) controller.setEnabled(true);
      controller.setLightYaw(Number(b.dataset.nprPreset));
      b.blur();
      syncUI();
    });
  });

  document.body.appendChild(el);
  return { el, syncUI };
}

export async function installAnimeNPR(gltf, vrm, stage) {
  if (!vrm?.scene || !stage?.renderer || !stage?.scene) return null;

  const swInfo = detectSoftwareRenderer(stage.renderer);
  const origPixelRatio = stage.renderer.getPixelRatio();
  // Keep native crisp pixelRatio by default (never silently blur the user's screen!).
  const urlParams = new URLSearchParams(location.search);
  let enabled = urlParams.get('npr') !== '0';
  let bloomOn = urlParams.has('bloom') ? urlParams.get('bloom') !== '0' : !swInfo.isSoftware;
  let hairDepthOn = !swInfo.isSoftware;
  let heavyCloneOn = !swInfo.isSoftware;
  let autoFast = false;
  let userPinnedBloom = urlParams.has('bloom');
  let studioBg = urlParams.get('bg') === 'dark';
  // DEFAULT 14°: Clean, airy, porcelain-bright anime front key light (like WuWa showcase — ZERO half-black/half-white face!)
  let lightYawDeg = Number.isFinite(Number(urlParams.get('yaw'))) && urlParams.has('yaw')
    ? Number(urlParams.get('yaw'))
    : 14;

  const [sdfInfo, nprMasks] = await Promise.all([
    loadEmbeddedFaceSdf(gltf),
    loadEmbeddedNprMasks(gltf),
  ]);
  const sdfHintName = sdfInfo?.meta?.faceMaterialName || '';

  const dirLight = stage.scene.children.find((o) => o.isDirectionalLight) || null;
  const hemiLight = stage.scene.children.find((o) => o.isHemisphereLight) || null;
  const origLights = {
    dirPos: dirLight ? dirLight.position.clone() : new THREE.Vector3(1.5, 3, 2.5),
    dirColor: dirLight ? dirLight.color.clone() : new THREE.Color(0xffffff),
    dirInt: dirLight ? dirLight.intensity : 2.2,
    hemiSky: hemiLight ? hemiLight.color.clone() : new THREE.Color(0xffffff),
    hemiGround: hemiLight ? hemiLight.groundColor.clone() : new THREE.Color(0xe3e6f3),
    hemiInt: hemiLight ? hemiLight.intensity : 2.2,
  };
  const origSceneBg = stage.scene.background;
  const studioColor = new THREE.Color(0x545b6a); // Soft slate-blue anime showcase backdrop

  const applyLighting = () => {
    if (!dirLight || !hemiLight) return;
    if (enabled) {
      // HIGH-KEY LUMINOUS ANIME LIGHTING:
      // Balanced 58/42 key/fill ratio so face, silver hair & white coat stay porcelain-bright & clean
      // with ZERO muddy grey patches or harsh half-black splits!
      const rad = THREE.MathUtils.degToRad(lightYawDeg);
      const radius = 3.2;
      dirLight.position.set(Math.sin(rad) * radius, 2.35, Math.cos(rad) * radius);
      dirLight.color.setHex(0xfffdf9);
      dirLight.intensity = 2.30;
      hemiLight.color.setHex(0xf8faff);
      hemiLight.groundColor.setHex(0xdde4f6);
      hemiLight.intensity = 1.68;
    } else {
      dirLight.position.copy(origLights.dirPos);
      dirLight.color.copy(origLights.dirColor);
      dirLight.intensity = origLights.dirInt;
      hemiLight.color.copy(origLights.hemiSky);
      hemiLight.groundColor.copy(origLights.hemiGround);
      hemiLight.intensity = origLights.hemiInt;
    }
    stage.scene.background = studioBg ? studioColor : origSceneBg;
  };
  applyLighting();

  const headBone = vrm.humanoid?.getRawBoneNode('head') || null;
  const headAxes = calibrateHeadLocalAxes(vrm, headBone);

  const uniforms = {
    uNprEnabled: { value: enabled ? 1.0 : 0.0 },
    uHasFaceSdf: { value: sdfInfo ? 1.0 : 0.0 },
    uFaceSdfMap: { value: sdfInfo ? sdfInfo.tex : null },
    uHasBodyMask: { value: nprMasks.bodyMaskTex ? 1.0 : 0.0 },
    uBodyMaskMap: { value: nprMasks.bodyMaskTex },
    uHasHairMask: { value: nprMasks.hairMaskTex ? 1.0 : 0.0 },
    uHairMaskMap: { value: nprMasks.hairMaskTex },
    uHeadForwardW: { value: new THREE.Vector3(0, 0, 1) },
    uHeadRightW: { value: new THREE.Vector3(1, 0, 0) },
    uHeadUpW: { value: new THREE.Vector3(0, 1, 0) },
    uKeyLightDirW: { value: new THREE.Vector3(0.25, 0.5, 0.82).normalize() },
    uKeyLightDirV: { value: new THREE.Vector3(0.25, 0.5, 0.82).normalize() },
    uNprViewport: { value: new THREE.Vector4(0, 0, 1, 1) },
    uNprCamNF: { value: new THREE.Vector2(0.02, 100.0) },
    uHairDepthTex: { value: null },
    uDepthEnabled: { value: hairDepthOn ? 1.0 : 0.0 },
    uHairShadowStrength: { value: 0.58 },
    uHairShadowPx: { value: 8.5 },
  };

  // Single lightweight 1/3-res hair-only depth target for forehead bangs shadow (removed redundant 287k-tri charDepthRT!)
  const hairDepthRT = new THREE.WebGLRenderTarget(1, 1, {
    depthBuffer: true,
    stencilBuffer: false,
    minFilter: THREE.NearestFilter,
    magFilter: THREE.NearestFilter,
  });
  hairDepthRT.depthTexture = new THREE.DepthTexture(1, 1);
  hairDepthRT.depthTexture.type = THREE.UnsignedIntType;
  uniforms.uHairDepthTex.value = hairDepthRT.depthTexture;

  // Full 4x MSAA Scene RT + 1/4-Res 2-Pass Selective Highlight Bloom + FXAA-Guarded CAS (razor-smooth zero jaggies!)
  const isWebGL2 = stage.renderer.capabilities.isWebGL2;
  const maxSamples = isWebGL2 ? Math.min(4, stage.renderer.capabilities.maxSamples || 4) : 0;
  const sceneRT = new THREE.WebGLRenderTarget(1, 1, {
    type: THREE.HalfFloatType,
    minFilter: THREE.LinearFilter,
    magFilter: THREE.LinearFilter,
    depthBuffer: true,
    samples: maxSamples,
  });
  const bloomRT_A = new THREE.WebGLRenderTarget(1, 1, {
    type: THREE.HalfFloatType,
    minFilter: THREE.LinearFilter,
    magFilter: THREE.LinearFilter,
    depthBuffer: false,
  });
  const bloomRT_B = new THREE.WebGLRenderTarget(1, 1, {
    type: THREE.HalfFloatType,
    minFilter: THREE.LinearFilter,
    magFilter: THREE.LinearFilter,
    depthBuffer: false,
  });

  const postCam = new THREE.OrthographicCamera(-1, 1, 1, -1, 0, 1);
  const quadGeo = new THREE.PlaneGeometry(2, 2);
  const extractMat = new THREE.ShaderMaterial({
    vertexShader: POST_VERT,
    fragmentShader: BLOOM_EXTRACT_FRAG,
    uniforms: {
      tScene: { value: sceneRT.texture },
      uThreshold: { value: 0.80 },
      uKnee: { value: 0.18 },
    },
    depthTest: false,
    depthWrite: false,
  });
  const blurMat = new THREE.ShaderMaterial({
    vertexShader: POST_VERT,
    fragmentShader: BLOOM_BLUR_FRAG,
    uniforms: {
      tInput: { value: null },
      uDir: { value: new THREE.Vector2(1, 0) },
    },
    depthTest: false,
    depthWrite: false,
  });
  const compMat = new THREE.ShaderMaterial({
    vertexShader: POST_VERT,
    fragmentShader: BLOOM_COMPOSITE_FRAG,
    uniforms: {
      tScene: { value: sceneRT.texture },
      tBloom: { value: bloomRT_A.texture },
      uTexelSize: { value: new THREE.Vector2(1 / 1280, 1 / 800) },
      uBloomStrength: { value: 0.28 },
      uCasSharpness: { value: 0.34 },
    },
    transparent: true,
    depthTest: false,
    depthWrite: false,
  });
  const postQuad = new THREE.Mesh(quadGeo, extractMat);
  const postScene = new THREE.Scene();
  postScene.add(postQuad);

  const ensureDepthRTSize = (rt, w, h) => {
    if (rt.width === w && rt.height === h) return false;
    rt.depthTexture.dispose();
    rt.depthTexture = new THREE.DepthTexture(w, h);
    rt.depthTexture.type = THREE.UnsignedIntType;
    rt.setSize(w, h);
    return true;
  };
  const ensureColorRTSize = (rt, w, h) => {
    if (rt.width !== w || rt.height !== h) rt.setSize(w, h);
  };

  const allCharMeshes = [];
  const hairMeshes = [];
  const patchedMats = new Set();
  const seeThroughPairs = [];

  const meshesToVisit = [];
  vrm.scene.traverse((o) => {
    if (o.isMesh) meshesToVisit.push(o);
  });

  for (const mesh of meshesToVisit) {
    const matList = Array.isArray(mesh.material) ? mesh.material : [mesh.material];
    const roles = matList.map((m) => classifyMaterial(m, mesh.name, sdfHintName));
    if (roles.every((r) => r === 'card')) continue;
    if (matList.every((m) => m?.isOutline)) continue;

    allCharMeshes.push(mesh);
    if (roles.some((r) => r === 'hair')) hairMeshes.push(mesh);

    // Delicate See-Through Bangs (GreaterDepth: ONLY renders pixels occluded by bangs!)
    if (roles.some((r) => r === 'lash')) {
      const overlayMats = matList.map((srcMat, idx) => {
        if (roles[idx] !== 'lash') return new THREE.MeshBasicMaterial({ visible: false });
        return new THREE.MeshBasicMaterial({
          map: srcMat.map || null,
          color: new THREE.Color(0x3a2636),
          transparent: true,
          opacity: 0.42,
          alphaTest: 0.12,
          depthTest: true,
          depthFunc: THREE.GreaterDepth,
          depthWrite: false,
          side: THREE.DoubleSide,
          toneMapped: false,
        });
      });
      const clone = mesh.isSkinnedMesh
        ? new THREE.SkinnedMesh(mesh.geometry, Array.isArray(mesh.material) ? overlayMats : overlayMats[0])
        : new THREE.Mesh(mesh.geometry, Array.isArray(mesh.material) ? overlayMats : overlayMats[0]);
      if (mesh.isSkinnedMesh && mesh.skeleton) clone.bind(mesh.skeleton, mesh.bindMatrix);
      clone.frustumCulled = false;
      clone.renderOrder = 60;
      clone.userData.isNprOverlay = true;
      clone.visible = enabled;
      mesh.parent?.add(clone);
      seeThroughPairs.push({ src: mesh, clone, heavy: false });
    } else if (roles.some((r) => r === 'face')) {
      const overlayMats = matList.map((srcMat, idx) => {
        if (roles[idx] !== 'face' || !srcMat?.map) return new THREE.MeshBasicMaterial({ visible: false });
        const m = new THREE.MeshBasicMaterial({
          map: srcMat.map,
          transparent: true,
          opacity: 0.46,
          depthTest: true,
          depthFunc: THREE.GreaterDepth,
          depthWrite: false,
          side: THREE.FrontSide,
          toneMapped: false,
        });
        m.onBeforeCompile = (shader) => {
          shader.fragmentShader = shader.fragmentShader.replace(
            '#include <map_fragment>',
            `#include <map_fragment>
             float browBand = step(0.53, vMapUv.y) * step(vMapUv.y, 0.78) * step(0.16, vMapUv.x) * step(vMapUv.x, 0.84);
             float luma = dot(diffuseColor.rgb, vec3(0.299, 0.587, 0.114));
             float strokeMask = smoothstep(0.68, 0.36, luma) * browBand;
             if (strokeMask < 0.08) discard;
             diffuseColor.a *= strokeMask;
            `
          );
        };
        m.customProgramCacheKey = () => 'animeNPR_browSeeThrough_v6';
        return m;
      });
      const clone = mesh.isSkinnedMesh
        ? new THREE.SkinnedMesh(mesh.geometry, Array.isArray(mesh.material) ? overlayMats : overlayMats[0])
        : new THREE.Mesh(mesh.geometry, Array.isArray(mesh.material) ? overlayMats : overlayMats[0]);
      if (mesh.isSkinnedMesh && mesh.skeleton) clone.bind(mesh.skeleton, mesh.bindMatrix);
      clone.frustumCulled = false;
      clone.renderOrder = 61;
      clone.userData.isNprOverlay = true;
      clone.visible = enabled && heavyCloneOn;
      mesh.parent?.add(clone);
      seeThroughPairs.push({ src: mesh, clone, heavy: true });
    }

    for (let i = 0; i < matList.length; i++) {
      const mat = matList[i];
      const role = roles[i];
      if (!mat || patchedMats.has(mat) || !mat.isMToonMaterial || mat.isOutline) continue;
      if (role === 'card' || role === 'mouth' || role === 'lash') continue;
      patchedMats.add(mat);

      const prevCompile = mat.onBeforeCompile;
      const prevKey = mat.customProgramCacheKey;

      mat.onBeforeCompile = (shader, renderer) => {
        if (prevCompile) prevCompile.call(mat, shader, renderer);
        Object.assign(shader.uniforms, uniforms);

        if (role === 'hair') {
          shader.vertexShader = shader.vertexShader
            .replace('varying vec3 vViewPosition;', 'varying vec3 vViewPosition;\nvarying vec3 vNprLocalPos;')
            .replace('#include <begin_vertex>', '#include <begin_vertex>\nvNprLocalPos = position;');
        }

        shader.fragmentShader = shader.fragmentShader.replace(
          'varying vec3 vViewPosition;',
          `varying vec3 vViewPosition;
           ${role === 'hair' ? 'varying vec3 vNprLocalPos;' : ''}
           uniform float uNprEnabled;
           uniform float uHasFaceSdf;
           uniform sampler2D uFaceSdfMap;
           uniform float uHasBodyMask;
           uniform sampler2D uBodyMaskMap;
           uniform float uHasHairMask;
           uniform sampler2D uHairMaskMap;
           uniform vec3 uHeadForwardW;
           uniform vec3 uHeadRightW;
           uniform vec3 uHeadUpW;
           uniform vec3 uKeyLightDirW;
           uniform vec3 uKeyLightDirV;
           uniform vec4 uNprViewport;
           uniform vec2 uNprCamNF;
           uniform sampler2D uHairDepthTex;
           uniform float uDepthEnabled;
           uniform float uHairShadowStrength;
           uniform float uHairShadowPx;
           ${ANIME_POST_GLSL}
          `
        );

        // 1. FACE: Soft Porcelain Face SDF + Delicate Warm Sakura-Coral SSS + Whisper-Soft Forehead Bangs Shadow + Subtle Cheek Blush!
        if (role === 'face') {
          shader.fragmentShader = shader.fragmentShader.replace(
            'float shading = getShading( dotNL, shadow, material.shadingShift );',
            `float shading = getShading( dotNL, shadow, material.shadingShift );
             #ifndef OUTLINE
             if (uNprEnabled > 0.5) {
               vec3 lHoriz = uKeyLightDirW - dot(uKeyLightDirW, uHeadUpW) * uHeadUpW;
               float lhLen = length(lHoriz);
               lHoriz = (lhLen > 1e-4) ? (lHoriz / lhLen) : uHeadForwardW;
               float fDot = clamp(dot(uHeadForwardW, lHoriz), -1.0, 1.0);
               float rDot = dot(uHeadRightW, lHoriz);
               float lightProg = acos(fDot) / 3.14159265;

               float sdfLit = shading;
               float sssTerm = 0.0;
               float cheekBlush = 0.0;
               if (uHasFaceSdf > 0.5) {
                 #if ( defined( MTOON_USE_UV ) && !defined( MTOON_UVS_VERTEX_ONLY ) )
                   #ifdef USE_MAP
                   vec2 sdfUv = ( mapUvTransform * vec3( vUv, 1 ) ).xy;
                   #else
                   vec2 sdfUv = vUv;
                   #endif
                 #else
                   vec2 sdfUv = vec2(0.5);
                 #endif
                 vec3 sdfTex = texture2D(uFaceSdfMap, sdfUv).rgb;
                 // Viewer-right light (rDot > 0) lights viewer-right cheek (G); viewer-left light -> R
                 float sdfVal = (rDot >= 0.0) ? sdfTex.g : sdfTex.r;
                 float sdfCov = sdfTex.b;
                 // Soft, graceful anime transition (never harsh split!)
                 float soft = 0.068;
                 // Keep front +-20° porcelain bright before gently sweeping SDF shadow
                 float progAdj = clamp(max(0.0, lightProg - 0.05) * 1.06, 0.0, 1.0);
                 float rawLit = smoothstep(progAdj - soft, progAdj + soft, sdfVal);
                 if (sdfVal < 0.002) rawLit = 0.0;
                 if (sdfVal > 0.998) rawLit = 1.0;
                 sdfLit = mix(shading, rawLit, sdfCov);
                 float bandDist = (sdfVal - progAdj) / 0.095;
                 sssTerm = exp(-bandDist * bandDist) * sdfCov * smoothstep(0.10, 0.28, lightProg) * (1.0 - smoothstep(0.86, 0.98, lightProg));

                 // Delicate under-eye anime cheek blush (centered symmetrically below eyes in UV space, masked by sdfCov)
                 vec2 blL = (sdfUv - vec2(0.29, 0.49)) / vec2(0.125, 0.055);
                 vec2 blR = (sdfUv - vec2(0.69, 0.49)) / vec2(0.125, 0.055);
                 cheekBlush = (exp(-dot(blL, blL)) + exp(-dot(blR, blR))) * sdfCov;
               }

               // Whisper-soft dynamic bangs shadow right under forehead hair tips
               float bangsVis = 1.0;
               if (uDepthEnabled > 0.5) {
                 vec2 nprScreenUv = (gl_FragCoord.xy - uNprViewport.xy) / max(uNprViewport.zw, vec2(1.0));
                 float faceZ = vViewPosition.z;
                 vec2 bangsDir = normalize(vec2(uKeyLightDirV.x * 0.35, max(uKeyLightDirV.y * 0.40, 0.42) + 0.55));
                 float distScale = clamp(1.30 / max(faceZ, 0.35), 0.48, 2.0);
                 vec2 baseOff = bangsDir * (uHairShadowPx * distScale) / max(uNprViewport.zw, vec2(1.0));
                 vec2 pxStep = vec2(1.6) / max(uNprViewport.zw, vec2(1.0));
                 float occ = 0.0;
                 vec2 taps[5];
                 taps[0] = vec2(0.0, 0.0);
                 taps[1] = vec2(pxStep.x, 0.0);
                 taps[2] = vec2(-pxStep.x, 0.0);
                 taps[3] = vec2(0.0, pxStep.y);
                 taps[4] = vec2(0.0, -pxStep.y);
                 for (int t = 0; t < 5; t++) {
                   vec2 suv = clamp(nprScreenUv + baseOff + taps[t], vec2(0.001), vec2(0.999));
                   float hd = texture2D(uHairDepthTex, suv).r;
                   if (hd < 0.9999) {
                     float hairZ = nprLinearizeDepth(hd, uNprCamNF);
                     float dz = faceZ - hairZ;
                     if (dz > 0.003 && dz < 0.095) occ += 0.2;
                   }
                 }
                 bangsVis = 1.0 - smoothstep(0.10, 0.90, occ) * uHairShadowStrength;
               }
               shading = sdfLit * bangsVis;

               MToonMaterial softFace = material;
               // Subtle anime peach-rose cheek blush baked smoothly into face diffuse
               softFace.diffuseColor = mix(material.diffuseColor, material.diffuseColor * vec3(1.02, 0.87, 0.88), cheekBlush * 0.34);
               softFace.shadeColor = mix(material.shadeColor, softFace.diffuseColor * vec3(0.90, 0.77, 0.76), 0.55);
               reflectedLight.directDiffuse += getDiffuse( softFace, shading, directLight.color );
               reflectedLight.directDiffuse += directLight.color * BRDF_Lambert(softFace.diffuseColor * vec3(0.22, 0.075, 0.040)) * sssTerm * bangsVis;
               return;
             }
             #endif
            `
          );
        }

        // 2. HAIR / BODY / ACC: Smooth, Clean Pastel Anime Cel Shading (ZERO harsh dark blocks or muddy grey!)
        if (role === 'hair' || role === 'body' || role === 'acc') {
          const cleanShadow =
            role === 'hair' ? 'vec3(0.80, 0.85, 0.97)' :
            role === 'acc'  ? 'vec3(0.82, 0.66, 0.42)' :
                              'vec3(0.82, 0.86, 0.96)';
          shader.fragmentShader = shader.fragmentShader.replace(
            'reflectedLight.directDiffuse += getDiffuse( material, shading, directLight.color );',
            `#ifndef OUTLINE
             if (uNprEnabled > 0.5) {
               // Gentle airy cel transition that keeps high-poly folds silky-clean instead of blocky!
               float softCel = smoothstep(0.12, 0.68, shading);
               MToonMaterial cleanMat = material;
               cleanMat.shadeColor = mix(material.shadeColor, material.diffuseColor * ${cleanShadow}, 0.65);
               reflectedLight.directDiffuse += getDiffuse( cleanMat, softCel, directLight.color );
             } else {
               reflectedLight.directDiffuse += getDiffuse( material, shading, directLight.color );
             }
             #else
             reflectedLight.directDiffuse += getDiffuse( material, shading, directLight.color );
             #endif
            `
          );
        }

        // 3. Silky Hair Angel-Ring + Luminous Jewel Eyes + Refined Silhouette Rim Light
        const rimColorVec =
          role === 'hair' ? 'vec3(0.62, 0.74, 0.98)' :
          role === 'acc'  ? 'vec3(0.75, 0.62, 0.28)' :
          role === 'face' ? 'vec3(0.28, 0.22, 0.21)' :
          role === 'eye'  ? 'vec3(0.0, 0.0, 0.0)' :
                            'vec3(0.40, 0.50, 0.72)';
        const rimPxWidth =
          role === 'hair' ? '3.2' :
          role === 'acc'  ? '2.6' :
          role === 'face' ? '2.0' :
                            '2.4';

        const hairSheenGlsl = role === 'hair' ? /* glsl */ `
          // Real Hair-Strand-Following Ribbon Highlight + Crisp Anime Strand Lineart (from Head_Baked4K mask!)
          vec3 halfV = normalize(viewDir + normalize(uKeyLightDirV));
          float nDotH = dot(normal, halfV);
          float nDotV = max(dot(normal, viewDir), 0.0);
          float strandRidge = 0.5;
          float strandGroove = 0.0;
          float strandVar = 0.5;
          if (uHasHairMask > 0.5) {
            vec3 hm = texture2D(uHairMaskMap, uv).rgb;
            strandRidge = hm.r;
            strandGroove = hm.g;
            strandVar = hm.b;
            // Crisp clean ice-lavender hair strand separation grooves (anime inked hair locks!)
            col = mix(col, col * vec3(0.84, 0.88, 0.98), strandGroove * 0.42);
          }
          float crownBand = smoothstep(-0.08, 0.62, normal.y);
          float bandCenter = 0.84 + (strandVar - 0.5) * 0.14;
          float ridgeBoost = smoothstep(0.32, 0.82, strandRidge);
          float mainRing = smoothstep(0.085, 0.022, abs(nDotH - bandCenter)) * crownBand * smoothstep(0.16, 0.78, nDotV) * mix(0.45, 1.35, ridgeBoost);
          float subRing = smoothstep(0.070, 0.024, abs(nDotH - (bandCenter - 0.14))) * crownBand * 0.38 * smoothstep(0.18, 0.75, nDotV) * mix(0.5, 1.2, ridgeBoost);
          vec3 ringColor = mix(diffuseColor.rgb, vec3(1.02, 1.00, 1.04), 0.85);
          vec3 subColor = vec3(0.78, 0.88, 1.04);
          col += ringColor * mainRing * 0.50 + subColor * subRing * 0.22;
        ` : '';

        const bodyMultiMatGlsl = role === 'body' ? /* glsl */ `
          // Multi-Channel Body Material Differentiation: Gleaming Gold Trim vs Silky Dress vs Hand-Inked Creases!
          if (uHasBodyMask > 0.5) {
            vec3 bm = texture2D(uBodyMaskMap, uv).rgb;
            float goldM = bm.r;
            float creaseM = bm.g;
            float silkM = bm.b;
            // 1. Crisp hand-drawn anime crease lineart emphasis (clean cool ink tint, never muddy black)
            col = mix(col, col * vec3(0.85, 0.88, 0.96), creaseM * 0.30 * (1.0 - goldM));
            // 2. Gleaming Anime Metallic Gold Trim & Buttons (sharp metallic spec + warm gold bounce!)
            vec3 bHalf = normalize(viewDir + normalize(uKeyLightDirV));
            float bNdotH = max(dot(normal, bHalf), 0.0);
            float bFres = pow(1.0 - max(dot(normal, viewDir), 0.0), 2.5);
            float goldSpec = pow(bNdotH, 16.0) * 0.72 + pow(bNdotH, 5.0) * 0.22;
            col = mix(col, col * vec3(1.06, 1.02, 0.90) + vec3(1.08, 0.92, 0.52) * goldSpec + vec3(0.55, 0.42, 0.16) * bFres, goldM * 0.85);
            // 3. Velvety Anime Satin Sheen on Royal-Blue Skirt & Ribbons
            float silkSheen = pow(bNdotH, 10.0) * 0.16 + bFres * 0.14;
            col += diffuseColor.rgb * vec3(0.85, 0.95, 1.15) * silkSheen * silkM;
          }
        ` : '';

        const eyeGlossGlsl = role === 'eye' ? /* glsl */ `
          // Exquisite Anime Jewel Eyes: soft upper-lid shadow + radiant amethyst lower-iris glow + crisp starlight!
          float eyeY = clamp(normal.y * 0.5 + 0.5, 0.0, 1.0);
          float upperLidShadow = mix(0.80, 1.0, smoothstep(0.88, 0.56, eyeY));
          float lowerCaustic = smoothstep(0.56, 0.20, eyeY) * smoothstep(0.22, 0.86, max(dot(normal, viewDir), 0.0));
          col = col * upperLidShadow + diffuseColor.rgb * vec3(0.62, 0.36, 0.86) * lowerCaustic * 0.48;
          vec3 eyeHalf = normalize(viewDir + normalize(uKeyLightDirV + vec3(0.0, 0.26, 0.58)));
          float catchlight = smoothstep(0.958, 0.985, max(dot(normal, eyeHalf), 0.0));
          col += vec3(1.12, 1.08, 1.15) * catchlight * 0.80;
        ` : '';

        const accSheenGlsl = role === 'acc' ? /* glsl */ `
          // Gleaming Metallic Anime Glint on Gold Hair Bow, Clips & Trim
          vec3 accHalf = normalize(viewDir + normalize(uKeyLightDirV));
          float accNdotH = max(dot(normal, accHalf), 0.0);
          float glint = pow(accNdotH, 18.0) * 0.58 + pow(accNdotH, 5.0) * 0.16;
          col += vec3(1.10, 0.96, 0.62) * glint;
        ` : '';

        shader.fragmentShader = shader.fragmentShader.replace(
          'gl_FragColor = vec4( col, diffuseColor.a );',
          `#ifndef OUTLINE
           if (uNprEnabled > 0.5) {
             ${hairSheenGlsl}
             ${bodyMultiMatGlsl}
             ${eyeGlossGlsl}
             ${accSheenGlsl}
             // Zero-Extra-Pass Anime Fresnel Rim Light (replaces 287k-tri charDepthRT for massive cross-device speedup!)
             vec3 ssRimColor = ${rimColorVec};
             if (dot(ssRimColor, ssRimColor) > 1e-4) {
               float rimFres = smoothstep(0.56, 0.88, 1.0 - max(dot(normal, viewDir), 0.0));
               float lightSide = smoothstep(-0.28, 0.58, dot(normal, normalize(uKeyLightDirV)) + 0.36);
               col += ssRimColor * rimFres * mix(0.28, 0.62, lightSide);
             }
           }
           #endif
           gl_FragColor = vec4( col, diffuseColor.a );
          `
        );
      };
      mat.customProgramCacheKey = () => `${prevKey ? prevKey.call(mat) : ''}|animeNPR_v9_${role}`;
      mat.needsUpdate = true;
    }
  }

  const headQuat = new THREE.Quaternion();
  const tmpV3 = new THREE.Vector3();
  const viewMat3 = new THREE.Matrix3();

  // Pre-cached mesh lists & depth material arrays (zero per-frame scene traverse or GC allocation!)
  const allVrmMeshes = [];
  const depthMatMap = new Map();
  vrm.scene.traverse((o) => {
    if (!o.isMesh) return;
    allVrmMeshes.push(o);
    depthMatMap.set(o, Array.isArray(o.material) ? o.material.map(() => DEPTH_MAT) : DEPTH_MAT);
  });
  const hairMeshSet = new Set(hairMeshes);

  // Adaptive FPS monitor: auto-drops offscreen Bloom / heavy clones if any visitor's GPU falls below ~22 FPS
  let perfLastTs = 0;
  let perfAccumMs = 0;
  let perfFrames = 0;
  let perfStage = swInfo.isSoftware ? 2 : 0; // 0=Full, 1=Direct Fast (no Bloom/Depth), 2=Ultra Fast (no Face8K clone + DPR<=1)

  const renderDepthPass = (renderer, camera, rt, targetSet) => {
    const visSaved = [];
    for (const child of stage.scene.children) {
      if (child !== vrm.scene) {
        visSaved.push([child, child.visible]);
        child.visible = false;
      }
    }
    const matSaved = [];
    for (let i = 0; i < allVrmMeshes.length; i++) {
      const o = allVrmMeshes[i];
      visSaved.push([o, o.visible]);
      if (o.userData.isNprOverlay || !targetSet.has(o)) {
        o.visible = false;
      } else {
        matSaved.push([o, o.material]);
        o.material = depthMatMap.get(o);
      }
    }

    const prevRT = renderer.getRenderTarget();
    const prevScissorTest = renderer.getScissorTest();
    const prevBg = stage.scene.background;
    stage.scene.background = null;
    renderer.setRenderTarget(rt);
    renderer.setScissorTest(false);
    renderer.setViewport(0, 0, rt.width, rt.height);
    renderer.clearDepth();
    renderer.render(stage.scene, camera);
    stage.scene.background = prevBg;
    renderer.setRenderTarget(prevRT);
    renderer.setScissorTest(prevScissorTest);

    for (let i = 0; i < matSaved.length; i++) matSaved[i][0].material = matSaved[i][1];
    for (let i = 0; i < visSaved.length; i++) visSaved[i][0].visible = visSaved[i][1];
  };

  let pill = null;

  const controller = {
    get enabled() { return enabled; },
    get bloom() { return bloomOn; },
    get lightYaw() { return lightYawDeg; },
    get studioBg() { return studioBg; },
    get autoFast() { return autoFast; },
    setEnabled(val) {
      enabled = !!val;
      uniforms.uNprEnabled.value = enabled ? 1.0 : 0.0;
      for (const { clone, heavy } of seeThroughPairs) clone.visible = enabled && (!heavy || heavyCloneOn);
      applyLighting();
      pill?.syncUI();
    },
    setBloom(val) {
      bloomOn = !!val;
      userPinnedBloom = true;
      if (bloomOn) {
        autoFast = false;
        hairDepthOn = true;
        heavyCloneOn = true;
        uniforms.uDepthEnabled.value = 1.0;
      }
      pill?.syncUI();
    },
    setStudioBg(val) {
      studioBg = !!val;
      applyLighting();
      pill?.syncUI();
    },
    setLightYaw(deg) {
      if (!Number.isFinite(deg)) return;
      lightYawDeg = Math.round(deg);
      applyLighting();
      pill?.syncUI();
    },
    /**
     * Full custom main-viewport render with universal Auto-LOD:
     *  - High (dGPU/fast iGPU): 1/3-res hair depth + 2x MSAA HalfFloat sceneRT + 2-pass 1/4-res Bloom + FidelityFX CAS!
     *  - Fast (weak iGPU / auto-dropped / software): Single-pass direct render with Face SDF, hair/body masks & Fresnel rim!
     */
    renderMainViewport(renderer, camera, rect) {
      if (pill?.el) {
        pill.el.style.display = stage.vrm === vrm && !stage.off ? 'flex' : 'none';
      }
      if (!enabled || !rect || rect.w <= 0 || rect.h <= 0) {
        for (const { clone } of seeThroughPairs) clone.visible = false;
        return false;
      }

      // Live FPS watchdog (never traps low-end visitors in a slideshow!)
      const now = performance.now();
      if (perfLastTs > 0 && !userPinnedBloom && perfStage < 2) {
        const dtMs = now - perfLastTs;
        if (dtMs > 1 && dtMs < 450) {
          perfAccumMs += dtMs;
          perfFrames += 1;
          if (perfFrames >= 45) {
            const avgMs = perfAccumMs / perfFrames;
            perfAccumMs = 0;
            perfFrames = 0;
            if (perfStage === 0 && avgMs > 44) {
              // < 22.7 FPS -> drop to clean single-pass direct NPR (keeps Face SDF, hair/body masks & Fresnel rim!)
              perfStage = 1;
              bloomOn = false;
              hairDepthOn = false;
              autoFast = true;
              uniforms.uDepthEnabled.value = 0.0;
              pill?.syncUI();
              console.info(`[AnimeNPR] Auto-switched to Fast Direct mode (avg ${avgMs.toFixed(1)}ms/frame)`);
            } else if (perfStage === 1 && avgMs > 60) {
              // < 16.6 FPS -> skip heavy 50-morph Face8K clone (keep crisp native pixelRatio!)
              perfStage = 2;
              heavyCloneOn = false;
              pill?.syncUI();
              console.info(`[AnimeNPR] Auto-switched to Ultra-Fast mode (avg ${avgMs.toFixed(1)}ms/frame)`);
            }
          }
        }
      }
      perfLastTs = now;

      for (const { src, clone, heavy } of seeThroughPairs) {
        const showClone = enabled && src.visible && (!heavy || heavyCloneOn);
        clone.visible = showClone;
        if (showClone && src.morphTargetInfluences && clone.morphTargetInfluences) {
          for (let i = 0; i < src.morphTargetInfluences.length; i++) {
            clone.morphTargetInfluences[i] = src.morphTargetInfluences[i];
          }
        }
      }

      const pr = renderer.getPixelRatio();
      const rtW = Math.max(1, Math.round(rect.w * pr));
      const rtH = Math.max(1, Math.round(rect.h * pr));
      const by = stage.H - rect.y - rect.h;

      // Update head axes & key light uniforms
      if (headBone) {
        headBone.updateWorldMatrix(true, false);
        headBone.getWorldQuaternion(headQuat);
        uniforms.uHeadForwardW.value.copy(headAxes.localFwd).applyQuaternion(headQuat).normalize();
        uniforms.uHeadRightW.value.copy(headAxes.localRight).applyQuaternion(headQuat).normalize();
        uniforms.uHeadUpW.value.copy(headAxes.localUp).applyQuaternion(headQuat).normalize();
      }
      if (dirLight) {
        tmpV3.copy(dirLight.position).normalize();
        uniforms.uKeyLightDirW.value.copy(tmpV3);
        viewMat3.setFromMatrix4(camera.matrixWorldInverse);
        uniforms.uKeyLightDirV.value.copy(tmpV3).applyMatrix3(viewMat3).normalize();
      }
      uniforms.uNprCamNF.value.set(camera.near || 0.02, camera.far || 100.0);

      // Single 1/3-res hair-only depth pass (89% less fillrate than full-res; skipped in Fast/Software mode!)
      if (hairDepthOn && hairMeshes.length) {
        const dW = Math.max(1, Math.round(rtW / 3));
        const dH = Math.max(1, Math.round(rtH / 3));
        if (ensureDepthRTSize(hairDepthRT, dW, dH)) uniforms.uHairDepthTex.value = hairDepthRT.depthTexture;
        renderDepthPass(renderer, camera, hairDepthRT, hairMeshSet);
      }

      if (!bloomOn) {
        // Ultra-fast single-pass direct-to-screen path (Face SDF + Hair/Body Masks + Jewel Eyes + Fresnel Rim!)
        uniforms.uNprViewport.value.set(rect.x * pr, by * pr, rect.w * pr, rect.h * pr);
        renderer.setViewport(rect.x, by, rect.w, rect.h);
        renderer.setScissor(rect.x, by, rect.w, rect.h);
        renderer.setScissorTest(true);
        renderer.render(stage.scene, camera);
        return true;
      }

      // --- Lightweight WebGL2 2x MSAA + 1/4-Res 2-Pass Selective Highlight Bloom + FidelityFX CAS ---
      ensureColorRTSize(sceneRT, rtW, rtH);
      const bW = Math.max(1, Math.round(rtW / 4));
      const bH = Math.max(1, Math.round(rtH / 4));
      ensureColorRTSize(bloomRT_A, bW, bH);
      ensureColorRTSize(bloomRT_B, bW, bH);

      // Inside sceneRT, origin is (0, 0) with size (rtW, rtH)!
      uniforms.uNprViewport.value.set(0, 0, rtW, rtH);

      // 1. Render scene into 2x MSAA sceneRT (preserves transparent background when studioBg=false)
      const prevAlpha = renderer.getClearAlpha();
      const prevColor = renderer.getClearColor(new THREE.Color());
      renderer.setRenderTarget(sceneRT);
      renderer.setScissorTest(false);
      renderer.setViewport(0, 0, rtW, rtH);
      if (!studioBg) renderer.setClearColor(0x000000, 0);
      renderer.clear();
      renderer.render(stage.scene, camera);
      renderer.setClearColor(prevColor, prevAlpha);

      // 2. Extract bright anime highlights into 1/4-res bloomRT_A
      postQuad.material = extractMat;
      extractMat.uniforms.tScene.value = sceneRT.texture;
      renderer.setRenderTarget(bloomRT_A);
      renderer.setViewport(0, 0, bW, bH);
      renderer.render(postScene, postCam);

      // 3. Single wide-kernel separable Gaussian blur (H -> bloomRT_B, V -> bloomRT_A — half the passes!)
      postQuad.material = blurMat;
      blurMat.uniforms.tInput.value = bloomRT_A.texture;
      blurMat.uniforms.uDir.value.set(1.85 / bW, 0);
      renderer.setRenderTarget(bloomRT_B);
      renderer.render(postScene, postCam);

      blurMat.uniforms.tInput.value = bloomRT_B.texture;
      blurMat.uniforms.uDir.value.set(0, 1.85 / bH);
      renderer.setRenderTarget(bloomRT_A);
      renderer.render(postScene, postCam);

      // 4. Composite back to the exact main viewport rect (with FidelityFX CAS sharpening!)
      postQuad.material = compMat;
      compMat.uniforms.tScene.value = sceneRT.texture;
      compMat.uniforms.tBloom.value = bloomRT_A.texture;
      compMat.uniforms.uTexelSize.value.set(1 / rtW, 1 / rtH);
      renderer.setRenderTarget(null);
      renderer.setViewport(rect.x, by, rect.w, rect.h);
      renderer.setScissor(rect.x, by, rect.w, rect.h);
      renderer.setScissorTest(true);
      renderer.render(postScene, postCam);
      return true;
    },
    dispose() {
      pill?.el?.remove();
      stage.scene.background = origSceneBg;
      if (stage.renderer.getPixelRatio() !== origPixelRatio) {
        stage.renderer.setPixelRatio(origPixelRatio);
      }
      hairDepthRT.depthTexture?.dispose();
      hairDepthRT.dispose();
      sceneRT.dispose();
      bloomRT_A.dispose();
      bloomRT_B.dispose();
      quadGeo.dispose();
      extractMat.dispose();
      blurMat.dispose();
      compMat.dispose();
      sdfInfo?.tex?.dispose();
      nprMasks.bodyMaskTex?.dispose();
      nprMasks.hairMaskTex?.dispose();
      for (const { clone } of seeThroughPairs) {
        clone.parent?.remove(clone);
      }
    },
  };

  pill = mountStudioControlPill(controller, enabled, lightYawDeg, studioBg, bloomOn, !!sdfInfo, swInfo);

  window.__animeNPR = controller;
  window.__setAnimeNPR = (v) => controller.setEnabled(v);
  window.__setAnimeLightYaw = (deg) => controller.setLightYaw(deg);
  window.__setAnimeStudioBg = (v) => controller.setStudioBg(v);
  window.__setAnimeBloom = (v) => controller.setBloom(v);

  console.info('[AnimeNPR v6] Installed Refined Anime Illustration NPR + MSAA Bloom:', {
    enabled,
    bloomOn,
    isWebGL2,
    studioBg,
    lightYawDeg,
    hasEmbeddedSdf: !!sdfInfo,
    patchedMToonMaterials: patchedMats.size,
  });

  return controller;
}
