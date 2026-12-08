// A QR code as a 3D-printable tag: a white plate with the code (and optionally a name) raised on top in black.
// Pure functions without dependencies, so the browser builds the file and nothing has to be installed.
//   import { tagModel, to3mf, toStl } from "./qr-3d.js";
//   const tag = tagModel(qrMatrix(url), { size: 40, name: "P1S 1", textGrid });
//   download(to3mf([tag]), "tag.3mf");
//
// The plate and the raised part are two parts of one object in the 3MF, so a slicer with several colours (AMS)
// prints them in two colours. On a one-colour printer, change filament at tag.changeAt mm.

export const BASE_MM = 1.2;    // plate: 6 layers of 0.2 mm
export const RELIEF_MM = 0.6;  // raised code: 3 layers of 0.2 mm
export const QUIET = 2;        // white squares around the code (the plate's edge)

/** A closed mesh from a grid of filled cells, extruded from z0 to z1. grid[row][col] is true for a filled
 * cell; row 0 is at the top (largest y). Faces between two filled cells are left out, so the mesh is watertight. */
export function gridMesh(grid, cell, z0, z1, ox = 0, oy = 0) {
  const R = grid.length, C = R ? grid[0].length : 0;
  const verts = [], tris = [], index = new Map();
  const on = (r, c) => r >= 0 && r < R && c >= 0 && c < C && grid[r][c];
  // A corner where two cells only touch diagonally gets one vertex per cell, so every edge has exactly two faces
  // (slicers then see a clean, manifold mesh).
  const diagonal = (c, r) => on(r - 1, c - 1) === on(r, c) && on(r - 1, c) === on(r, c - 1) && on(r - 1, c - 1) !== on(r - 1, c);
  let owner = 0;
  const v = (c, r, k) => {
    const key = ((r * (C + 1) + c) * 2 + k) * 2 + (diagonal(c, r) && owner < r ? 1 : 0);
    let i = index.get(key);
    if (i === undefined) {
      i = verts.length;
      index.set(key, i);
      verts.push([ox + c * cell, oy + (R - r) * cell, k ? z1 : z0]);
    }
    return i;
  };
  // a quad as two triangles, turned so its normal points along n (outwards)
  const quad = (a, b, c, d, n) => {
    const [p, q, s] = [verts[a], verts[b], verts[c]];
    const u = [q[0] - p[0], q[1] - p[1], q[2] - p[2]], w = [s[0] - p[0], s[1] - p[1], s[2] - p[2]];
    const cross = [u[1] * w[2] - u[2] * w[1], u[2] * w[0] - u[0] * w[2], u[0] * w[1] - u[1] * w[0]];
    if (cross[0] * n[0] + cross[1] * n[1] + cross[2] * n[2] < 0) [b, d] = [d, b];
    tris.push([a, b, c], [a, c, d]);
  };
  for (let r = 0; r < R; r++) for (let c = 0; c < C; c++) {
    if (!grid[r][c]) continue;
    owner = r;
    quad(v(c, r + 1, 1), v(c + 1, r + 1, 1), v(c + 1, r, 1), v(c, r, 1), [0, 0, 1]);
    quad(v(c, r + 1, 0), v(c + 1, r + 1, 0), v(c + 1, r, 0), v(c, r, 0), [0, 0, -1]);
    if (!on(r, c - 1)) quad(v(c, r, 0), v(c, r + 1, 0), v(c, r + 1, 1), v(c, r, 1), [-1, 0, 0]);
    if (!on(r, c + 1)) quad(v(c + 1, r, 0), v(c + 1, r + 1, 0), v(c + 1, r + 1, 1), v(c + 1, r, 1), [1, 0, 0]);
    if (!on(r - 1, c)) quad(v(c, r, 0), v(c + 1, r, 0), v(c + 1, r, 1), v(c, r, 1), [0, 1, 0]);
    if (!on(r + 1, c)) quad(v(c, r + 1, 0), v(c + 1, r + 1, 0), v(c + 1, r + 1, 1), v(c, r + 1, 1), [0, -1, 0]);
  }
  return { verts, tris };
}

/** A box from (x0, y0, z0) to (x1, y1, z1). */
export function boxMesh(x0, y0, z0, x1, y1, z1) {
  const m = gridMesh([[true]], 1, 0, 1);
  m.verts = m.verts.map(([x, y, z]) => [x ? x1 : x0, y ? y1 : y0, z ? z1 : z0]);
  return m;
}

function merge(meshes) {
  const out = { verts: [], tris: [] };
  for (const m of meshes) {
    const off = out.verts.length;
    out.verts.push(...m.verts);
    for (const [a, b, c] of m.tris) out.tris.push([a + off, b + off, c + off]);
  }
  return out;
}

/** The tag for one printer: { name, width, height, cell, changeAt, parts: [{name, color, mesh}] }.
 * matrix: from qrMatrix(). size: the plate's width in mm. textGrid(text, heightMm, cellMm, maxWidthMm) draws the
 * name as a grid of cells (the browser does it with a canvas); leave it out for a tag without a name. */
export function tagModel(matrix, { size = 40, name = "", textGrid = null } = {}) {
  const n = matrix.length, cell = size / (n + QUIET * 2);
  const z1 = BASE_MM + RELIEF_MM;
  let label = null, band = 0;
  if (name && textGrid) {
    const textH = Math.max(4, size * 0.11);
    label = textGrid(name, textH, 0.2, size - cell * QUIET * 2);
    if (label && label.grid.length) band = label.grid.length * 0.2 + cell * QUIET;
  }
  const height = size + band;
  const raised = [gridMesh(matrix, cell, BASE_MM, z1, cell * QUIET, band + cell * QUIET)];
  if (band) {
    const w = label.grid[0].length * 0.2;
    raised.push(gridMesh(label.grid, 0.2, BASE_MM, z1, (size - w) / 2, cell * QUIET));
  }
  return {
    name, width: size, height, cell, changeAt: BASE_MM,
    parts: [
      { name: "Plate", color: "#FFFFFF", mesh: boxMesh(0, 0, 0, size, height, BASE_MM) },
      { name: "Code", color: "#000000", mesh: merge(raised) },
    ],
  };
}

/** Where each tag goes on the plate: a grid with 5 mm between tags. */
function layout(tags) {
  const cols = Math.ceil(Math.sqrt(tags.length)), gap = 5;
  const colW = Math.max(...tags.map((t) => t.width)), rowH = Math.max(...tags.map((t) => t.height));
  return tags.map((t, i) => [(i % cols) * (colW + gap), Math.floor(i / cols) * (rowH + gap)]);
}

// ---------------------------------------------------------------- STL (binary): everything in one mesh
export function toStl(tags) {
  const pos = layout(tags);
  const all = [];
  tags.forEach((t, i) => t.parts.forEach((p) => all.push({ mesh: p.mesh, dx: pos[i][0], dy: pos[i][1] })));
  const count = all.reduce((s, a) => s + a.mesh.tris.length, 0);
  const buf = new ArrayBuffer(84 + count * 50), dv = new DataView(buf);
  const head = "Spoolmill QR tag";
  for (let i = 0; i < head.length; i++) dv.setUint8(i, head.charCodeAt(i));
  dv.setUint32(80, count, true);
  let o = 84;
  for (const { mesh, dx, dy } of all) {
    for (const tri of mesh.tris) {
      const [a, b, c] = tri.map((k) => mesh.verts[k]);
      const u = [b[0] - a[0], b[1] - a[1], b[2] - a[2]], w = [c[0] - a[0], c[1] - a[1], c[2] - a[2]];
      const nx = u[1] * w[2] - u[2] * w[1], ny = u[2] * w[0] - u[0] * w[2], nz = u[0] * w[1] - u[1] * w[0];
      const l = Math.hypot(nx, ny, nz) || 1;
      for (const x of [nx / l, ny / l, nz / l]) { dv.setFloat32(o, x, true); o += 4; }
      for (const p of [a, b, c]) {
        dv.setFloat32(o, p[0] + dx, true); dv.setFloat32(o + 4, p[1] + dy, true); dv.setFloat32(o + 8, p[2], true); o += 12;
      }
      o += 2;
    }
  }
  return new Uint8Array(buf);
}

// ---------------------------------------------------------------- 3MF: one object per tag, plate and code as parts
const xmlEsc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&apos;" })[c]);
const num = (x) => String(Math.round(x * 10000) / 10000);

export function model3mf(tags) {
  const pos = layout(tags);
  const res = [`<basematerials id="1"><base name="White" displaycolor="#FFFFFFFF"/><base name="Black" displaycolor="#000000FF"/></basematerials>`];
  const items = [];
  let id = 2;
  tags.forEach((t, i) => {
    const parts = t.parts.map((p, k) => {
      const pid = id++;
      res.push(`<object id="${pid}" type="model" name="${xmlEsc(p.name)}" pid="1" pindex="${k}"><mesh><vertices>` +
        p.mesh.verts.map(([x, y, z]) => `<vertex x="${num(x)}" y="${num(y)}" z="${num(z)}"/>`).join("") +
        `</vertices><triangles>` + p.mesh.tris.map(([a, b, c]) => `<triangle v1="${a}" v2="${b}" v3="${c}"/>`).join("") +
        `</triangles></mesh></object>`);
      return pid;
    });
    const oid = id++;
    res.push(`<object id="${oid}" type="model" name="${xmlEsc(t.name || "QR")}"><components>` +
      parts.map((p) => `<component objectid="${p}"/>`).join("") + `</components></object>`);
    items.push(`<item objectid="${oid}" transform="1 0 0 0 1 0 0 0 1 ${num(pos[i][0])} ${num(pos[i][1])} 0"/>`);
  });
  return `<?xml version="1.0" encoding="UTF-8"?>\n<model unit="millimeter" xml:lang="en-US" ` +
    `xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02"><metadata name="Application">Spoolmill</metadata>` +
    `<resources>${res.join("")}</resources><build>${items.join("")}</build></model>`;
}

export function to3mf(tags) {
  const enc = new TextEncoder();
  return zipStore([
    ["[Content_Types].xml", enc.encode(`<?xml version="1.0" encoding="UTF-8"?>\n<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">` +
      `<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>` +
      `<Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/></Types>`)],
    ["_rels/.rels", enc.encode(`<?xml version="1.0" encoding="UTF-8"?>\n<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">` +
      `<Relationship Target="/3D/3dmodel.model" Id="rel0" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>`)],
    ["3D/3dmodel.model", enc.encode(model3mf(tags))],
  ]);
}

// ---------------------------------------------------------------- a zip without compression (enough for a 3MF)
const CRC = (() => {
  const tbl = new Uint32Array(256);
  for (let n = 0; n < 256; n++) { let c = n; for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1; tbl[n] = c >>> 0; }
  return tbl;
})();
export function crc32(data) {
  let c = 0xffffffff;
  for (let i = 0; i < data.length; i++) c = CRC[(c ^ data[i]) & 0xff] ^ (c >>> 8);
  return (c ^ 0xffffffff) >>> 0;
}

export function zipStore(files) {
  const enc = new TextEncoder(), chunks = [], central = [];
  let offset = 0;
  for (const [name, data] of files) {
    const nm = enc.encode(name), crc = crc32(data);
    const h = new DataView(new ArrayBuffer(30));
    h.setUint32(0, 0x04034b50, true); h.setUint16(4, 20, true); h.setUint16(8, 0, true);
    h.setUint16(10, 0, true); h.setUint16(12, 0x21, true);  // 1980-01-01 00:00
    h.setUint32(14, crc, true); h.setUint32(18, data.length, true); h.setUint32(22, data.length, true);
    h.setUint16(26, nm.length, true);
    chunks.push(new Uint8Array(h.buffer), nm, data);
    const c = new DataView(new ArrayBuffer(46));
    c.setUint32(0, 0x02014b50, true); c.setUint16(4, 20, true); c.setUint16(6, 20, true);
    c.setUint16(12, 0, true); c.setUint16(14, 0x21, true);
    c.setUint32(16, crc, true); c.setUint32(20, data.length, true); c.setUint32(24, data.length, true);
    c.setUint16(28, nm.length, true); c.setUint32(42, offset, true);
    central.push(new Uint8Array(c.buffer), nm);
    offset += 30 + nm.length + data.length;
  }
  const size = central.reduce((s, x) => s + x.length, 0);
  const end = new DataView(new ArrayBuffer(22));
  end.setUint32(0, 0x06054b50, true); end.setUint16(8, files.length, true); end.setUint16(10, files.length, true);
  end.setUint32(12, size, true); end.setUint32(16, offset, true);
  const parts = [...chunks, ...central, new Uint8Array(end.buffer)];
  const out = new Uint8Array(parts.reduce((s, x) => s + x.length, 0));
  let o = 0;
  for (const p of parts) { out.set(p, o); o += p.length; }
  return out;
}
