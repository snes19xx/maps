import * as THREE from "three";

const MAST_WIDTH = 2.2;
const BAY = 3.2;
const JIB = 55;
const COUNTER_JIB = 18;
const PEAK = 9;

function lattice(segments, chords, length, along) {
  const steps = Math.max(1, Math.round(length / BAY));
  for (let s = 0; s < steps; s++) {
    const a = (s / steps) * length;
    const b = ((s + 1) / steps) * length;
    for (let c = 0; c < chords.length; c++) {
      const p = chords[c];
      const q = chords[(c + 1) % chords.length];
      segments.push(...along(p, a), ...along(p, b));
      segments.push(...along(p, a), ...along(q, a));
      segments.push(...along(s % 2 ? p : q, a), ...along(s % 2 ? q : p, b));
    }
  }
}

function mastLines(height) {
  const h = MAST_WIDTH / 2;
  const chords = [[-h, -h], [h, -h], [h, h], [-h, h]];
  const out = [];
  lattice(out, chords, height, ([x, z], y) => [x, y, z]);
  return out;
}

function jibLines(height) {
  const h = MAST_WIDTH / 2;
  const jibChords = [[-h, 0], [h, 0], [0, 1.8]];
  const out = [];
  lattice(out, jibChords, JIB, ([z, y], x) => [x, height + y, z]);
  lattice(out, jibChords, COUNTER_JIB, ([z, y], x) => [-x, height + y, z]);
  const apex = [0, height + PEAK, 0];
  for (const x of [JIB * 0.45, JIB, -COUNTER_JIB]) out.push(...apex, x, height + 1.8, 0);
  for (const [x, z] of [[-h, -h], [h, -h], [h, h], [-h, h]]) out.push(...apex, x, height, z);
  return out;
}

function siteHeight(site, roofs) {
  let base = 0;
  for (const r of roofs) {
    if (Math.hypot(r.x - site.x, r.z + site.y) < 35) base = Math.max(base, r.top);
  }
  return Math.max(base + 22, 75);
}

export function buildCranes({ sites, roofs, lineMaterial, beaconMaterial, workMaterial }) {
  const group = new THREE.Group();
  const jibs = [];
  for (const site of sites) {
    const height = siteHeight(site, roofs);
    const crane = new THREE.Group();
    crane.position.set(site.x, 0, -site.y);

    const mast = new THREE.BufferGeometry();
    mast.setAttribute("position", new THREE.Float32BufferAttribute(mastLines(height), 3));
    crane.add(new THREE.LineSegments(mast, lineMaterial));

    const jib = new THREE.Group();
    const arm = new THREE.BufferGeometry();
    arm.setAttribute("position", new THREE.Float32BufferAttribute(jibLines(height), 3));
    jib.add(new THREE.LineSegments(arm, lineMaterial));

    const weight = new THREE.Mesh(new THREE.BoxGeometry(5, 3, 3.4), lineMaterial);
    weight.position.set(-COUNTER_JIB + 3, height - 1, 0);
    jib.add(weight);

    const phase = Math.random();
    jib.add(lights(beaconMaterial, [[0, height + PEAK + 0.6, 0], [JIB, height + 2.2, 0]], phase));
    jib.add(lights(workMaterial, [[JIB * 0.35, height - 0.6, 0], [JIB * 0.7, height - 0.6, 0], [0, height * 0.55, 1.4]], 0));

    const start = Math.random() * Math.PI * 2;
    jib.rotation.y = start;
    jibs.push({ jib, start, swing: 0.4 + Math.random() * 0.8, speed: 0.02 + Math.random() * 0.03, offset: Math.random() * 10 });
    crane.add(jib);
    group.add(crane);
  }
  group.userData.update = (t) => {
    for (const j of jibs) j.jib.rotation.y = j.start + Math.sin(t * j.speed + j.offset) * j.swing;
  };
  return group;
}

function lights(material, points, phase) {
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.Float32BufferAttribute(points.flat(), 3));
  g.setAttribute("phase", new THREE.Float32BufferAttribute(points.map(() => phase), 1));
  g.setAttribute("towerHeight", new THREE.Float32BufferAttribute(points.map(() => 400), 1));
  g.setAttribute("corner", new THREE.Float32BufferAttribute(points.map(() => 0), 1));
  return new THREE.Points(g, material);
}
