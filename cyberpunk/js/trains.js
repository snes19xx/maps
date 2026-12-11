import * as THREE from "three";

const CAR_LENGTH = 26;
const GAP = 1.2;
const CAR_HEIGHT = 4.8;
const CAR_WIDTH = 3.1;
const STEP = 8;

function buildPath(pts) {
  const xyz = [];
  for (let i = 0; i < pts.length; i++) {
    const [x, y] = pts[i];
    if (i === 0) {
      xyz.push(new THREE.Vector3(x, 0, -y));
      continue;
    }
    const prev = xyz[xyz.length - 1];
    const next = new THREE.Vector3(x, 0, -y);
    const n = Math.max(1, Math.ceil(prev.distanceTo(next) / STEP));
    for (let k = 1; k <= n; k++) xyz.push(prev.clone().lerp(next, k / n));
  }
  const len = [0];
  for (let i = 1; i < xyz.length; i++) len.push(len[i - 1] + xyz[i].distanceTo(xyz[i - 1]));
  return { xyz, len, total: len[len.length - 1] };
}

function sample(path, s, out, dir) {
  const { len, xyz } = path;
  const clamped = Math.min(Math.max(s, 0), path.total);
  let lo = 0;
  let hi = len.length - 1;
  while (hi - lo > 1) {
    const mid = (lo + hi) >> 1;
    if (len[mid] <= clamped) lo = mid;
    else hi = mid;
  }
  const t = (clamped - len[lo]) / Math.max(len[hi] - len[lo], 1e-6);
  out.lerpVectors(xyz[lo], xyz[hi], t);
  dir.subVectors(xyz[hi], xyz[lo]).normalize();
}

function lightPoints(count, material) {
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.BufferAttribute(new Float32Array(count * 3), 3).setUsage(THREE.DynamicDrawUsage));
  g.setAttribute("phase", new THREE.BufferAttribute(new Float32Array(count), 1));
  g.setAttribute("towerHeight", new THREE.BufferAttribute(new Float32Array(count).fill(400), 1));
  g.setAttribute("corner", new THREE.BufferAttribute(new Float32Array(count), 1));
  const p = new THREE.Points(g, material);
  p.frustumCulled = false;
  return p;
}

export function buildTrains({ chains, bodyMaterial, headMaterial, tailMaterial, count = 3 }) {
  const paths = chains.map(buildPath).filter((p) => p.total > 400);
  const trains = [];
  for (let i = 0; i < count; i++) {
    const path = paths[i % paths.length];
    const cars = 6 + Math.floor(Math.random() * 7);
    const length = cars * (CAR_LENGTH + GAP);
    trains.push({
      path,
      cars,
      length,
      sign: Math.random() < 0.5 ? 1 : -1,
      speed: 7 + Math.random() * 11,
      s: Math.random() * (path.total + length),
      lateral: (Math.random() < 0.5 ? -1 : 1) * (2.5 + Math.floor(Math.random() * 3) * 4.5),
    });
  }

  const totalCars = trains.reduce((n, t) => n + t.cars, 0);
  const body = new THREE.InstancedMesh(new THREE.BoxGeometry(1, 1, 1), bodyMaterial, totalCars);
  body.instanceMatrix.setUsage(THREE.DynamicDrawUsage);
  body.frustumCulled = false;
  const heads = lightPoints(trains.length, headMaterial);
  const tails = lightPoints(trains.length, tailMaterial);

  const group = new THREE.Group();
  group.add(body, heads, tails);

  const m = new THREE.Matrix4();
  const q = new THREE.Quaternion();
  const scale = new THREE.Vector3(CAR_LENGTH, CAR_HEIGHT, CAR_WIDTH);
  const hidden = new THREE.Vector3(0, 0, 0);
  const pos = new THREE.Vector3();
  const dir = new THREE.Vector3();
  const side = new THREE.Vector3();
  const xAxis = new THREE.Vector3(1, 0, 0);

  function place(train, along, out, outDir) {
    const s = train.sign > 0 ? along : train.path.total - along;
    sample(train.path, s, out, outDir);
    outDir.multiplyScalar(train.sign);
    side.set(-outDir.z, 0, outDir.x);
    out.addScaledVector(side, train.lateral);
  }

  function inside(train, along) {
    return along >= 0 && along <= train.path.total;
  }

  group.userData.update = (dt) => {
    let instance = 0;
    const headPos = heads.geometry.attributes.position.array;
    const tailPos = tails.geometry.attributes.position.array;
    trains.forEach((t, k) => {
      t.s += t.speed * dt;
      if (t.s > t.path.total + t.length) {
        t.s = 0;
        t.speed = 7 + Math.random() * 11;
      }
      for (let c = 0; c < t.cars; c++) {
        const centre = t.s - c * (CAR_LENGTH + GAP) - CAR_LENGTH / 2;
        if (inside(t, centre)) {
          place(t, centre, pos, dir);
          pos.y = CAR_HEIGHT / 2 + 0.6;
          q.setFromUnitVectors(xAxis, dir);
          m.compose(pos, q, scale);
        } else {
          m.compose(pos.set(0, -100, 0), q.identity(), hidden);
        }
        body.setMatrixAt(instance++, m);
      }
      const front = t.s;
      const rear = t.s - t.length + GAP;
      for (const [along, arr, offset] of [[front, headPos, 0.3], [rear, tailPos, -0.3]]) {
        if (inside(t, along)) {
          place(t, along + offset, pos, dir);
          arr.set([pos.x, 1.6, pos.z], k * 3);
        } else {
          arr.set([0, -100, 0], k * 3);
        }
      }
    });
    body.instanceMatrix.needsUpdate = true;
    heads.geometry.attributes.position.needsUpdate = true;
    tails.geometry.attributes.position.needsUpdate = true;
  };
  console.log(`trains: ${trains.length} trains, ${totalCars} cars on ${paths.length} tracks`);
  return group;
}
