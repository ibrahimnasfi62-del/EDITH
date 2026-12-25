"use strict";
// Turns files into triangles, normals, colours and edge lines. Runs in the background worker.
function readSTL(buf) {
  const d = new DataView(buf);
  const n = buf.byteLength >= 84 ? d.getUint32(80, true) : 0;
  if (n && buf.byteLength === 84 + n * 50) {
    const position = new Float32Array(n * 9);
    for (let t = 0, o = 0; t < n; t++) for (let k = 0; k < 9; k++) position[o++] = d.getFloat32(84 + t * 50 + 12 + k * 4, true);
    return [{ position }];
  }
  const nums = [];
  for (const m of new TextDecoder().decode(buf).matchAll(/vertex\s+(\S+)\s+(\S+)\s+(\S+)/g)) nums.push(+m[1], +m[2], +m[3]);
  return [{ position: new Float32Array(nums.slice(0, nums.length - (nums.length % 9))) }];
}

function readOBJ(buf) {
  const pts = [], parts = [];
  let index = [], name = "";
  const next = (n) => { if (index.length) parts.push({ name, index }); index = []; name = n; };
  for (const line of new TextDecoder().decode(buf).split("\n")) {
    const f = line.trim().split(/\s+/);
    if (f[0] === "v") pts.push(+f[1], +f[2], +f[3]);
    else if (f[0] === "o" || f[0] === "g") next(f.slice(1).join(" "));
    else if (f[0] === "f") {
      const v = f.slice(1).map((s) => { const i = parseInt(s, 10); return i < 0 ? pts.length / 3 + i : i - 1; });
      for (let k = 2; k < v.length; k++) index.push(v[0], v[k - 1], v[k]);
    }
  }
  next("");
  const position = new Float32Array(pts);
  return parts.map((p) => ({ name: p.name, position, index: new Uint32Array(p.index) }));
}

function faceNormal(p, i) {
  const ax = p[i + 3] - p[i], ay = p[i + 4] - p[i + 1], az = p[i + 5] - p[i + 2];
  const bx = p[i + 6] - p[i], by = p[i + 7] - p[i + 1], bz = p[i + 8] - p[i + 2];
  const n = [ay * bz - az * by, az * bx - ax * bz, ax * by - ay * bx];
  const l = Math.hypot(...n) || 1;
  return n.map((v) => v / l);
}

// The sharp edges (where two faces meet at an angle) and open borders, which make a part read like a CAD model.
function creases(pos, radius) {
  if (pos.length / 9 > 800000) return new Float32Array(0);
  const step = radius * 1e-5, ids = new Map(), edges = new Map();
  const id = (i) => {
    const key = Math.round(pos[i] / step) + "," + Math.round(pos[i + 1] / step) + "," + Math.round(pos[i + 2] / step);
    let v = ids.get(key);
    if (v === undefined) ids.set(key, (v = ids.size));
    return v;
  };
  for (let t = 0; t < pos.length; t += 9) {
    const n = faceNormal(pos, t), v = [id(t), id(t + 3), id(t + 6)];
    for (let e = 0; e < 3; e++) {
      const a = v[e], b = v[(e + 1) % 3];
      if (a === b) continue;
      const key = a < b ? a * 16777216 + b : b * 16777216 + a;
      const seen = edges.get(key);
      if (!seen) edges.set(key, { n, i: t + e * 3, j: t + ((e + 1) % 3) * 3, faces: 1, sharp: false });
      else { seen.faces++; if (seen.n[0] * n[0] + seen.n[1] * n[1] + seen.n[2] * n[2] < 0.88) seen.sharp = true; }
    }
  }
  const out = [];
  for (const e of edges.values()) if (e.sharp || e.faces === 1) for (const i of [e.i, e.j]) out.push(pos[i], pos[i + 1], pos[i + 2]);
  return new Float32Array(out);
}


// A file that is one bag of triangles is cut into the separate bodies in it, so they can be hidden and pulled apart too.
function bodies(mesh) {
  const m = mesh.index, src = mesh.position, corners = m ? m.length : src.length / 3;
  if (corners < 6 || corners > 1800000) return [mesh];
  const lo = [Infinity, Infinity, Infinity], hi = [-Infinity, -Infinity, -Infinity];
  for (let i = 0; i < src.length; i++) { const k = i % 3; if (src[i] < lo[k]) lo[k] = src[i]; if (src[i] > hi[k]) hi[k] = src[i]; }
  const step = Math.max(hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]) / 100000 || 1, ids = new Map(), up = [], spot = new Uint32Array(corners);
  const root = (i) => { while (up[i] !== i) i = up[i] = up[up[i]]; return i; };
  for (let c = 0; c < corners; c++) {
    const v = (m ? m[c] : c) * 3;
    const key = (Math.round((src[v] - lo[0]) / step) * 131072 + Math.round((src[v + 1] - lo[1]) / step)) * 131072 + Math.round((src[v + 2] - lo[2]) / step);
    let id = ids.get(key);
    if (id === undefined) { ids.set(key, (id = ids.size)); up.push(id); }
    spot[c] = id;
    if (c % 3) { const a = root(spot[c - (c % 3)]), b = root(id); if (a !== b) up[b] = a; }
  }
  const found = new Map();
  for (let c = 0; c < corners; c += 3) {
    const r = root(spot[c]);
    let b = found.get(r);
    if (!b) found.set(r, (b = { list: [], vol: 0, lo: [Infinity, Infinity, Infinity], hi: [-Infinity, -Infinity, -Infinity] }));
    const [x, y, z] = [0, 1, 2].map((j) => (m ? m[c + j] : c + j) * 3);
    b.vol += src[x] * (src[y + 1] * src[z + 2] - src[y + 2] * src[z + 1]) + src[x + 1] * (src[y + 2] * src[z] - src[y] * src[z + 2]) + src[x + 2] * (src[y] * src[z + 1] - src[y + 1] * src[z]);
    for (const v of [x, y, z]) {
      b.list.push(v / 3);
      for (let k = 0; k < 3; k++) { if (src[v + k] < b.lo[k]) b.lo[k] = src[v + k]; if (src[v + k] > b.hi[k]) b.hi[k] = src[v + k]; }
    }
  }
  let all = [...found.values()];
  const inside = (a, b) => a.lo.every((v, k) => v >= b.lo[k] && a.hi[k] <= b.hi[k]), room = (b) => b.lo.reduce((s, v, k) => s * (b.hi[k] - v), 1);
  if (all.reduce((s, b) => s + b.vol, 0) > 0) all = all.filter((b) => {          // a hollow inside a body is the inner wall of that body, not a part
    if (b.vol >= 0) return true;
    const shell = all.filter((o) => o.vol > 0 && inside(b, o)).sort((p, q) => room(p) - room(q))[0];
    if (shell) for (const v of b.list) shell.list.push(v);
    return !shell;
  });
  if (all.length < 2 || all.length > 400) return [mesh];
  return all.sort((a, b) => room(b) - room(a)).map((b) => ({ position: src, normal: mesh.normal, color: mesh.color, index: new Uint32Array(b.list) }));
}

// Parts -> triangle corners with normals and colours, and the edge lines, with Y up. Packed into one buffer:
// [length of the note][note: counts, size and the list of parts][positions][normals][colours][edges]
function pack(parts, zUp) {
  if (parts.length === 1) parts = bodies(parts[0]);
  let total = 0;
  for (const m of parts) total += m.index ? m.index.length : m.position.length / 3;
  if (!total) return new ArrayBuffer(0);
  const pos = new Float32Array(total * 3), nrm = new Float32Array(total * 3), col = new Float32Array(total * 3);
  const base = [0.66, 0.70, 0.76];
  let o = 0;
  for (const m of parts) {
    const n = m.index ? m.index.length : m.position.length / 3;
    const painted = new Map();
    for (const f of m.faces || []) for (let t = f.first; t <= f.last; t++) painted.set(t, f.color);
    for (let i = 0; i < n; i++, o += 3) {
      const v = (m.index ? m.index[i] : i) * 3;
      const c = painted.get((i / 3) | 0) || m.color || base;
      for (let k = 0; k < 3; k++) {
        pos[o + k] = m.position[v + k];
        if (m.normal) nrm[o + k] = m.normal[v + k];
        col[o + k] = c[k];
      }
    }
  }
  if (zUp) for (const a of [pos, nrm]) for (let i = 0; i < a.length; i += 3) { const y = a[i + 1]; a[i + 1] = a[i + 2]; a[i + 2] = -y; }
  const lo = [Infinity, Infinity, Infinity], hi = [-Infinity, -Infinity, -Infinity];
  for (let i = 0; i < pos.length; i++) { const k = i % 3; if (pos[i] < lo[k]) lo[k] = pos[i]; if (pos[i] > hi[k]) hi[k] = pos[i]; }
  for (let i = 0; i < pos.length; i += 9) {            // flat normals where the file gives none
    if (nrm[i] || nrm[i + 1] || nrm[i + 2]) continue;
    const n = faceNormal(pos, i);
    for (let j = 0; j < 9; j++) nrm[i + j] = n[j % 3];
  }
  const list = [], edges = [];
  let from = 0, lined = 0;
  for (const m of parts) {                             // each part keeps its own place in the buffer, its size and its name
    const n = m.index ? m.index.length : m.position.length / 3, own = pos.subarray(from * 3, (from + n) * 3);
    const a = [Infinity, Infinity, Infinity], b = [-Infinity, -Infinity, -Infinity];
    for (let i = 0; i < own.length; i++) { const k = i % 3; if (own[i] < a[k]) a[k] = own[i]; if (own[i] > b[k]) b[k] = own[i]; }
    const e = creases(own, Math.hypot(b[0] - a[0], b[1] - a[1], b[2] - a[2]) / 2 || 1);
    edges.push(e);
    list.push({ name: m.name || "", group: m.group || "", corners: n, edges: e.length / 3, lo: a, hi: b });
    from += n;
    lined += e.length;
  }
  const edge = new Float32Array(lined);
  let put = 0;
  for (const e of edges) { edge.set(e, put); put += e.length; }
  let note = JSON.stringify({ corners: total, edges: lined / 3, lo, hi, list }).replace(/[\u007f-\uffff]/g, (c) => "\\u" + c.charCodeAt(0).toString(16).padStart(4, "0"));
  note = note.padEnd(Math.ceil(note.length / 4) * 4);
  const out = new ArrayBuffer(4 + note.length + (pos.length * 3 + edge.length) * 4);
  new DataView(out).setUint32(0, note.length, true);
  new Uint8Array(out, 4, note.length).set(new TextEncoder().encode(note));
  let at = 4 + note.length;
  for (const a of [pos, nrm, col, edge]) { new Float32Array(out, at, a.length).set(a); at += a.length * 4; }
  return out;
}
