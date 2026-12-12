// A 3D preview without WebGL: the model drawn with a plain 2D canvas, triangle by triangle (far ones first).
// Used by plateView() (viewer3d.js) when the browser can't make a WebGL view: hardware acceleration switched off,
// an old graphics driver, a remote desktop or a locked-down browser. Drag to turn, wheel or pinch to zoom.
// It only shows the model (no moving, turning or resizing it on the plate), so state() is always "as made".

const css = (name, fallback) => getComputedStyle(document.documentElement).getPropertyValue(name).trim() || fallback;
const DEFAULT_BED = [0, 0, 256, 256, 256];

function rgb(color) {
  const c = document.createElement("canvas").getContext("2d");
  c.fillStyle = color;
  const v = c.fillStyle;      // "#rrggbb" or "rgba(...)"
  if (v.startsWith("#")) return [1, 3, 5].map((i) => parseInt(v.slice(i, i + 2), 16));
  const m = v.match(/[\d.]+/g) || [21, 151, 196];
  return m.slice(0, 3).map(Number);
}

/** box: an element with a size; pos: Float32Array of triangle corners. Returns {state, setBed, load, destroy}. */
export function softView(box, pos, { bed, onChange } = {}) {
  box.classList.add("v3d", "v3d-soft");
  box.innerHTML = `<canvas></canvas><p class="v3d-note"></p>`;
  const canvas = box.querySelector("canvas");
  const ctx = canvas.getContext("2d");
  const note = box.querySelector(".v3d-note");
  let B = DEFAULT_BED, tris = null, lo = null, hi = null;
  let yaw = -0.1, pitch = 0.62, dist = 1, target = [0, 0, 0], W = 0, H = 0, raf = 0, shades = [];

  function prepare(p) {
    pos = p;
    lo = [Infinity, Infinity, Infinity]; hi = [-Infinity, -Infinity, -Infinity];
    for (let i = 0; i < pos.length; i += 3) for (let k = 0; k < 3; k++) {
      const v = pos[i + k];
      if (v < lo[k]) lo[k] = v;
      if (v > hi[k]) hi[k] = v;
    }
    const n = pos.length / 9;
    tris = { n, normal: new Float32Array(n * 3), mid: new Float32Array(n * 3), order: new Uint32Array(n), depth: new Float32Array(n) };
    for (let t = 0, i = 0; t < n; t++, i += 9) {
      const ax = pos[i + 3] - pos[i], ay = pos[i + 4] - pos[i + 1], az = pos[i + 5] - pos[i + 2];
      const bx = pos[i + 6] - pos[i], by = pos[i + 7] - pos[i + 1], bz = pos[i + 8] - pos[i + 2];
      let nx = ay * bz - az * by, ny = az * bx - ax * bz, nz = ax * by - ay * bx;
      const l = Math.hypot(nx, ny, nz) || 1;
      tris.normal[t * 3] = nx / l; tris.normal[t * 3 + 1] = ny / l; tris.normal[t * 3 + 2] = nz / l;
      for (let k = 0; k < 3; k++) tris.mid[t * 3 + k] = (pos[i + k] + pos[i + 3 + k] + pos[i + 6 + k]) / 3;
    }
  }

  // the model stands in the middle of the plate, on the plate (as plateView places it before anything is moved)
  const offset = () => [B[0] + B[2] / 2 - (lo[0] + hi[0]) / 2, B[1] + B[3] / 2 - (lo[1] + hi[1]) / 2, -lo[2]];

  function home() {
    const [x0, y0, w, d, h] = B;
    target = [x0 + w / 2, y0 + d / 2, Math.min((hi[2] - lo[2]) / 3, (h || 0) / 3)];
    dist = Math.max(w, d, (h || 0) * 0.8) * 1.75;
    yaw = -0.1; pitch = 0.62;
    draw();
  }

  function state() {
    const size = [0, 1, 2].map((i) => hi[i] - lo[i]);
    const [x0, y0, w, d, h] = B;
    const fits = size[0] <= w + 0.5 && size[1] <= d + 0.5 && (!h || size[2] <= h + 0.5);
    return { m: [1, 0, 0, 0, 1, 0, 0, 0, 1], c: [x0 + w / 2, y0 + d / 2], size, fits, changed: false, bed: [...B] };
  }

  function draw() {
    if (!raf) raf = requestAnimationFrame(paint);
  }

  function paint() {
    raf = 0;
    if (!W || !H) return;
    const dpr = Math.min(devicePixelRatio || 1, 2);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, W, H);
    // camera: looks at target from yaw/pitch, distance dist; z is up
    const cp = Math.cos(pitch), sp = Math.sin(pitch), cy = Math.cos(yaw), sy = Math.sin(yaw);
    const eye = [target[0] + dist * cp * sy, target[1] - dist * cp * cy, target[2] + dist * sp];
    const fwd = [target[0] - eye[0], target[1] - eye[1], target[2] - eye[2]].map((v) => v / dist);
    let right = [fwd[1], -fwd[0], 0];
    const rl = Math.hypot(right[0], right[1]) || 1;
    right = right.map((v) => v / rl);
    const up = [right[1] * fwd[2] - right[2] * fwd[1], right[2] * fwd[0] - right[0] * fwd[2], right[0] * fwd[1] - right[1] * fwd[0]];
    const f = (Math.min(W, H) / 2) / Math.tan((35 / 2) * Math.PI / 180);   // narrow phones see the whole plate too
    const P = (x, y, z) => {
      const dx = x - eye[0], dy = y - eye[1], dz = z - eye[2];
      const zc = dx * fwd[0] + dy * fwd[1] + dz * fwd[2];
      const s = f / Math.max(zc, 1);
      return [W / 2 + (dx * right[0] + dy * right[1] + dz * right[2]) * s, H / 2 - (dx * up[0] + dy * up[1] + dz * up[2]) * s, zc];
    };
    // the plate and its 10 mm grid
    const [x0, y0, w, d] = B;
    const quad = [P(x0, y0, 0), P(x0 + w, y0, 0), P(x0 + w, y0 + d, 0), P(x0, y0 + d, 0)];
    ctx.fillStyle = css("--bg-2", "#eceef4");
    ctx.beginPath();
    quad.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y)));
    ctx.closePath();
    ctx.fill();
    ctx.lineWidth = 1;
    ctx.strokeStyle = css("--line-2", "#d3d7e2");
    ctx.beginPath();
    for (let x = Math.ceil(x0 / 10) * 10; x <= x0 + w; x += 10) { const a = P(x, y0, 0), b = P(x, y0 + d, 0); ctx.moveTo(a[0], a[1]); ctx.lineTo(b[0], b[1]); }
    for (let y = Math.ceil(y0 / 10) * 10; y <= y0 + d; y += 10) { const a = P(x0, y, 0), b = P(x0 + w, y, 0); ctx.moveTo(a[0], a[1]); ctx.lineTo(b[0], b[1]); }
    ctx.stroke();
    ctx.strokeStyle = css("--ink-3", "#8a90a2");
    ctx.beginPath();
    quad.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y)));
    ctx.closePath();
    ctx.stroke();
    // the model: sides facing the camera, far ones first
    const [ox, oy, oz] = offset();
    const { n, normal, mid, order, depth } = tris;
    let k = 0;
    for (let t = 0; t < n; t++) {
      const mx = mid[t * 3] + ox, my = mid[t * 3 + 1] + oy, mz = mid[t * 3 + 2] + oz;
      if (normal[t * 3] * (eye[0] - mx) + normal[t * 3 + 1] * (eye[1] - my) + normal[t * 3 + 2] * (eye[2] - mz) <= 0) continue;
      depth[t] = (mx - eye[0]) * fwd[0] + (my - eye[1]) * fwd[1] + (mz - eye[2]) * fwd[2];
      order[k++] = t;
    }
    const list = order.subarray(0, k).sort((a, b) => depth[b] - depth[a]);
    const light = [-0.3, -0.62, 0.72];      // like the sun in viewer3d.js
    const seams = k < 60000;                // a hairline around each triangle hides the gaps; skipped on big models
    ctx.lineJoin = "round";
    ctx.lineWidth = 0.6;
    for (const t of list) {
      const i = t * 9;
      const a = P(pos[i] + ox, pos[i + 1] + oy, pos[i + 2] + oz);
      const b = P(pos[i + 3] + ox, pos[i + 4] + oy, pos[i + 5] + oz);
      const c = P(pos[i + 6] + ox, pos[i + 7] + oy, pos[i + 8] + oz);
      const lit = Math.max(0, normal[t * 3] * light[0] + normal[t * 3 + 1] * light[1] + normal[t * 3 + 2] * light[2]);
      const sky = (normal[t * 3 + 2] + 1) / 2;
      const style = shades[Math.min(63, Math.round((0.42 + 0.18 * sky + 0.5 * lit) * 40))];
      ctx.fillStyle = style;
      ctx.beginPath();
      ctx.moveTo(a[0], a[1]); ctx.lineTo(b[0], b[1]); ctx.lineTo(c[0], c[1]);
      ctx.closePath();
      ctx.fill();
      if (seams) { ctx.strokeStyle = style; ctx.stroke(); }
    }
  }

  function colours() {
    const s = state();
    const base = rgb(s.fits ? css("--accent", "#1597c4") : css("--failed", "#df3d4c"));
    shades = Array.from({ length: 64 }, (_, i) => `rgb(${base.map((v) => Math.min(255, Math.round(v * i / 40))).join(",")})`);
    note.innerHTML = `<span>${s.size.map((v) => Math.round(v)).join(" × ")} mm</span>`;
    onChange && onChange(s);
  }

  const resize = () => {
    W = box.clientWidth; H = box.clientHeight;
    if (!W || !H) return;
    const dpr = Math.min(devicePixelRatio || 1, 2);
    canvas.width = Math.round(W * dpr); canvas.height = Math.round(H * dpr);
    canvas.style.width = W + "px"; canvas.style.height = H + "px";
    draw();
  };
  const ro = new ResizeObserver(resize);
  ro.observe(box);

  // drag to turn, wheel or two fingers to zoom
  const pts = new Map();
  let pinch = 0;
  canvas.addEventListener("pointerdown", (e) => { pts.set(e.pointerId, [e.clientX, e.clientY]); canvas.setPointerCapture(e.pointerId); });
  canvas.addEventListener("pointermove", (e) => {
    const was = pts.get(e.pointerId);
    if (!was) return;
    const now = [e.clientX, e.clientY];
    pts.set(e.pointerId, now);
    if (pts.size === 2) {
      const [p, q] = [...pts.values()];
      const gap = Math.hypot(p[0] - q[0], p[1] - q[1]);
      if (pinch) dist = Math.min(Math.max(dist * pinch / gap, 10), 20000);
      pinch = gap;
    } else {
      yaw -= (now[0] - was[0]) * 0.008;
      pitch = Math.min(Math.max(pitch + (now[1] - was[1]) * 0.008, 0.05), Math.PI * 0.495);
    }
    draw();
  });
  const up = (e) => { pts.delete(e.pointerId); pinch = 0; };
  canvas.addEventListener("pointerup", up);
  canvas.addEventListener("pointercancel", up);
  canvas.addEventListener("wheel", (e) => { e.preventDefault(); dist = Math.min(Math.max(dist * Math.exp(e.deltaY * 0.001), 10), 20000); draw(); }, { passive: false });

  function setBed(b) {
    const old = B.join();
    B = b && b[2] > 0 && b[3] > 0 ? b : DEFAULT_BED;
    colours();
    if (old !== B.join()) home(); else draw();
  }

  prepare(pos);
  B = bed && bed[2] > 0 && bed[3] > 0 ? bed : DEFAULT_BED;
  colours();
  home();
  requestAnimationFrame(resize);
  return {
    state,
    setBed,
    soft: true,
    load(p) { prepare(p); colours(); draw(); },
    destroy() { ro.disconnect(); cancelAnimationFrame(raf); box.innerHTML = ""; },
  };
}
