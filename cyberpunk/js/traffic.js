import * as THREE from "three";

const EXPRESSWAY = 0;
const RAMP = 1;
const GAP = 18;
const LANE = 3.4;
const CRAWL = 1.2;
const SURGE = 9;
const STEP = 10;
const FADE = 30;

function densify(pts) {
  const out = [pts[0]];
  for (let i = 1; i < pts.length; i++) {
    const [ax, ay] = pts[i - 1];
    const [bx, by] = pts[i];
    const n = Math.max(1, Math.ceil(Math.hypot(bx - ax, by - ay) / STEP));
    for (let k = 1; k <= n; k++) out.push([ax + ((bx - ax) * k) / n, ay + ((by - ay) * k) / n]);
  }
  return out;
}

function deckHeights(pts, deck) {
  const ray = new THREE.Raycaster();
  const down = new THREE.Vector3(0, -1, 0);
  return pts.map(([x, y]) => {
    ray.set(new THREE.Vector3(x, 80, -y), down);
    const hit = ray.intersectObject(deck, false)[0];
    return hit ? hit.point.y + 0.8 : 0.8;
  });
}

function buildPath(chain, deck) {
  const pts = densify(chain.pts);
  const ys = deckHeights(pts, deck);
  const xyz = pts.map(([x, y], i) => new THREE.Vector3(x, ys[i], -y));
  const len = [0];
  for (let i = 1; i < xyz.length; i++) len.push(len[i - 1] + xyz[i].distanceTo(xyz[i - 1]));
  return { xyz, len, total: len[len.length - 1], cls: chain.cls, oneway: chain.oneway };
}

function sample(path, s, out, dir) {
  const { len, xyz } = path;
  let lo = 0;
  let hi = len.length - 1;
  while (hi - lo > 1) {
    const mid = (lo + hi) >> 1;
    if (len[mid] <= s) lo = mid;
    else hi = mid;
  }
  const t = (s - len[lo]) / Math.max(len[hi] - len[lo], 1e-6);
  out.lerpVectors(xyz[lo], xyz[hi], t);
  dir.subVectors(xyz[hi], xyz[lo]).normalize();
}

function jamSpeed(s, t, seed) {
  const wave = 0.5 + 0.5 * Math.sin(s * 0.018 + t * 0.09 + seed);
  const ripple = 0.5 + 0.5 * Math.sin(s * 0.051 + t * 0.25 + seed * 2.3);
  return CRAWL + (SURGE - CRAWL) * wave ** 3 * (0.6 + 0.4 * ripple);
}

export function buildTraffic({ chains, deckGeometry, quant, material }) {
  const deck = new THREE.Mesh(deckGeometry, new THREE.MeshBasicMaterial({ side: THREE.DoubleSide }));
  deck.scale.setScalar(quant);
  deck.updateMatrixWorld(true);

  const paths = chains
    .filter((c) => c.cls === EXPRESSWAY || c.cls === RAMP)
    .map((c) => buildPath(c, deck))
    .filter((p) => p.total > 40);

  const cars = [];
  for (const path of paths) {
    const directions = path.oneway ? [1] : [1, -1];
    const lanes = path.cls === RAMP ? 1 : 2;
    for (const sign of directions) {
      for (let lane = 0; lane < lanes; lane++) {
        const offset = path.oneway ? (lane - (lanes - 1) / 2) * LANE : 2.0 + lane * LANE;
        const seed = Math.random() * 100;
        for (let s = Math.random() * GAP; s < path.total; s += GAP * (0.85 + Math.random() * 0.4)) {
          cars.push({ path, sign, s, offset, seed });
        }
      }
    }
  }

  const position = new Float32Array(cars.length * 3);
  const direction = new Float32Array(cars.length * 3);
  const fade = new Float32Array(cars.length);
  const geo = new THREE.BufferGeometry();
  geo.setAttribute("position", new THREE.BufferAttribute(position, 3).setUsage(THREE.DynamicDrawUsage));
  geo.setAttribute("direction", new THREE.BufferAttribute(direction, 3).setUsage(THREE.DynamicDrawUsage));
  geo.setAttribute("fade", new THREE.BufferAttribute(fade, 1).setUsage(THREE.DynamicDrawUsage));
  const points = new THREE.Points(geo, material);
  points.frustumCulled = false;

  const p = new THREE.Vector3();
  const d = new THREE.Vector3();
  let time = 0;
  points.userData.update = (dt) => {
    time += dt;
    for (let i = 0; i < cars.length; i++) {
      const c = cars[i];
      c.s = (c.s + jamSpeed(c.s, time, c.seed) * dt) % c.path.total;
      const s = c.sign > 0 ? c.s : c.path.total - c.s;
      sample(c.path, s, p, d);
      d.multiplyScalar(c.sign);
      position[i * 3] = p.x - d.z * c.offset;
      position[i * 3 + 1] = p.y;
      position[i * 3 + 2] = p.z + d.x * c.offset;
      direction[i * 3] = d.x;
      direction[i * 3 + 1] = d.y;
      direction[i * 3 + 2] = d.z;
      fade[i] = Math.min(1, c.s / FADE, (c.path.total - c.s) / FADE);
    }
    geo.attributes.position.needsUpdate = true;
    geo.attributes.direction.needsUpdate = true;
    geo.attributes.fade.needsUpdate = true;
  };
  console.log(`traffic: ${cars.length} cars on ${paths.length} expressway sections`);
  return points;
}
