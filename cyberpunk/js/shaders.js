export const common = /* glsl */ `
  #include <logdepthbuf_pars_fragment>
  uniform float uTime;
  uniform vec3 uFogLow;
  uniform vec3 uFogHigh;
  uniform float uFogDensity;
  uniform float uFogFalloff;
  uniform float uSmogDensity;
  uniform float uHazeTint;
  uniform sampler2D uLight;
  uniform vec4 uExtent;
  uniform vec3 uSodium;

  vec4 lightAt(vec3 world) {
    vec2 uv = vec2(
      (world.x - uExtent.x) / (uExtent.z - uExtent.x),
      (-world.z - uExtent.y) / (uExtent.w - uExtent.y)
    );
    vec4 s = texture2D(uLight, clamp(uv, 0.0, 1.0));
    bool outside = any(lessThan(uv, vec2(0.0))) || any(greaterThan(uv, vec2(1.0)));
    return outside ? vec4(0.0, 0.0, 0.0, uv.y < 0.0 ? 1.0 : 0.0) : s;
  }

  vec3 safe(vec3 c) {
    return any(isnan(c)) || any(isinf(c)) ? vec3(0.0) : clamp(c, 0.0, 16.0);
  }

  float hash11(float p) {
    p = fract(p * 0.1031);
    p *= p + 33.33;
    p *= p + p;
    return fract(p);
  }

  float hash31(vec3 p) {
    p = fract(p * 0.1031);
    p += dot(p, p.zyx + 31.32);
    return fract((p.x + p.y) * p.z);
  }

  vec3 applyFog(vec3 color, vec3 world) {
    vec3 ray = world - cameraPosition;
    float dist = length(ray);
    vec3 dir = ray / max(dist, 1e-3);
    float b = 1.0 / uFogFalloff;
    float k = dir.y * b;
    float column = abs(k) > 1e-5 ? (1.0 - exp(-dist * k)) / k : dist;
    float smog = uSmogDensity * exp(-max(cameraPosition.y, 0.0) * b) * column;
    float amount = 1.0 - exp(-(smog + dist * uFogDensity));

    float lowness = exp(-max(world.y, 0.0) / (uFogFalloff * 1.6));
    vec3 fogColor = mix(uFogHigh, uFogLow, lowness);
    fogColor += uSodium * lightAt(world).g * lowness * 0.22 * uHazeTint;
    return mix(color, fogColor, clamp(amount, 0.0, 1.0));
  }

  vec3 faceNormal(vec3 world) {
    vec3 c = cross(dFdx(world), dFdy(world));
    float len = length(c);
    if (!(len > 1e-10)) return vec3(0.0, 1.0, 0.0);
    vec3 n = c / len;
    return dot(n, cameraPosition - world) < 0.0 ? -n : n;
  }
`;

export const buildingVertex = /* glsl */ `
  #include <common>
  #include <logdepthbuf_pars_vertex>
  uniform float uQuant;
  attribute float bid;
  varying vec3 vWorld;
  varying float vBid;
  void main() {
    vec4 w = modelMatrix * vec4(position * uQuant, 1.0);
    vWorld = w.xyz;
    vBid = bid;
    gl_Position = projectionMatrix * viewMatrix * w;
    #include <logdepthbuf_vertex>
  }
`;

export const buildingFragment = /* glsl */ `
  ${common}
  uniform vec3 uWall;
  uniform vec3 uRoof;
  uniform vec3 uWarm;
  uniform vec3 uCool;
  uniform vec3 uUplight;
  uniform float uUplightHeight;
  uniform float uWindows;
  uniform vec2 uCell;
  uniform float uDark[4];
  uniform float uTower;
  uniform vec2 uTowerAxis;
  uniform vec3 uTowerColor;
  uniform vec3 uTowerRing;
  varying vec3 vWorld;
  varying float vBid;

  bool darkStructure() {
    for (int i = 0; i < 4; i++) {
      if (abs(vBid - uDark[i]) < 0.5) return true;
    }
    return false;
  }

  vec3 windowLight(vec3 n) {
    vec3 t = normalize(vec3(-n.z, 0.0, n.x));
    vec2 uv = vec2(dot(vWorld.xz, t.xz), vWorld.y) / uCell;
    vec2 cell = floor(uv);
    vec2 f = fract(uv);

    float occupancy = mix(0.05, 0.34, hash11(vBid * 7.13));
    float floorBias = hash31(vec3(cell.y, vBid, 3.7)) - 0.5;
    float r = hash31(vec3(cell, vBid));
    float flicker = step(0.997, hash31(vec3(cell, floor(uTime * 0.05 + r * 20.0))));
    float lit = step(r, occupancy + floorBias * 0.5);
    lit = abs(lit - flicker);

    float pane = step(0.18, f.x) * step(f.x, 0.82) * step(0.28, f.y) * step(f.y, 0.86);
    float tone = hash31(vec3(cell.yx, vBid + 11.0));
    vec3 tint = mix(uWarm, uCool, step(0.78, tone)) * mix(0.55, 1.25, hash31(vec3(cell, vBid + 5.0)));

    vec2 fw = fwidth(uv);
    float far = smoothstep(0.25, 0.9, max(fw.x, fw.y));
    float near = lit * pane;
    float avg = occupancy * 0.2;
    float ground = step(vWorld.y, uCell.y * 1.2);
    return tint * mix(near, avg, far) * (1.0 - ground);
  }

  float band(float y, float lo, float hi) {
    return step(lo, y) * step(y, hi);
  }

  float rings(float y, float spacing, float width) {
    float f = fract(y / spacing);
    return smoothstep(0.5 - width, 0.5, f) - smoothstep(0.5, 0.5 + width, f);
  }

  vec3 towerLight(vec3 n) {
    float y = vWorld.y;
    vec3 view = normalize(cameraPosition - vWorld);
    float rim = pow(1.0 - abs(dot(n, view)), 2.4);
    float wash = 0.1 + 0.9 * rim;

    vec3 light = vec3(0.0);
    light += uTowerColor * wash * band(y, 8.0, 330.0) * mix(0.45, 1.0, y / 330.0);
    light += uTowerColor * wash * 0.6 * band(y, 372.0, 440.0);

    float pod = band(y, 330.0, 372.0);
    light += uTowerColor * 0.2 * pod;
    light += uTowerRing * rings(y - 330.0, 4.2, 0.12) * pod;

    float skypod = band(y, 440.0, 453.0);
    light += uTowerRing * 0.8 * rings(y - 440.0, 4.0, 0.14) * skypod;

    float mast = band(y, 453.0, 560.0);
    light += uTowerColor * (0.2 + 0.5 * rim) * mast;
    float beacon = smoothstep(0.55, 1.0, sin(uTime * 2.1) * 0.5 + 0.5);
    light += vec3(1.4, 0.07, 0.05) * beacon * step(548.0, y);
    return light;
  }

  void main() {
    #include <logdepthbuf_fragment>
    vec3 n = faceNormal(vWorld);
    bool wall = abs(n.y) < 0.35;
    vec3 base = wall ? uWall : uRoof;
    float sky = 0.5 + 0.5 * n.y;
    vec3 color = base * (0.6 + 0.4 * sky);

    float street = lightAt(vWorld).g;
    float up = exp(-max(vWorld.y, 0.0) / uUplightHeight);
    color += uUplight * up * (0.15 + 1.8 * street) * (wall ? 1.0 : 0.25);
    float below = max(-n.y, 0.0) * exp(-max(vWorld.y, 0.0) / 45.0);
    color += uUplight * below * (0.3 + 3.0 * street);

    if (abs(vBid - uTower) < 0.5) {
      vec2 fromAxis = vWorld.xz - uTowerAxis;
      color += towerLight(normalize(vec3(fromAxis.x, 0.0, fromAxis.y)));
    }
    else if (wall && uWindows > 0.5 && !darkStructure()) color += windowLight(n);

    gl_FragColor = vec4(safe(applyFog(color, vWorld)), 1.0);
    #include <tonemapping_fragment>
    #include <colorspace_fragment>
  }
`;

export const groundVertex = /* glsl */ `
  #include <common>
  #include <logdepthbuf_pars_vertex>
  varying vec3 vWorld;
  void main() {
    vec4 w = modelMatrix * vec4(position, 1.0);
    vWorld = w.xyz;
    gl_Position = projectionMatrix * viewMatrix * w;
    #include <logdepthbuf_vertex>
  }
`;

export const groundFragment = /* glsl */ `
  ${common}
  uniform vec3 uGround;
  uniform vec3 uWater;
  uniform float uStreet;
  varying vec3 vWorld;

  vec3 railSignals(vec2 p, float rail) {
    vec2 cell = floor(p / 26.0);
    vec2 f = fract(p / 26.0) - 0.5;
    float h = hash31(vec3(cell, 4.1));
    float dot_ = smoothstep(0.035, 0.0, length(f));
    float on = step(0.86, h) * step(0.6, rail);
    vec3 tint = h > 0.95 ? vec3(0.2, 1.4, 0.5) : vec3(1.6, 0.12, 0.08);
    return tint * dot_ * on;
  }

  vec3 waterColor(vec4 L) {
    float t = uTime;
    float ripple = sin(vWorld.x * 0.9 + 2.0 * sin(vWorld.z * 0.35 + t * 0.6) + t * 1.1);
    float detail = 1.0 - smoothstep(0.3, 1.2, fwidth(vWorld.x * 0.9) + fwidth(vWorld.z * 0.35));
    float streak = pow(0.5 + 0.5 * ripple, 12.0) * detail;
    float shore = L.g;
    return uWater + uSodium * shore * (0.05 + 0.45 * streak) * 0.3;
  }

  float lampPools(vec2 p) {
    vec2 cell = floor(p / 30.0);
    float pools = 0.0;
    for (int j = -1; j <= 1; j++) {
      for (int i = -1; i <= 1; i++) {
        vec2 c = cell + vec2(float(i), float(j));
        vec2 centre = (c + 0.25 + 0.5 * vec2(hash31(vec3(c, 1.3)), hash31(vec3(c, 2.9)))) * 30.0;
        float d = length(p - centre) / 11.0;
        pools += exp(-d * d * 2.5);
      }
    }
    return pools;
  }

  void main() {
    #include <logdepthbuf_fragment>
    vec4 L = lightAt(vWorld);
    float pools = lampPools(vWorld.xz);
    vec3 land = uGround + uSodium * uStreet * (L.r * (0.025 + 0.32 * pools) + L.g * 0.04);
    land *= 1.0 - 0.8 * L.b;
    land += railSignals(vWorld.xz, L.b);
    vec3 color = mix(land, waterColor(L), smoothstep(0.3, 0.7, L.a));
    gl_FragColor = vec4(safe(applyFog(color, vWorld)), 1.0);
    #include <tonemapping_fragment>
    #include <colorspace_fragment>
  }
`;

export const beaconVertex = /* glsl */ `
  #include <common>
  #include <logdepthbuf_pars_vertex>
  uniform float uTime;
  uniform float uPixelRatio;
  uniform float uReach;
  uniform float uSteady;
  attribute float phase;
  attribute float towerHeight;
  attribute float corner;
  varying vec3 vWorld;
  varying float vPulse;
  varying float vVisible;
  void main() {
    vec4 w = modelMatrix * vec4(position, 1.0);
    vWorld = w.xyz;
    float cycle = fract(uTime * 0.5 + phase);
    vPulse = mix(smoothstep(0.0, 0.06, cycle) * (1.0 - smoothstep(0.32, 0.5, cycle)), 0.6, uSteady);

    float reach = uReach * (0.35 + (towerHeight - 90.0) / 90.0) * (corner > 0.5 ? 0.45 : 1.0);
    float dist = length(cameraPosition - w.xyz);
    float visible = 1.0 - smoothstep(reach * 0.75, reach, dist);
    vPulse *= visible;
    vVisible = visible;

    vec4 view = viewMatrix * w;
    gl_Position = projectionMatrix * view;
    gl_PointSize = visible > 0.001 ? clamp(1400.0 / -view.z, 3.5, 12.0) * uPixelRatio : 0.0;
    #include <logdepthbuf_vertex>
  }
`;

export const beaconFragment = /* glsl */ `
  ${common}
  uniform vec3 uBeacon;
  varying float vPulse;
  varying float vVisible;
  varying vec3 vWorld;
  void main() {
    #include <logdepthbuf_fragment>
    float d = length(gl_PointCoord - 0.5) * 2.0;
    float core = smoothstep(1.0, 0.0, d);
    core *= core;
    vec3 glow = uBeacon * core * (0.12 * vVisible + vPulse);
    float keep = exp(-length(cameraPosition - vWorld) * 0.0001);
    gl_FragColor = vec4(safe(glow * keep), 1.0);
  }
`;

export const trafficVertex = /* glsl */ `
  #include <common>
  #include <logdepthbuf_pars_vertex>
  uniform float uPixelRatio;
  attribute vec3 direction;
  attribute float fade;
  varying vec3 vWorld;
  varying float vFacing;
  varying float vFade;
  void main() {
    vec4 w = modelMatrix * vec4(position, 1.0);
    vWorld = w.xyz;
    vec3 toCamera = normalize(cameraPosition - w.xyz);
    vFacing = smoothstep(-0.15, 0.15, dot(direction, toCamera));
    vFade = fade;
    vec4 view = viewMatrix * w;
    gl_Position = projectionMatrix * view;
    gl_PointSize = clamp(1400.0 / -view.z, 2.2, 8.0) * uPixelRatio;
    #include <logdepthbuf_vertex>
  }
`;

export const trafficFragment = /* glsl */ `
  ${common}
  uniform vec3 uHead;
  uniform vec3 uTail;
  varying vec3 vWorld;
  varying float vFacing;
  varying float vFade;
  void main() {
    #include <logdepthbuf_fragment>
    float d = length(gl_PointCoord - 0.5) * 2.0;
    float core = smoothstep(1.0, 0.0, d);
    core *= core;
    vec3 color = mix(uTail, uHead, vFacing) * core * vFade;
    float keep = exp(-length(cameraPosition - vWorld) * 0.00015);
    gl_FragColor = vec4(safe(color * keep), 1.0);
  }
`;

export const trainVertex = /* glsl */ `
  #include <common>
  #include <logdepthbuf_pars_vertex>
  varying vec3 vLocal;
  varying vec3 vWorld;
  void main() {
    vLocal = position;
    vec4 w = modelMatrix * instanceMatrix * vec4(position, 1.0);
    vWorld = w.xyz;
    gl_Position = projectionMatrix * viewMatrix * w;
    #include <logdepthbuf_vertex>
  }
`;

export const trainFragment = /* glsl */ `
  ${common}
  uniform vec3 uSteel;
  uniform vec3 uUplight;
  uniform vec3 uWindow;
  varying vec3 vLocal;
  varying vec3 vWorld;

  float rowBand(float y, float lo, float hi) {
    return smoothstep(lo - 0.01, lo, y) * (1.0 - smoothstep(hi, hi + 0.01, y));
  }

  void main() {
    #include <logdepthbuf_fragment>
    vec3 color = uSteel + uUplight * (0.5 + 2.0 * lightAt(vWorld).g);
    if (abs(vLocal.z) > 0.49 && abs(vLocal.x) < 0.47) {
      float f = fract(vLocal.x * 16.0);
      float pane = smoothstep(0.12, 0.18, f) * (1.0 - smoothstep(0.82, 0.88, f));
      float rows = rowBand(vLocal.y, -0.26, -0.06) + rowBand(vLocal.y, 0.1, 0.3);
      float far = smoothstep(0.3, 1.0, fwidth(vLocal.x * 16.0));
      color += uWindow * mix(pane, 0.7, far) * rows;
    }
    gl_FragColor = vec4(safe(applyFog(color, vWorld)), 1.0);
  }
`;

export const craneVertex = /* glsl */ `
  #include <common>
  #include <logdepthbuf_pars_vertex>
  varying vec3 vWorld;
  void main() {
    vec4 w = modelMatrix * vec4(position, 1.0);
    vWorld = w.xyz;
    gl_Position = projectionMatrix * viewMatrix * w;
    #include <logdepthbuf_vertex>
  }
`;

export const craneFragment = /* glsl */ `
  ${common}
  uniform vec3 uSteel;
  uniform vec3 uUplight;
  varying vec3 vWorld;
  void main() {
    #include <logdepthbuf_fragment>
    float lit = exp(-max(vWorld.y, 0.0) / 90.0) * (0.8 + 3.0 * lightAt(vWorld).g);
    vec3 color = uSteel + uUplight * lit * 2.5;
    color *= mix(1.0, 0.5, smoothstep(500.0, 2500.0, length(cameraPosition - vWorld)));
    gl_FragColor = vec4(safe(applyFog(color, vWorld)), 1.0);
  }
`;

export const skyVertex = /* glsl */ `
  varying vec3 vDir;
  void main() {
    vDir = normalize(position);
    vec4 p = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
    gl_Position = p.xyww;
  }
`;

export const skyFragment = /* glsl */ `
  uniform vec3 uHorizon;
  uniform vec3 uZenith;
  varying vec3 vDir;
  void main() {
    float h = clamp(vDir.y, 0.0, 1.0);
    vec3 color = mix(uHorizon, uZenith, pow(smoothstep(0.0, 0.4, h), 0.55));
    gl_FragColor = vec4(color, 1.0);
    #include <tonemapping_fragment>
    #include <colorspace_fragment>
  }
`;

export const gradeShader = {
  uniforms: {
    tDiffuse: { value: null },
    uTime: { value: 0 },
    uResolution: { value: null },
    uDesaturate: { value: 0.22 },
    uContrast: { value: 1.18 },
    uShadowTint: { value: null },
    uVignette: { value: 0.5 },
    uGrain: { value: 0.035 },
  },
  vertexShader: /* glsl */ `
    varying vec2 vUv;
    void main() {
      vUv = uv;
      gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
    }
  `,
  fragmentShader: /* glsl */ `
    uniform sampler2D tDiffuse;
    uniform float uTime;
    uniform vec2 uResolution;
    uniform float uDesaturate;
    uniform float uContrast;
    uniform vec3 uShadowTint;
    uniform float uVignette;
    uniform float uGrain;
    varying vec2 vUv;

    float grain(vec2 p) {
      vec3 q = fract(vec3(p.xyx) * 0.1031);
      q += dot(q, q.yzx + 33.33);
      return fract((q.x + q.y) * q.z);
    }

    void main() {
      vec3 c = texture2D(tDiffuse, vUv).rgb;
      float luma = dot(c, vec3(0.2126, 0.7152, 0.0722));
      c = mix(c, vec3(luma), uDesaturate);
      c = clamp((c - 0.18) * uContrast + 0.18, 0.0, 1.0);
      c = max(c - 0.012, 0.0) / 0.988;
      c += uShadowTint * (1.0 - smoothstep(0.0, 0.25, luma));

      vec2 q = vUv - 0.5;
      q.x *= uResolution.x / uResolution.y;
      c *= 1.0 - uVignette * smoothstep(0.35, 1.05, length(q));

      float g = grain(floor(vUv * uResolution) + floor(fract(uTime * 7.0) * 61.0) * 37.0) - 0.5;
      c += g * uGrain;
      gl_FragColor = vec4(clamp(c, 0.0, 1.0), 1.0);
    }
  `,
};
