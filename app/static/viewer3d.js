// 3D views drawn in the browser, so the Pi only sends files. three.js (vendor/three.min.js) loads the first
// time a view opens.
//   plateView(): a 3D model on the printer's plate before slicing. Drag it to move it; turn, lay flat, resize.
//                state().m and state().c go to the server, which does the same sums (app/slicer/models.py
//                place_mesh) before OrcaSlicer slices it.
//   layerView(): a sliced G-code file layer by layer. Layers come from /api/slicer/preview in small batches,
//                and only the layers shown are fetched (fewer on a phone).
import { t } from "./i18n.js";
import { api, esc, icon } from "./ui.js";
import { softView } from "./viewer-soft.js";

let THREE = null;
const three = async () => (THREE ||= await import("./vendor/three.min.js"));
const css = (name, fallback) => getComputedStyle(document.documentElement).getPropertyValue(name).trim() || fallback;
const phone = () => matchMedia("(pointer: coarse)").matches;

/** Can this browser draw with WebGL? (Off when hardware acceleration is off, on some remote desktops, ...) */
export function hasWebGL() {
  try {
    const c = document.createElement("canvas");
    const gl = c.getContext("webgl2") || c.getContext("webgl");
    gl?.getExtension("WEBGL_lose_context")?.loseContext();
    return !!gl;
  } catch { return false; }
}

async function fetchModel(url, name) {
  const r = await fetch(url, { credentials: "same-origin" });
  if (!r.ok) throw new Error(`${r.status} ${r.statusText}`.trim());
  return parseModel(await r.arrayBuffer(), name);
}

// ---------------------------------------------------------------- reading STL / OBJ
/** Float32Array of triangle corners (x, y, z, nine numbers a triangle). Throws on files it can't read. */
export function parseModel(buf, name) {
  if (/\.obj$/i.test(name)) return parseObj(new TextDecoder().decode(buf));
  const dv = new DataView(buf);
  if (buf.byteLength >= 84) {
    const n = dv.getUint32(80, true);
    if (84 + n * 50 === buf.byteLength) {
      const out = new Float32Array(n * 9);
      for (let i = 0, o = 84; i < n; i++, o += 50) for (let k = 0; k < 9; k++) out[i * 9 + k] = dv.getFloat32(o + 12 + k * 4, true);
      return out;
    }
  }
  const text = new TextDecoder().decode(buf);
  const nums = [];
  const re = /vertex\s+(\S+)\s+(\S+)\s+(\S+)/g;
  for (let m; (m = re.exec(text));) nums.push(+m[1], +m[2], +m[3]);
  if (!nums.length || nums.length % 9) throw new Error("unreadable STL");
  return new Float32Array(nums);
}

function parseObj(text) {
  const v = [], out = [];
  for (const line of text.split("\n")) {
    if (line.startsWith("v ")) { const p = line.trim().split(/\s+/); v.push([+p[1], +p[2], +p[3]]); }
    else if (line.startsWith("f ")) {
      const idx = line.trim().split(/\s+/).slice(1).map((s) => { const i = parseInt(s, 10); return i > 0 ? i - 1 : v.length + i; });
      for (let k = 1; k < idx.length - 1; k++) {
        const a = v[idx[0]], b = v[idx[k]], c = v[idx[k + 1]];
        if (a && b && c) out.push(...a, ...b, ...c);
      }
    }
  }
  if (!out.length) throw new Error("unreadable OBJ");
  return new Float32Array(out);
}

// ---------------------------------------------------------------- 3x3 sums, row by row (like the server)
const I3 = () => [1, 0, 0, 0, 1, 0, 0, 0, 1];
const mul3 = (a, b) => [0, 1, 2].flatMap((r) => [0, 1, 2].map((c) => a[r * 3] * b[c] + a[r * 3 + 1] * b[3 + c] + a[r * 3 + 2] * b[6 + c]));
function turn(axis, deg) {
  const r = deg * Math.PI / 180, c = Math.round(Math.cos(r) * 1e12) / 1e12, s = Math.round(Math.sin(r) * 1e12) / 1e12;
  if (axis === "x") return [1, 0, 0, 0, c, -s, 0, s, c];
  if (axis === "y") return [c, 0, s, 0, 1, 0, -s, 0, c];
  return [c, -s, 0, s, c, 0, 0, 0, 1];
}

/** Corners of the model after the turn and size m (before moving): [min, max]. */
function extent(pos, m) {
  const lo = [Infinity, Infinity, Infinity], hi = [-Infinity, -Infinity, -Infinity];
  for (let i = 0; i < pos.length; i += 3) {
    const x = pos[i], y = pos[i + 1], z = pos[i + 2];
    const X = m[0] * x + m[1] * y + m[2] * z, Y = m[3] * x + m[4] * y + m[5] * z, Z = m[6] * x + m[7] * y + m[8] * z;
    if (X < lo[0]) lo[0] = X; if (X > hi[0]) hi[0] = X;
    if (Y < lo[1]) lo[1] = Y; if (Y > hi[1]) hi[1] = Y;
    if (Z < lo[2]) lo[2] = Z; if (Z > hi[2]) hi[2] = Z;
  }
  return [lo, hi];
}

// ---------------------------------------------------------------- the stage both views share
const DEFAULT_BED = [0, 0, 256, 256, 256];

function stage(T, box) {
  const renderer = new T.WebGLRenderer({ antialias: true, alpha: true });
  renderer.setPixelRatio(Math.min(devicePixelRatio || 1, 2));
  box.prepend(renderer.domElement);
  const scene = new T.Scene();
  const camera = new T.PerspectiveCamera(35, 1, 1, 20000);
  camera.up.set(0, 0, 1);
  const controls = new T.OrbitControls(camera, renderer.domElement);
  controls.maxPolarAngle = Math.PI * 0.495;
  scene.add(new T.HemisphereLight(0xffffff, 0x60667a, 1.1));
  const sun = new T.DirectionalLight(0xffffff, 2.4);
  sun.position.set(-0.5, -1, 1.3);
  const back = new T.DirectionalLight(0xffffff, 0.7);
  back.position.set(1, 0.8, 0.4);
  scene.add(sun, back);
  const bedGroup = new T.Group();
  scene.add(bedGroup);
  let raf = 0;
  const render = () => { if (!raf) raf = requestAnimationFrame(() => { raf = 0; renderer.render(scene, camera); }); };
  controls.addEventListener("change", render);
  const resize = () => {
    const w = box.clientWidth, h = box.clientHeight;
    if (!w || !h) return;
    renderer.setSize(w, h);
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
    render();
  };
  const ro = new ResizeObserver(resize);
  ro.observe(box);
  let bed = DEFAULT_BED;

  function setBed(b) {
    bed = b && b[2] > 0 && b[3] > 0 ? b : DEFAULT_BED;
    bedGroup.children.forEach((c) => { c.geometry.dispose(); c.material.dispose(); });
    bedGroup.clear();
    const [x0, y0, w, d] = bed;
    const plate = new T.Mesh(new T.PlaneGeometry(w, d), new T.MeshBasicMaterial({ color: new T.Color(css("--bg-2", "#eceef4")) }));
    plate.position.set(x0 + w / 2, y0 + d / 2, -0.05);
    bedGroup.add(plate);
    const fine = [], edge = [];
    for (let x = Math.ceil(x0 / 10) * 10; x <= x0 + w; x += 10) fine.push(x, y0, 0, x, y0 + d, 0);
    for (let y = Math.ceil(y0 / 10) * 10; y <= y0 + d; y += 10) fine.push(x0, y, 0, x0 + w, y, 0);
    edge.push(x0, y0, 0, x0 + w, y0, 0, x0 + w, y0, 0, x0 + w, y0 + d, 0, x0 + w, y0 + d, 0, x0, y0 + d, 0, x0, y0 + d, 0, x0, y0, 0);
    const lines = (pts, color) => {
      const g = new T.BufferGeometry();
      g.setAttribute("position", new T.Float32BufferAttribute(pts, 3));
      return new T.LineSegments(g, new T.LineBasicMaterial({ color: new T.Color(color) }));
    };
    bedGroup.add(lines(fine, css("--line-2", "#d3d7e2")), lines(edge, css("--ink-3", "#8a90a2")));
    home();
  }

  function home() {
    const [x0, y0, w, d, h] = bed;
    const s = Math.max(w, d, (h || 0) * 0.8);
    controls.target.set(x0 + w / 2, y0 + d / 2, 0);
    camera.position.set(x0 + w / 2 - s * 0.15, y0 + d / 2 - s * 1.55, s * 1.05);
    controls.update();
    render();
  }

  function destroy() {
    ro.disconnect();
    controls.dispose();
    scene.traverse((o) => { o.geometry?.dispose(); o.material?.dispose(); });
    renderer.dispose();
    renderer.forceContextLoss();
    renderer.domElement.remove();
  }
  requestAnimationFrame(resize);
  return { T, renderer, scene, camera, controls, render, setBed, home, destroy, bed: () => bed };
}

const accent = () => css("--accent", "#1597c4");

// ---------------------------------------------------------------- plate view (before slicing)
/**
 * box: an empty element with a size. Returns {state(), setBed(bed), destroy()} once the model is loaded.
 * onChange(state) runs after every change: {m, c, size, fits, changed}.
 */
export async function plateView(box, { url, name, bed, onChange }) {
  box.classList.add("v3d");
  box.innerHTML = `<p class="v3d-wait"><span class="spinner"></span></p>`;
  const [T, first] = await Promise.all([three().catch(() => null), fetchModel(url, name)]);
  let pos = first;
  // no WebGL here: a simpler view drawn on a 2D canvas, so the model is still seen
  const soft = () => {
    const v = softView(box, pos, { bed, onChange });
    return { ...v, load: async (nextUrl, nextName = name) => v.load(await fetchModel(nextUrl, nextName)) };
  };
  if (!T || !hasWebGL()) return soft();
  box.innerHTML = `<div class="v3d-tools">
      <button type="button" class="btn sm" data-a="flat" title="${t("Lay the biggest flat side on the plate")}">${t("Lay flat")}</button>
      <span class="v3d-turn">${icon("rotate")}${["x", "y", "z"].map((a) =>
        `<button type="button" class="btn sm" data-a="${a}" aria-label="${t("Turn 90° around {axis}", { axis: a.toUpperCase() })}">${a.toUpperCase()}</button>`).join("")}</span>
      <label class="v3d-size"><input type="number" min="1" max="10000" step="1" value="100" inputmode="numeric" aria-label="${t("Size")}"><span>%</span></label>
      <button type="button" class="btn sm icon-only" data-a="reset" title="${t("Reset")}" aria-label="${t("Reset")}">${icon("refresh")}</button></div>
    <p class="v3d-note"></p>`;
  let st;
  try { st = stage(T, box); } catch { return soft(); }
  const geometry = (p) => {
    const g = new T.BufferGeometry();
    g.setAttribute("position", new T.BufferAttribute(p, 3));
    g.computeVertexNormals();
    return g;
  };
  const geo = geometry(pos);
  const mat = new T.MeshLambertMaterial({ color: new T.Color(accent()) });
  const mesh = new T.Mesh(geo, mat);
  mesh.matrixAutoUpdate = false;
  st.scene.add(mesh);

  let rot = I3(), scale = 1, center = null, lohi = null, changed = false;
  const note = box.querySelector(".v3d-note");
  const sizeIn = box.querySelector(".v3d-size input");
  const L = () => rot.map((v) => v * scale);
  const bedMid = () => { const [x0, y0, w, d] = st.bed(); return [x0 + w / 2, y0 + d / 2]; };

  function state() {
    const [lo, hi] = lohi;
    const [x0, y0, w, d, h] = st.bed();
    const size = [0, 1, 2].map((i) => hi[i] - lo[i]);
    const fits = size[0] <= w + 0.5 && size[1] <= d + 0.5 && (!h || size[2] <= h + 0.5);
    return { m: L(), c: center.slice(), size, fits, changed, bed: [x0, y0, w, d, h] };
  }

  function clamp() {
    const [x0, y0, w, d] = st.bed();
    const [lo, hi] = lohi;
    const hw = (hi[0] - lo[0]) / 2, hd = (hi[1] - lo[1]) / 2;
    center[0] = hw * 2 >= w ? x0 + w / 2 : Math.min(Math.max(center[0], x0 + hw), x0 + w - hw);
    center[1] = hd * 2 >= d ? y0 + d / 2 : Math.min(Math.max(center[1], y0 + hd), y0 + d - hd);
  }

  function place(measure = true) {
    if (measure) lohi = extent(pos, L());
    clamp();
    const [lo, hi] = lohi, m = L();
    mesh.matrix.set(m[0], m[1], m[2], center[0] - (lo[0] + hi[0]) / 2,
      m[3], m[4], m[5], center[1] - (lo[1] + hi[1]) / 2,
      m[6], m[7], m[8], -lo[2], 0, 0, 0, 1);
    mesh.matrixWorldNeedsUpdate = true;
    const s = state();
    mat.color.set(s.fits ? accent() : css("--failed", "#df3d4c"));
    note.innerHTML = `<span>${s.size.map((v) => Math.round(v)).join(" × ")} mm</span>${s.fits ? "" : ` <b>${t("Too big for the plate")}</b>`}`;
    st.render();
    onChange && onChange(s);
  }

  // which flat side to lay down: the biggest group of triangles facing the same way on the outside of the model
  let sides = null;
  function findSides() {
    const groups = new Map();
    for (let i = 0; i < pos.length; i += 9) {
      const ax = pos[i + 3] - pos[i], ay = pos[i + 4] - pos[i + 1], az = pos[i + 5] - pos[i + 2];
      const bx = pos[i + 6] - pos[i], by = pos[i + 7] - pos[i + 1], bz = pos[i + 8] - pos[i + 2];
      let nx = ay * bz - az * by, ny = az * bx - ax * bz, nz = ax * by - ay * bx;
      const len = Math.hypot(nx, ny, nz);
      if (len < 1e-9) continue;
      nx /= len; ny /= len; nz /= len;
      const key = `${Math.round(nx * 40)},${Math.round(ny * 40)},${Math.round(nz * 40)}`;
      const g = groups.get(key) || { n: [0, 0, 0], area: 0, tris: [] };
      g.n[0] += nx * len; g.n[1] += ny * len; g.n[2] += nz * len; g.area += len / 2; g.tris.push(i);
      groups.set(key, g);
    }
    const top = [...groups.values()].sort((a, b) => b.area - a.area).slice(0, 40);
    for (const g of top) {
      const l = Math.hypot(...g.n);
      g.n = g.n.map((v) => v / l);
      let far = -Infinity;
      for (let i = 0; i < pos.length; i += 3) far = Math.max(far, g.n[0] * pos[i] + g.n[1] * pos[i + 1] + g.n[2] * pos[i + 2]);
      const tol = Math.max(0.05, Math.abs(far) * 1e-4);
      g.flat = 0;     // area of the triangles lying in the outermost plane
      for (const i of g.tris) {
        const d = g.n[0] * pos[i] + g.n[1] * pos[i + 1] + g.n[2] * pos[i + 2];
        if (d >= far - tol) {
          const ax = pos[i + 3] - pos[i], ay = pos[i + 4] - pos[i + 1], az = pos[i + 5] - pos[i + 2];
          const bx = pos[i + 6] - pos[i], by = pos[i + 7] - pos[i + 1], bz = pos[i + 8] - pos[i + 2];
          g.flat += Math.hypot(ay * bz - az * by, az * bx - ax * bz, ax * by - ay * bx) / 2;
        }
      }
    }
    return top.filter((g) => g.flat > 0).sort((a, b) => b.flat - a.flat);
  }

  function layFlat() {
    sides ||= findSides();
    if (!sides.length) return;
    const best = sides[0].flat;
    // equal sides (a box): keep the one closest to facing down already
    const world = (g) => { const n = g.n; return [rot[0] * n[0] + rot[1] * n[1] + rot[2] * n[2], rot[3] * n[0] + rot[4] * n[1] + rot[5] * n[2], rot[6] * n[0] + rot[7] * n[1] + rot[8] * n[2]]; };
    const pick = sides.filter((g) => g.flat >= best * 0.98).sort((a, b) => world(a)[2] - world(b)[2])[0];
    const n = world(pick);
    const q = new T.Quaternion().setFromUnitVectors(new T.Vector3(...n).normalize(), new T.Vector3(0, 0, -1));
    const e = new T.Matrix4().makeRotationFromQuaternion(q).elements;
    rot = mul3([e[0], e[4], e[8], e[1], e[5], e[9], e[2], e[6], e[10]], rot);
    changed = true;
    place();
  }

  box.querySelector(".v3d-tools").onclick = (e) => {
    const a = e.target.closest("[data-a]")?.dataset.a;
    if (!a) return;
    if (a === "flat") return layFlat();
    if (a === "reset") { rot = I3(); scale = 1; sizeIn.value = 100; center = bedMid(); changed = false; return place(); }
    rot = mul3(turn(a, 90), rot);
    changed = true;
    place();
  };
  sizeIn.onchange = () => {
    const v = Math.min(Math.max(+sizeIn.value || 100, 1), 10000);
    sizeIn.value = v;
    scale = v / 100;
    changed = true;
    place();
  };

  // drag the model to move it; drag anywhere else to turn the view
  const ray = new T.Raycaster(), floor = new T.Plane(new T.Vector3(0, 0, 1), 0), hit = new T.Vector3();
  const canvas = st.renderer.domElement;
  const toFloor = (e) => {
    const r = canvas.getBoundingClientRect();
    ray.setFromCamera(new T.Vector2(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1), st.camera);
    return ray;
  };
  let drag = null;
  box.addEventListener("pointerdown", (e) => {
    if (e.target !== canvas || e.button > 0) return;
    if (!toFloor(e).intersectObject(mesh).length || !ray.ray.intersectPlane(floor, hit)) return;
    e.stopPropagation();          // don't turn the view
    drag = { id: e.pointerId, dx: center[0] - hit.x, dy: center[1] - hit.y };
    canvas.setPointerCapture(e.pointerId);
    box.classList.add("dragging");
  }, { capture: true });
  canvas.addEventListener("pointermove", (e) => {
    if (!drag || e.pointerId !== drag.id) {
      if (!drag && e.pointerType === "mouse") canvas.style.cursor = toFloor(e).intersectObject(mesh).length ? "move" : "";
      return;
    }
    if (!toFloor(e).ray.intersectPlane(floor, hit)) return;
    center = [hit.x + drag.dx, hit.y + drag.dy];
    changed = true;
    place(false);
  });
  const end = (e) => { if (drag && e.pointerId === drag.id) { drag = null; box.classList.remove("dragging"); } };
  canvas.addEventListener("pointerup", end);
  canvas.addEventListener("pointercancel", end);

  st.setBed(bed);
  center = bedMid();
  place();
  return {
    state,
    setBed(b) {
      const old = st.bed();
      st.setBed(b);
      const now = st.bed();
      if (old.join() !== now.join()) center = bedMid();
      place(false);
    },
    /** Show another model in the same view (a generator's new version): the camera stays where it is. */
    async load(nextUrl, nextName = name) {
      const p = await fetchModel(nextUrl, nextName);
      pos = p;
      mesh.geometry.dispose();
      mesh.geometry = geometry(pos);
      rot = I3(); scale = 1; sizeIn.value = 100; sides = null; changed = false;
      center = bedMid();
      place();
    },
    destroy: st.destroy,
  };
}

// ---------------------------------------------------------------- layer view (after slicing)
const KIND_COLORS = [null, "#f08a24", "#f5c542", "#d8584b", "#9b5de5", "#2fb36d", "#3a9ad9", "#5b7cfa", "#8a90a2"];
const BATCH = 24;        // layers fetched at a time

/** Draws a sliced file. Returns {destroy()}. */
export async function layerView(box, { fileId }) {
  box.classList.add("v3d");
  box.innerHTML = `<p class="v3d-wait"><span class="spinner"></span> ${t("Reading the G-code…")}</p>`;
  let idx;
  try {
    [, idx] = await Promise.all([three(), api(`/api/slicer/preview/${fileId}`)]);
  } catch (e) {
    box.innerHTML = `<p class="v3d-wait">${esc(e.message || String(e))}</p>`;
    return { destroy() {} };
  }
  const T = THREE;
  const layers = idx.layers;
  if (!layers.length) {
    box.innerHTML = `<p class="v3d-wait">${t("Nothing to show in this file")}</p>`;
    return { destroy() {} };
  }
  box.innerHTML = `<div class="v3d-layer"><input type="range" min="1" max="${layers.length}" value="${layers.length}" aria-label="${t("Layer")}">
    <span class="v3d-at"></span></div>`;
  const st = stage(T, box);
  const bed = idx.bed || (() => {     // no bed size in the file: a plate around the print
    const lo = idx.min.map((v) => Math.floor(v / 10) * 10 - 10), hi = idx.max.map((v) => Math.ceil(v / 10) * 10 + 10);
    return [lo[0], lo[1], hi[0] - lo[0], hi[1] - lo[1], 0];
  })();
  st.setBed(bed);

  const colors = KIND_COLORS.map((c) => { if (!c) return null; const k = new T.Color(c); return [k.r, k.g, k.b].map((v) => Math.round(v * 255)); });
  const budget = phone() ? 700_000 : 2_500_000;       // lines drawn at once
  const batches = new Map();                           // batch number -> {obj, ends: vertex count after each layer} | Promise
  let top = layers.length - 1, alive = true;
  const slider = box.querySelector("input");
  const at = box.querySelector(".v3d-at");

  function build(buf, first) {
    const pos = [], col = [], ends = [];
    let o = 0;
    for (let li = first; li < Math.min(first + BATCH, layers.length); li++) {
      const [z, , n] = layers[li];
      const xy = new Float32Array(buf, o, n * 2), k = new Uint8Array(buf, o + n * 8, n);
      for (let i = 1; i < n; i++) {
        if (!k[i]) continue;
        const c = colors[k[i]] || colors[8];
        pos.push(xy[i * 2 - 2], xy[i * 2 - 1], z, xy[i * 2], xy[i * 2 + 1], z);
        col.push(c[0], c[1], c[2], c[0], c[1], c[2]);
      }
      ends.push(pos.length / 3);
      o += n * 9 + ((4 - (n % 4)) % 4);
    }
    const g = new T.BufferGeometry();
    g.setAttribute("position", new T.Float32BufferAttribute(pos, 3));
    g.setAttribute("color", new T.BufferAttribute(new Uint8Array(col), 3, true));
    const obj = new T.LineSegments(g, new T.LineBasicMaterial({ vertexColors: true }));
    st.scene.add(obj);
    return { obj, ends };
  }

  function load(b) {
    if (!batches.has(b)) {
      const first = b * BATCH;
      const p = fetch(`/api/slicer/preview/${fileId}/layers?start=${first}&end=${first + BATCH}&k=${encodeURIComponent(idx.key)}`,
        { credentials: "same-origin" }).then((r) => r.arrayBuffer()).then((buf) => {
        if (!alive) return null;
        const v = build(buf, first);
        batches.set(b, v);
        show();
        return v;
      }).catch(() => batches.delete(b));
      batches.set(b, p);
    }
  }

  function show() {
    if (!alive) return;
    let from = top, pts = layers[top][2];
    while (from > 0 && pts + layers[from - 1][2] <= budget) pts += layers[--from][2];
    const z = layers[top][0];
    at.textContent = t("Layer {n} of {total} · {z} mm", { n: top + 1, total: layers.length, z: z.toFixed(2) });
    const need = [];
    for (let b = Math.floor(top / BATCH); b >= Math.floor(from / BATCH); b--) need.push(b);
    for (const [b, v] of batches) {
      if (!v || v instanceof Promise) continue;
      const first = b * BATCH;
      const lo = Math.max(from - first, 0), hi = Math.min(top - first, v.ends.length - 1);
      if (hi < 0 || lo > v.ends.length - 1 || hi < lo) { v.obj.visible = false; continue; }
      const start = lo ? v.ends[lo - 1] : 0;
      v.obj.geometry.setDrawRange(start, v.ends[hi] - start);
      v.obj.visible = true;
    }
    st.render();
    need.forEach(load);       // the top batch first, so what is looked at shows up first
    // drop batches far from view to keep memory low on phones
    for (const [b, v] of batches) {
      if (v && !(v instanceof Promise) && !need.includes(b) && batches.size > need.length + 4) {
        st.scene.remove(v.obj); v.obj.geometry.dispose(); v.obj.material.dispose(); batches.delete(b);
      }
    }
  }

  slider.oninput = () => { top = +slider.value - 1; show(); };
  show();
  return {
    destroy() {
      alive = false;
      st.destroy();
    },
  };
}
