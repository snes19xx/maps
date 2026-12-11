import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { EffectComposer } from "three/addons/postprocessing/EffectComposer.js";
import { OutputPass } from "three/addons/postprocessing/OutputPass.js";
import { RenderPass } from "three/addons/postprocessing/RenderPass.js";
import { ShaderPass } from "three/addons/postprocessing/ShaderPass.js";
import { UnrealBloomPass } from "three/addons/postprocessing/UnrealBloomPass.js";
import { MeshoptDecoder } from "three/addons/libs/meshopt_decoder.module.js";
import { buildCranes } from "./cranes.js";
import {
  beaconFragment,
  beaconVertex,
  buildingFragment,
  buildingVertex,
  craneFragment,
  craneVertex,
  gradeShader,
  groundFragment,
  groundVertex,
  skyFragment,
  skyVertex,
  trafficFragment,
  trafficVertex,
  trainFragment,
  trainVertex,
} from "./shaders.js";
import { buildTraffic } from "./traffic.js";
import { buildTrains } from "./trains.js";

const palette = {
  wall: new THREE.Color(0x0a0c12),
  roof: new THREE.Color(0x0a0c11),
  ground: new THREE.Color(0x07080a),
  warm: new THREE.Color(1.35, 0.72, 0.28),
  cool: new THREE.Color(1.1, 1.25, 1.35),
  uplight: new THREE.Color(0.16, 0.06, 0.016),
  fogLow: new THREE.Color(0.05, 0.022, 0.008),
  fogHigh: new THREE.Color(0x040509),
  zenith: new THREE.Color(0x010103),
  shadowTint: new THREE.Color(0.0, 0.006, 0.012),
  tower: new THREE.Color(0.38, 0.015, 0.025),
  beacon: new THREE.Color(2.4, 0.1, 0.05),
  workLight: new THREE.Color(2.0, 1.85, 1.6),
  headlight: new THREE.Color(2.6, 2.4, 2.1),
  taillight: new THREE.Color(2.4, 0.08, 0.04),
  trainBody: new THREE.Color(0.03, 0.032, 0.036),
  trainWindow: new THREE.Color(0.9, 1.05, 1.15),
  steel: new THREE.Color(0.16, 0.15, 0.14),
  towerRing: new THREE.Color(0.55, 0.33, 0.36),
  sodium: new THREE.Color(1.0, 0.42, 0.12),
  water: new THREE.Color(0x020308),
};

const renderer = new THREE.WebGLRenderer({
  antialias: true,
  logarithmicDepthBuffer: true,
});
renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
renderer.setSize(innerWidth, innerHeight);
renderer.toneMapping = THREE.ACESFilmicToneMapping;
renderer.toneMappingExposure = 1.0;
document.body.appendChild(renderer.domElement);

const scene = new THREE.Scene();

const views = {
  1: { pos: [-250, 38, 2300], target: [-50, 275, -150], fov: 18 },
  2: { pos: [416.8, 6, -192.5], target: [294.7, 210, -604.9], fov: 58 },
  3: { pos: [-1150, 330, 1050], target: [80, 90, -120], fov: 30 },
  4: { pos: [-1060, 48, 352], target: [-150, 8, 80], fov: 40 },
};

const start =
  views[new URLSearchParams(location.search).get("view")] ?? views[1];
const camera = new THREE.PerspectiveCamera(
  start.fov,
  innerWidth / innerHeight,
  1,
  40000,
);
camera.position.set(...start.pos);

const controls = new OrbitControls(camera, renderer.domElement);
controls.target.set(...start.target);
controls.enableDamping = true;
controls.maxPolarAngle = Math.PI * 0.53;

let flight = null;

function flyTo(key) {
  const v = views[key];
  if (!v) return;
  flight = {
    t: 0,
    fromPos: camera.position.clone(),
    fromTarget: controls.target.clone(),
    fromFov: camera.fov,
    toPos: new THREE.Vector3(...v.pos),
    toTarget: new THREE.Vector3(...v.target),
    toFov: v.fov,
  };
}

function stepFlight(dt) {
  if (!flight) return;
  flight.t = Math.min(flight.t + dt / 2.2, 1);
  const e =
    flight.t < 0.5 ? 4 * flight.t ** 3 : 1 - (-2 * flight.t + 2) ** 3 / 2;
  camera.position.lerpVectors(flight.fromPos, flight.toPos, e);
  controls.target.lerpVectors(flight.fromTarget, flight.toTarget, e);
  camera.fov = flight.fromFov + (flight.toFov - flight.fromFov) * e;
  camera.updateProjectionMatrix();
  if (flight.t >= 1) flight = null;
}

const hazeColors = {
  orange: palette.fogLow.clone(),
  neutral: new THREE.Color(0.012, 0.014, 0.02),
};

function toggleHaze() {
  const on = shared.uHazeTint.value < 0.5;
  shared.uHazeTint.value = on ? 1 : 0;
  palette.fogLow.copy(on ? hazeColors.orange : hazeColors.neutral);
}

addEventListener("keydown", (e) => {
  if (e.key === "d" || e.key === "D") toggleHaze();
  else flyTo(e.key);
});

const downloads = new Map();
const loadingBar = document.querySelector("#loading .bar > div");
const loadingCount = document.querySelector("#loading .count");

function showProgress() {
  let loaded = 0;
  let total = 0;
  for (const d of downloads.values()) {
    loaded += d.loaded;
    total += d.total;
  }
  if (!total) return;
  const mb = (n) => (n / 1e6).toFixed(1);
  loadingBar.style.transform = `scaleX(${loaded / total})`;
  loadingCount.textContent = `${mb(loaded)} / ${mb(total)} MB`;
}

async function download(url) {
  const r = await fetch(url);
  const total = Number(r.headers.get("content-length"));
  if (!r.body || !total) return r.arrayBuffer();
  const entry = { loaded: 0, total };
  downloads.set(url, entry);
  const chunks = [];
  let received = 0;
  const reader = r.body.getReader();
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    chunks.push(value);
    received += value.length;
    entry.loaded = Math.min(received, total);
    showProgress();
  }
  entry.loaded = total;
  showProgress();
  return new Blob(chunks).arrayBuffer();
}

const json = (url) => fetch(url).then((r) => (r.ok ? r.json() : []));
const metaReady = fetch("data/meta.json").then((r) => r.json());
const lightReady = loadLightTexture();
const buildingsReady = loadMesh("buildings");
const gardinerReady = loadMesh("gardiner");
const extrasReady = Promise.all([
  json("data/cranes.json"),
  json("data/rails.json"),
  json("data/traffic.json"),
  gardinerReady,
]);

const meta = await metaReady;

const heights = meta.buildings.heights;
const cnTower = heights.indexOf(Math.max(...heights));
const darkStructures = [cnTower, -1, -1, -1];
const towerAxis = new THREE.Vector2();

const shared = {
  uTime: { value: 0 },
  uFogLow: { value: palette.fogLow },
  uFogHigh: { value: palette.fogHigh },
  uFogDensity: { value: 0.00009 },
  uFogFalloff: { value: 45 },
  uSmogDensity: { value: 0.0014 },
  uHazeTint: { value: 1 },
  uLight: { value: await lightReady },
  uExtent: { value: new THREE.Vector4(...meta.extent) },
  uSodium: { value: palette.sodium },
};

async function loadLightTexture() {
  const buf = await download("data/light.webp");
  const url = URL.createObjectURL(new Blob([buf], { type: "image/webp" }));
  const tex = await new THREE.TextureLoader().loadAsync(url);
  URL.revokeObjectURL(url);
  tex.colorSpace = THREE.NoColorSpace;
  tex.minFilter = THREE.LinearMipmapLinearFilter;
  tex.anisotropy = renderer.capabilities.getMaxAnisotropy();
  return tex;
}

async function fetchMesh(prefix) {
  if (!("DecompressionStream" in window))
    return download(`data/${prefix}.mesh`);
  const buf = await download(`data/${prefix}.mesh.gz`);
  const head = new Uint8Array(buf, 0, 2);
  if (head[0] !== 0x1f || head[1] !== 0x8b) return buf;
  const stream = new Blob([buf])
    .stream()
    .pipeThrough(new DecompressionStream("gzip"));
  return new Response(stream).arrayBuffer();
}

async function loadMesh(prefix) {
  const [buf] = await Promise.all([fetchMesh(prefix), MeshoptDecoder.ready]);
  const [count, indexCount, vertexBytes] = new Uint32Array(buf, 0, 3);
  const verts = new Int16Array(count * 4);
  const idx = new Uint32Array(indexCount);
  MeshoptDecoder.decodeVertexBuffer(
    new Uint8Array(verts.buffer),
    count,
    8,
    new Uint8Array(buf, 12, vertexBytes),
  );
  MeshoptDecoder.decodeIndexBuffer(
    new Uint8Array(idx.buffer),
    indexCount,
    4,
    new Uint8Array(buf, 12 + vertexBytes),
  );
  const pos = new Int16Array(count * 3);
  const bid = new Uint16Array(count);
  for (let v = 0; v < count; v++) {
    pos[v * 3] = verts[v * 4];
    pos[v * 3 + 1] = verts[v * 4 + 1];
    pos[v * 3 + 2] = verts[v * 4 + 2];
    bid[v] = verts[v * 4 + 3];
  }
  const geo = new THREE.BufferGeometry();
  geo.setAttribute("position", new THREE.BufferAttribute(pos, 3));
  geo.setAttribute("bid", new THREE.BufferAttribute(bid, 1));
  geo.setIndex(new THREE.BufferAttribute(idx, 1));
  return geo;
}

function buildingMaterial({
  windows,
  wall = palette.wall,
  side = THREE.FrontSide,
}) {
  return new THREE.ShaderMaterial({
    side,
    uniforms: {
      ...shared,
      uQuant: { value: meta.quant },
      uWall: { value: wall },
      uRoof: { value: palette.roof },
      uWarm: { value: palette.warm },
      uCool: { value: palette.cool },
      uUplight: { value: palette.uplight },
      uUplightHeight: { value: 22 },
      uWindows: { value: windows ? 1 : 0 },
      uCell: { value: new THREE.Vector2(1.7, 3.3) },
      uDark: { value: darkStructures },
      uTower: { value: cnTower },
      uTowerAxis: { value: towerAxis },
      uTowerColor: { value: palette.tower },
      uTowerRing: { value: palette.towerRing },
    },
    vertexShader: buildingVertex,
    fragmentShader: buildingFragment,
  });
}

const sky = new THREE.Mesh(
  new THREE.SphereGeometry(20000, 32, 16),
  new THREE.ShaderMaterial({
    side: THREE.BackSide,
    depthWrite: false,
    uniforms: {
      uHorizon: { value: palette.fogLow },
      uZenith: { value: palette.zenith },
    },
    vertexShader: skyVertex,
    fragmentShader: skyFragment,
  }),
);
scene.add(sky);

const ground = new THREE.Mesh(
  new THREE.PlaneGeometry(60000, 60000),
  new THREE.ShaderMaterial({
    uniforms: {
      ...shared,
      uGround: { value: palette.ground },
      uWater: { value: palette.water },
      uStreet: { value: 1.0 },
    },
    vertexShader: groundVertex,
    fragmentShader: groundFragment,
  }),
);
ground.rotation.x = -Math.PI / 2;
scene.add(ground);

const buildingGeo = await buildingsReady;
{
  const pos = buildingGeo.attributes.position.array;
  const bid = buildingGeo.attributes.bid.array;
  let n = 0;
  for (let v = 0; v < bid.length; v++) {
    if (bid[v] !== cnTower || pos[v * 3 + 1] * meta.quant < 100) continue;
    towerAxis.x += pos[v * 3];
    towerAxis.y += pos[v * 3 + 2];
    n++;
  }
  towerAxis.multiplyScalar(meta.quant / n);
}
scene.add(
  new THREE.Mesh(
    buildingGeo,
    buildingMaterial({ windows: true, side: THREE.DoubleSide }),
  ),
);
const roofs = roofCorners(buildingGeo);
scene.add(beacons(roofs, 90));

function roofList({ top, corners }) {
  const list = [];
  for (const [b, c] of corners) {
    const pts = [c.minX, c.maxX, c.minZ, c.maxZ];
    list.push({
      x: pts.reduce((s, p) => s + p[0], 0) / 4,
      z: pts.reduce((s, p) => s + p[2], 0) / 4,
      top: b === cnTower ? 0 : top[b],
    });
  }
  return list;
}

function lightMaterial(color, steady) {
  return new THREE.ShaderMaterial({
    uniforms: {
      ...shared,
      uPixelRatio: { value: renderer.getPixelRatio() },
      uBeacon: { value: color },
      uReach: { value: 2800 },
      uSteady: { value: steady ? 1 : 0 },
    },
    vertexShader: beaconVertex,
    fragmentShader: beaconFragment,
    transparent: true,
    depthWrite: false,
    blending: THREE.AdditiveBlending,
  });
}

function roofCorners(geo) {
  const pos = geo.attributes.position.array;
  const bid = geo.attributes.bid.array;
  const top = new Float32Array(heights.length).fill(-Infinity);
  for (let i = 0; i < bid.length; i++)
    top[bid[i]] = Math.max(top[bid[i]], pos[i * 3 + 1] * meta.quant);

  const corners = new Map();
  for (let i = 0; i < bid.length; i++) {
    const b = bid[i];
    const y = pos[i * 3 + 1] * meta.quant;
    if (y < top[b] - 1.0) continue;
    const x = pos[i * 3] * meta.quant;
    const z = pos[i * 3 + 2] * meta.quant;
    let c = corners.get(b);
    if (!c)
      corners.set(
        b,
        (c = {
          minX: [x, y, z],
          maxX: [x, y, z],
          minZ: [x, y, z],
          maxZ: [x, y, z],
        }),
      );
    if (x < c.minX[0]) c.minX = [x, y, z];
    if (x > c.maxX[0]) c.maxX = [x, y, z];
    if (z < c.minZ[2]) c.minZ = [x, y, z];
    if (z > c.maxZ[2]) c.maxZ = [x, y, z];
  }
  return { top, corners };
}

function beacons({ top, corners }, minHeight) {
  const points = [];
  const phases = [];
  const towerHeights = [];
  const cornerIndex = [];
  for (const [b, c] of corners) {
    if (b === cnTower || top[b] < minHeight) continue;
    const phase = Math.random();
    const kept = [];
    for (const p of [c.maxZ, c.minZ, c.minX, c.maxX]) {
      if (kept.some((q) => Math.hypot(q[0] - p[0], q[2] - p[2]) < 6)) continue;
      cornerIndex.push(kept.length);
      kept.push(p);
      points.push(p[0], p[1] + 1.5, p[2]);
      phases.push(phase);
      towerHeights.push(top[b]);
    }
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.Float32BufferAttribute(points, 3));
  g.setAttribute("phase", new THREE.Float32BufferAttribute(phases, 1));
  g.setAttribute(
    "towerHeight",
    new THREE.Float32BufferAttribute(towerHeights, 1),
  );
  g.setAttribute("corner", new THREE.Float32BufferAttribute(cornerIndex, 1));
  console.log(
    `beacons: ${phases.length} lights on ${new Set(phases).size} towers`,
  );
  return new THREE.Points(g, lightMaterial(palette.beacon, false));
}

const composer = new EffectComposer(
  renderer,
  new THREE.WebGLRenderTarget(
    innerWidth * renderer.getPixelRatio(),
    innerHeight * renderer.getPixelRatio(),
    { type: THREE.HalfFloatType, samples: 4 },
  ),
);
composer.addPass(new RenderPass(scene, camera));
const bloom = new UnrealBloomPass(
  new THREE.Vector2(innerWidth, innerHeight),
  0.38,
  0.45,
  0.85,
);
composer.addPass(bloom);
composer.addPass(new OutputPass());
const grade = new ShaderPass(gradeShader);
grade.uniforms.uResolution.value = new THREE.Vector2(innerWidth, innerHeight);
grade.uniforms.uShadowTint.value = palette.shadowTint;
composer.addPass(grade);

let fitW = innerWidth;
let fitH = innerHeight;
let fitDpr = renderer.getPixelRatio();
function fitToWindow() {
  const w = document.documentElement.clientWidth || innerWidth;
  const h = document.documentElement.clientHeight || innerHeight;
  const dpr = Math.min(devicePixelRatio, 2);
  if (w === fitW && h === fitH && dpr === fitDpr) return;
  fitW = w;
  fitH = h;
  fitDpr = dpr;
  camera.aspect = w / h;
  camera.updateProjectionMatrix();
  renderer.setPixelRatio(dpr);
  composer.setPixelRatio(dpr);
  renderer.setSize(w, h);
  composer.setSize(w, h);
  grade.uniforms.uResolution.value.set(w, h);
}
addEventListener("resize", fitToWindow);

let cranes = null;
let trains = null;
let traffic = null;

const loader = document.getElementById("loading");
const clock = new THREE.Clock();
renderer.setAnimationLoop(() => {
  fitToWindow();
  const dt = clock.getDelta();
  shared.uTime.value = clock.elapsedTime;
  grade.uniforms.uTime.value = clock.elapsedTime;
  stepFlight(dt);
  cranes?.userData.update(clock.elapsedTime);
  trains?.userData.update(Math.min(dt, 0.1));
  traffic?.userData.update(Math.min(dt, 0.1));
  controls.update();
  composer.render();
  if (!loader.classList.contains("done")) requestAnimationFrame(() => loader.classList.add("done"));
});

const [craneSites, railChains, trafficChains, gardinerGeo] = await extrasReady;

cranes = buildCranes({
  sites: craneSites,
  roofs: roofList(roofs),
  lineMaterial: new THREE.ShaderMaterial({
    uniforms: {
      ...shared,
      uSteel: { value: palette.steel },
      uUplight: { value: palette.uplight },
    },
    vertexShader: craneVertex,
    fragmentShader: craneFragment,
  }),
  beaconMaterial: lightMaterial(palette.beacon, false),
  workMaterial: lightMaterial(palette.workLight, true),
});
scene.add(cranes);

scene.add(
  new THREE.Mesh(
    gardinerGeo,
    buildingMaterial({
      windows: false,
      wall: new THREE.Color(0x15151a),
      side: THREE.DoubleSide,
    }),
  ),
);

trains = buildTrains({
  chains: railChains,
  bodyMaterial: new THREE.ShaderMaterial({
    uniforms: {
      ...shared,
      uSteel: { value: palette.trainBody },
      uUplight: { value: palette.uplight },
      uWindow: { value: palette.trainWindow },
    },
    vertexShader: trainVertex,
    fragmentShader: trainFragment,
  }),
  headMaterial: lightMaterial(palette.headlight, true),
  tailMaterial: lightMaterial(palette.taillight, true),
});
scene.add(trains);

traffic = buildTraffic({
  chains: trafficChains,
  deckGeometry: gardinerGeo,
  quant: meta.quant,
  material: new THREE.ShaderMaterial({
    uniforms: {
      ...shared,
      uPixelRatio: { value: renderer.getPixelRatio() },
      uHead: { value: palette.headlight },
      uTail: { value: palette.taillight },
    },
    vertexShader: trafficVertex,
    fragmentShader: trafficFragment,
    transparent: true,
    depthWrite: false,
    blending: THREE.AdditiveBlending,
  }),
});
scene.add(traffic);
