// The explainer engine: one 3D stage, step tabs, headlines that come in word by word, a fact card
// per step, a recap checklist and word-by-word captions. A video supplies only scene.js: its copy,
// its cue words and its 3D objects. See README.md in this folder.
//
// Every frame is a pure function of time t, so `vedit html` can seek to any frame and get the same
// picture on every run. Opened in a normal browser (no window.VEDIT), the page plays in real time.
import * as THREE from './vendor/three.module.js';

export { THREE };

export const clamp = (x, a = 0, b = 1) => Math.min(b, Math.max(a, x));
// 0 before a, 1 after a + d, linear between.
export const prog = (t, a, d) => clamp((t - a) / d);
export const outCubic = (x) => 1 - Math.pow(1 - x, 3);
export const outBack = (x) => { const c1 = 1.6, c3 = c1 + 1; return 1 + c3 * Math.pow(x - 1, 3) + c1 * Math.pow(x - 1, 2); };
export const inOut = (x) => (x < 0.5 ? 4 * x * x * x : 1 - Math.pow(-2 * x + 2, 3) / 2);
export const lerp = (a, b, x) => a + (b - a) * x;
// 0 before a, eases in to 1, eases back out to 0 from b. Use it for anything that comes and goes.
export const span = (t, a, b, din = 0.5, dout = 0.45) => outCubic(prog(t, a, din)) * (1 - inOut(prog(t, b, dout)));

const W = 1080, H = 1920;
const $ = (s) => document.querySelector(s);
const el = (tag, cls, html) => { const e = document.createElement(tag); if (cls) e.className = cls; if (html != null) e.innerHTML = html; return e; };
const norm = (w) => w.toLowerCase().replace(/[^a-z0-9]/g, '');

export function explainer(def) {
  const V = window.VEDIT || null;
  const DUR = V ? V.duration : (def.duration || 30);
  const n = def.steps.length;

  // Theme: CSS variables from scene.js, then from script.json's html.theme, which wins.
  const theme = { ...(def.theme || {}), ...((V && V.theme) || {}) };
  for (const [k, v] of Object.entries(theme)) document.documentElement.style.setProperty(`--${k}`, v);
  const css = (name) => new THREE.Color(getComputedStyle(document.documentElement).getPropertyValue(`--${name}`).trim());

  // ---------------------------------------------------------------------------- timing

  let scenes;
  if (V && V.scenes && V.scenes.length) {
    if (V.scenes.length !== n) throw new Error(`scene.js has ${n} steps but script.json has ${V.scenes.length} scenes`);
    scenes = V.scenes;
  } else {
    const starts = def.starts || def.steps.map((_, i) => (i * DUR) / n);
    scenes = def.steps.map((s, i) => ({ id: s.id, start: starts[i], end: starts[i + 1] ?? DUR }));
  }
  const T = scenes.map((s) => s.start);
  const END = (i) => (i + 1 < T.length ? T[i + 1] : DUR);
  const words = (V && V.words) || [];
  const stepAt = (t) => { let i = 0; T.forEach((s, k) => { if (t >= s - 1e-6) i = k; }); return i; };

  // When the narration says `phrase` in step i. Without the words (a plain browser, or a phrase
  // the voice doesn't say) it falls back to `offset` seconds into the step.
  function cue(i, phrase, offset = 0.6) {
    const ws = words.filter((w) => w.scene === scenes[i].id);
    const want = phrase.split(/\s+/).map(norm);
    for (let k = 0; k + want.length <= ws.length; k++) {
      if (want.every((x, j) => norm(ws[k + j].w) === x)) return ws[k].s;
    }
    return T[i] + offset;
  }
  const C = def.cues ? def.cues(cue, T, DUR) : {};

  // ---------------------------------------------------------------------------- page chrome

  if (def.chip != null) $('#chip').textContent = def.chip;
  if (def.topic != null) $('#topic').textContent = def.topic;
  if (def.note != null) $('#note').textContent = def.note;

  const tabs = def.steps.map((s) => {
    const tab = el('div', 'tab', s.tab);
    const bar = el('div', 'bar'); const fill = el('div', 'fill');
    bar.appendChild(fill); tab.appendChild(bar); $('#tabs').appendChild(tab);
    return { tab, fill };
  });

  // A word starting with * gets the step's accent colour.
  const heads = def.steps.map((s) => {
    const box = el('div', 'step');
    const label = el('div', 'label', s.label);
    const h1 = el('h1'); h1.style.setProperty('--accent', s.accent);
    const ws = s.head.map((w, j) => {
      const node = el('span', 'w' + (w.startsWith('*') ? ' hl' : ''), w.replace('*', ''));
      h1.appendChild(node);
      if (j < s.head.length - 1) h1.appendChild(document.createTextNode(' '));
      return node;
    });
    const sub = el('p', 'sub', s.sub);
    box.append(label, h1, sub); $('#heads').appendChild(box);
    return { box, label, ws, sub };
  });

  // Row values type out. A row's third field colours its value: ok, warn or bad.
  const cards = def.steps.map((s) => {
    const card = el('div', 'card');
    const p = el('p', null, s.card.p);
    const rows = el('div', 'rows');
    const vals = (s.card.rows || []).map(([k, v, cls]) => {
      const row = el('div', 'row'); const val = el('span', cls || '', '');
      row.append(el('span', null, k), val); rows.appendChild(row);
      return { val, text: v };
    });
    card.append(p, rows); $('#cards').appendChild(card);
    return { card, p, vals };
  });

  let recap = null, recapItems = [], recapAt = Infinity, ticks = [];
  if (def.recap) {
    recap = el('div', 'card recap');
    recapItems = def.recap.items.map((txt) => {
      const item = el('div', 'item'); item.append(el('span', 'tick', '✓'), el('span', null, txt));
      recap.appendChild(item); return item;
    });
    $('#cards').appendChild(recap);
    recapAt = def.recap.at(C, T, DUR);
    ticks = def.recap.ticks(C, T, DUR);
  }

  // Captions: groups of up to three words, broken at punctuation, pauses and scene changes.
  const groups = [];
  {
    let cur = [];
    words.forEach((w, k) => {
      cur.push(w);
      const next = words[k + 1];
      const brk = !next || /[.,!?;:]$/.test(w.w) || cur.length >= 3 || next.s - w.e > 0.35 || next.scene !== w.scene;
      if (brk) { groups.push(cur); cur = []; }
    });
  }
  const caption = $('#caption');
  let lastCaption = '';

  function setStyle(node, o, x = 0, y = 0, s = 1) {
    node.style.opacity = o.toFixed(3);
    node.style.transform = `translate(${x.toFixed(1)}px, ${y.toFixed(1)}px) scale(${s.toFixed(4)})`;
  }

  function updateUI(t) {
    const i = stepAt(t);
    tabs.forEach(({ tab, fill }, k) => {
      const f = k < i ? 1 : k === i ? prog(t, T[k], END(k) - T[k]) : 0;
      fill.style.width = (f * 100).toFixed(2) + '%';
      tab.classList.toggle('active', k === i);
    });

    // The old headline rises and fades while the new one comes in word by word.
    heads.forEach((h, k) => {
      const a = T[k] + (k === 0 ? 0.15 : 0.05);
      const out = k + 1 < T.length ? prog(t, T[k + 1] - 0.18, 0.32) : 0;
      const ox = inOut(out);
      const lab = outCubic(prog(t, a, 0.4));
      setStyle(h.label, lab * (1 - ox), 0, (1 - lab) * 16 - ox * 20);
      h.ws.forEach((w, j) => {
        const e = outCubic(prog(t, a + 0.06 + j * 0.07, 0.5));
        setStyle(w, e * (1 - ox), 0, (1 - e) * 42 - ox * 26);
      });
      const se = outCubic(prog(t, a + 0.2 + h.ws.length * 0.07, 0.5));
      setStyle(h.sub, se * (1 - ox), 0, (1 - se) * 18 - ox * 20);
    });

    cards.forEach((c, k) => {
      const a = T[k] + 0.35;
      const b = k === n - 1 && recap ? recapAt - 0.2 : END(k) - 0.12;
      const e = outCubic(prog(t, a, 0.55));
      const x = inOut(prog(t, b, 0.35));
      setStyle(c.card, e * (1 - x), (1 - e) * 70 - x * 70, 0);
      c.vals.forEach((v, r) => {
        const m = Math.round(v.text.length * prog(t, a + 0.45 + r * 0.3, 0.45));
        v.val.textContent = v.text.slice(0, m);
      });
    });
    if (recap) {
      const re = outCubic(prog(t, recapAt, 0.5));
      setStyle(recap, re, (1 - re) * 70, 0);
      recapItems.forEach((item, k) => item.classList.toggle('done', t >= ticks[k]));
    }

    let g = null;
    for (let k = 0; k < groups.length; k++) {
      const gs = groups[k][0].s - 0.08;
      const ge = k + 1 < groups.length ? Math.min(groups[k + 1][0].s - 0.08, groups[k].at(-1).e + 0.6) : groups[k].at(-1).e + 0.6;
      if (t >= gs && t < ge) { g = groups[k]; break; }
    }
    const html = g ? g.map((w) => `<span class="${t >= w.s - 0.05 && t < w.e + 0.08 ? 'now' : t < w.s ? 'later' : ''}">${w.w.toUpperCase()}</span>`).join(' ') : '';
    if (html !== lastCaption) { caption.innerHTML = html; lastCaption = html; }
    caption.style.opacity = g ? '1' : '0';
  }

  // ---------------------------------------------------------------------------- 3D stage

  const canvas = $('#stage');
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true, preserveDrawingBuffer: true });
  renderer.setPixelRatio(window.devicePixelRatio || 1);
  renderer.setSize(W, H, false);
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFSoftShadowMap;
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.15;

  const scene = new THREE.Scene();
  const FRUSTUM_H = 19.2;
  const camera = new THREE.OrthographicCamera(-FRUSTUM_H * W / H / 2, FRUSTUM_H * W / H / 2, FRUSTUM_H / 2, -FRUSTUM_H / 2, 0.1, 200);
  // The stage's centre sits at 41% of the frame height, between the headline and the fact card.
  camera.setViewOffset(W, H, 0, Math.round((0.5 - 0.41) * H), W, H);

  scene.add(new THREE.HemisphereLight(css('light-sky'), css('light-ground'), 1.1));
  const sun = new THREE.DirectionalLight(0xffffff, 2.2);
  sun.position.set(6, 12, 5);
  sun.castShadow = true;
  sun.shadow.mapSize.set(2048, 2048);
  Object.assign(sun.shadow.camera, { left: -9, right: 9, top: 9, bottom: -9, near: 1, far: 40 });
  sun.shadow.radius = 6;
  scene.add(sun);
  const rim = new THREE.DirectionalLight(css('light-rim'), 1.0);
  rim.position.set(-8, 5, -6);
  scene.add(rim);

  const mat = (color, o = {}) => new THREE.MeshStandardMaterial({ color, roughness: 0.55, metalness: 0.05, ...o });
  const glowMat = (color, o = {}) => new THREE.MeshBasicMaterial({ color, transparent: true, ...o });
  const shadowy = (m) => { m.castShadow = true; m.receiveShadow = true; return m; };
  const v3 = (x, y, z) => new THREE.Vector3(x, y, z);

  const glowTex = (() => {
    const c = document.createElement('canvas'); c.width = c.height = 128;
    const g = c.getContext('2d'); const r = g.createRadialGradient(64, 64, 0, 64, 64, 64);
    r.addColorStop(0, 'rgba(255,255,255,1)'); r.addColorStop(0.25, 'rgba(255,255,255,0.45)'); r.addColorStop(1, 'rgba(255,255,255,0)');
    g.fillStyle = r; g.fillRect(0, 0, 128, 128);
    const tex = new THREE.CanvasTexture(c); tex.colorSpace = THREE.SRGBColorSpace; return tex;
  })();
  // A soft additive halo; set .material.opacity to fade it.
  const glow = (color, size) => {
    const s = new THREE.Sprite(new THREE.SpriteMaterial({ map: glowTex, color, blending: THREE.AdditiveBlending, transparent: true, depthWrite: false }));
    s.scale.set(size, size, 1); return s;
  };
  // A cylinder from a to b, for beams and links.
  function beam(a, b, r, material) {
    const dir = new THREE.Vector3().subVectors(b, a);
    const m = new THREE.Mesh(new THREE.CylinderGeometry(r, r, dir.length(), 10), material);
    m.position.copy(a).addScaledVector(dir, 0.5);
    m.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), dir.clone().normalize());
    return m;
  }

  // The round platform everything stands on.
  const R = (def.floor && def.floor.radius) || 5.0;
  const floor = shadowy(new THREE.Mesh(new THREE.CylinderGeometry(R, R + 0.15, 0.3, 64), mat(css('floor'), { roughness: 0.85 })));
  floor.position.y = -0.15; scene.add(floor);
  const floorRing = new THREE.Mesh(new THREE.TorusGeometry(R + 0.05, 0.03, 8, 128), glowMat(css('floor-edge'), { opacity: 0.35 }));
  floorRing.rotation.x = Math.PI / 2; floorRing.position.y = 0.01; scene.add(floorRing);
  const grid = new THREE.GridHelper(R * 1.92, 20, css('grid'), css('grid-minor'));
  grid.position.y = 0.012; grid.material.transparent = true; grid.material.opacity = 0.35; scene.add(grid);

  // Low-poly props that most tech explainers need. Each returns a group at the origin, standing on y = 0.
  const props = {
    lock(bodyColor, shackleColor, s = 1) {
      const g = new THREE.Group();
      const body = shadowy(new THREE.Mesh(new THREE.BoxGeometry(2.2, 1.8, 0.95), mat(bodyColor)));
      body.position.y = 0.9; g.add(body);
      const shackleMat = mat(shackleColor, { metalness: 0.6, roughness: 0.3 });
      const arc = shadowy(new THREE.Mesh(new THREE.TorusGeometry(0.72, 0.17, 18, 48, Math.PI), shackleMat));
      arc.position.y = 2.35; g.add(arc);
      for (const x of [-0.72, 0.72]) {
        const leg = shadowy(new THREE.Mesh(new THREE.CylinderGeometry(0.17, 0.17, 0.55, 18), shackleMat));
        leg.position.set(x, 2.08, 0); g.add(leg);
      }
      const holeMat = mat(0x0a1430, { roughness: 0.9 });
      const hole = new THREE.Mesh(new THREE.CylinderGeometry(0.17, 0.17, 0.06, 24), holeMat);
      hole.rotation.x = Math.PI / 2; hole.position.set(0, 1.05, 0.48); g.add(hole);
      const slot = new THREE.Mesh(new THREE.BoxGeometry(0.13, 0.36, 0.06), holeMat);
      slot.position.set(0, 0.82, 0.48); g.add(slot);
      g.scale.setScalar(s);
      return { g, body };
    },
    chip(color) {
      const g = new THREE.Group();
      const base = shadowy(new THREE.Mesh(new THREE.BoxGeometry(1.7, 0.36, 1.7), mat(0x18224a, { metalness: 0.4, roughness: 0.4 })));
      base.position.y = 0.18; g.add(base);
      const top = new THREE.Mesh(new THREE.BoxGeometry(1.1, 0.06, 1.1), glowMat(color));
      top.position.y = 0.39; g.add(top);
      for (let k = 0; k < 5; k++) for (const side of [0, 1, 2, 3]) {
        const pin = new THREE.Mesh(new THREE.BoxGeometry(0.1, 0.06, 0.28), mat(0xc9d6ff, { metalness: 0.8, roughness: 0.25 }));
        const o = -0.6 + k * 0.3;
        if (side === 0) pin.position.set(o, 0.12, 0.98); else if (side === 1) pin.position.set(o, 0.12, -0.98);
        else { pin.rotation.y = Math.PI / 2; pin.position.set(side === 2 ? 0.98 : -0.98, 0.12, o); }
        g.add(pin);
      }
      const halo = glow(color, 3.0); halo.position.y = 0.6; g.add(halo);
      return { g, glow: halo };
    },
    laptop(screenColor) {
      const g = new THREE.Group();
      const shell = mat(0xc9d2e8, { metalness: 0.5, roughness: 0.35 });
      const base = shadowy(new THREE.Mesh(new THREE.BoxGeometry(2.0, 0.1, 1.4), shell));
      base.position.y = 0.05; g.add(base);
      const lid = new THREE.Group(); lid.position.set(0, 0.1, -0.68); lid.rotation.x = -0.28; g.add(lid);
      const back = shadowy(new THREE.Mesh(new THREE.BoxGeometry(2.0, 1.35, 0.07), shell));
      back.position.y = 0.67; lid.add(back);
      const screen = new THREE.Mesh(new THREE.PlaneGeometry(1.82, 1.15), glowMat(screenColor, { opacity: 0.95 }));
      screen.position.set(0, 0.69, 0.04); lid.add(screen);
      return { g, screen };
    },
    server(ledColor, units = 3) {
      const g = new THREE.Group();
      const leds = [];
      for (let k = 0; k < units; k++) {
        const u = shadowy(new THREE.Mesh(new THREE.BoxGeometry(1.5, 0.5, 1.2), mat(0x1c2a5c, { metalness: 0.35, roughness: 0.45 })));
        u.position.y = 0.27 + k * 0.56; g.add(u);
        const led = new THREE.Mesh(new THREE.BoxGeometry(0.9, 0.06, 0.02), glowMat(ledColor));
        led.position.set(-0.1, 0.27 + k * 0.56, 0.61); g.add(led); leds.push(led);
      }
      return { g, leds };
    },
    // A plain block with a glowing cap: an organisation, a device, a node. Never a logo.
    block(capColor, w = 0.55, h = 0.85) {
      const g = new THREE.Group();
      const box = shadowy(new THREE.Mesh(new THREE.BoxGeometry(w, h, w), mat(0x1c2a5c, { metalness: 0.3, roughness: 0.5 })));
      box.position.y = h / 2 + 0.005; g.add(box);
      const cap = new THREE.Mesh(new THREE.BoxGeometry(w, 0.06, w), glowMat(capColor)); cap.position.y = h + 0.03; g.add(cap);
      return { g, cap };
    },
  };

  // ---------------------------------------------------------------------------- labels

  // A card pinned to a 3D point. `at(t)` gives the point, `show(t)` its visibility from 0 to 1.
  const labelsBox = $('#labels');
  const labels = [];
  function label({ title, sub, color = 'var(--blue)', at, show, badge = false }) {
    const node = el('div', 'lab' + (badge ? ' badge' : ''), `<b>${title}</b>${sub ? `<i>${sub}</i>` : ''}`);
    node.style.setProperty('--c', color);
    labelsBox.appendChild(node);
    labels.push({ node, at, show });
  }
  const tmp = new THREE.Vector3();
  function updateLabels(t) {
    for (const l of labels) {
      const e = clamp(l.show(t));
      if (e <= 0.001) { l.node.style.opacity = '0'; continue; }
      tmp.copy(l.at(t)).project(camera);
      const x = (tmp.x + 1) / 2 * W, y = (1 - tmp.y) / 2 * H;
      l.node.style.left = `${x.toFixed(1)}px`;
      l.node.style.top = `${y.toFixed(1)}px`;
      const s = lerp(0.9, 1, outBack(e));
      l.node.style.opacity = e.toFixed(3);
      l.node.style.transform = `translate(-50%, -100%) translateY(${((1 - e) * 14).toFixed(1)}px) scale(${s.toFixed(4)})`;
    }
  }

  // ---------------------------------------------------------------------------- camera

  // One framing per step. The camera eases to the next one over 1.15 s and always drifts a little.
  const frames = def.frames.map((f) => ({ target: v3(...f.target), zoom: f.zoom }));
  if (frames.length !== n) throw new Error(`scene.js needs one camera framing per step: ${frames.length} for ${n} steps`);
  const camTarget = new THREE.Vector3();
  function updateCamera(t) {
    const i = stepAt(t);
    let a = frames[i];
    const b = frames[i];
    let f = 1;
    if (i > 0) { a = frames[i - 1]; f = inOut(prog(t, T[i] - 0.2, 1.15)); }
    camTarget.copy(a.target).lerp(b.target, f);
    camera.zoom = lerp(a.zoom, b.zoom, f) * (1 + 0.025 * Math.sin(t * 0.35));
    const az = Math.PI / 4 + 0.16 * Math.sin(t * 0.19) - 0.05;
    const elev = 0.56 + 0.03 * Math.sin(t * 0.27);
    const d = 40;
    camera.position.set(camTarget.x + d * Math.cos(elev) * Math.cos(az), camTarget.y + d * Math.sin(elev), camTarget.z + d * Math.cos(elev) * Math.sin(az));
    camera.lookAt(camTarget);
    camera.updateProjectionMatrix();
  }

  // ---------------------------------------------------------------------------- run

  const stage = { THREE, scene, camera, C, T, END, DUR, stepAt, mat, glowMat, shadowy, glow, beam, v3, css, props, label };
  const update = def.build(stage);

  function render(t) {
    updateCamera(t);
    update(t);
    renderer.render(scene, camera);
    updateLabels(t);
    updateUI(t);
  }

  window.__vedit_render = render;
  render(0);

  if (!V) {
    const t0 = performance.now();
    const loop = () => { render(((performance.now() - t0) / 1000) % DUR); requestAnimationFrame(loop); };
    requestAnimationFrame(loop);
  }
}
