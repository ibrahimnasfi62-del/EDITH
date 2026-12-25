"use strict";
// The stress test: click where a part is held and where it is pushed, and see where it is strained and how it bends.
// The page finds the faces and shows the answer; vo_stress.py works it out, for 1 N and 1 MPa, so force and material can change without asking again.
const stress = (() => {
const MATERIALS = {                                        // stiffness and strength in MPa; plastics as printed solid, a little under the maker's figures
  PLA: [3100, 45, "print"], PETG: [2000, 42, "print"], ABS: [2100, 36, "print"], ASA: [2000, 38, "print"], Nylon: [1500, 42, "print"],
  Aluminium: [68900, 276, "6061-T6"], Steel: [205000, 250, "mild"], "Stainless steel": [193000, 215, "304"], Titanium: [114000, 880, "grade 5"] };
const HELD = [0.25, 0.58, 1], PUSHED = [1, 0.55, 0.12], G = 9.81;            // newtons in a kilogram
const stress = { findFaces, faceOf, on: false, asking: false, part: -1, faces: null, held: new Set(), pushed: new Set(), mode: "held", way: "in", side: 0, walls: 2, got: null, busy: 0, rev: 0, grow: 0, reveal: 0, bend: true, mine: false };

const tint = program(`in vec3 p; in vec3 n; uniform mat4 mvp; uniform mat3 rot; uniform vec3 shift; uniform float lift; out vec3 vn;
   void main(){ vn = rot * n; gl_Position = mvp * vec4(p + shift, 1.0); gl_Position.z -= lift * gl_Position.w; }`,
  `in vec3 vn; uniform vec4 col; uniform float stripes; out vec4 o;
   void main(){ vec3 n = normalize(vn); if (n.z < 0.0) n = -n;
     vec3 c = col.rgb * (0.52 + 0.48 * max(dot(n, normalize(vec3(-0.35, 0.55, 0.75))), 0.0));
     if (stripes > 0.0 && mod(gl_FragCoord.x + gl_FragCoord.y, stripes * 5.0) < stripes) c *= 0.74;      // hatched: this is held
     o = vec4(c, col.a); }`);
const heat = program(`in vec3 p; in vec3 n; in vec3 move; in float s; uniform mat4 mvp; uniform mat3 rot; uniform vec3 shift; uniform float grow; uniform float scale; out vec3 vn; out float vs; out float raw;
   void main(){ vn = rot * n; vs = s * scale; raw = s; gl_Position = mvp * vec4(p + shift + move * grow, 1.0); }`,
  `in vec3 vn; in float vs; in float raw; uniform float over; out vec4 o;
   vec3 ramp(float x){ x = 0.09 + 0.83 * clamp(x, 0.0, 1.0);                  // the "turbo" colours: blue, green, yellow, red, even to the eye
     vec4 a = vec4(1.0, x, x * x, x * x * x); vec2 b = a.zw * a.z;
     return vec3(dot(a, vec4(0.13572138, 4.61539260, -42.66032258, 132.13108234)) + dot(b, vec2(-152.94239396, 59.28637943)),
                 dot(a, vec4(0.09140261, 2.19418839, 4.84296658, -14.18503333)) + dot(b, vec2(4.27729857, 2.82956604)),
                 dot(a, vec4(0.10667330, 12.64194608, -60.58204836, 110.36276771)) + dot(b, vec2(-89.90310912, 27.34824973))); }
   void main(){ vec3 n = normalize(vn); if (n.z < 0.0) n = -n;
     float key = max(dot(n, normalize(vec3(-0.45, 0.65, 0.60))), 0.0), fill = max(dot(n, normalize(vec3(0.75, 0.05, 0.45))), 0.0);
     vec3 col = ramp(vs) * (0.36 + 0.18 * (0.5 + 0.5 * n.y) + 0.46 * key + 0.16 * fill);
     if (raw >= over) col = vec3(1.0, 0.12, 0.72) * (0.55 + 0.45 * key + 0.2 * fill);      // past what it can take
     o = vec4(col + pow(max(dot(n, normalize(vec3(-0.25, 0.40, 1.0))), 0.0), 40.0) * 0.18 + pow(1.0 - n.z, 3.0) * vec3(0.10, 0.13, 0.20), 1.0); }`);
const wire = program(`in vec3 p; in vec3 move; uniform mat4 mvp; uniform vec3 shift; uniform float grow;
   void main(){ gl_Position = mvp * vec4(p + shift + move * grow, 1.0); gl_Position.z -= 0.0004 * gl_Position.w; }`,
  `uniform vec4 col; out vec4 o; void main(){ o = col; }`);

const redraw = () => { stress.rev++; };
const minus = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]], cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
const dot3 = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2], units = (a) => { const l = Math.hypot(...a); return l ? a.map((v) => v / l) : [0, 0, 0]; };

// ---------------------------------------------------------------- the faces of a part
function weld(tri) {                                      // the same number for corners that are in the same place
  const ids = new Map(), corner = new Int32Array(tri.length / 3);
  const lo = [Infinity, Infinity, Infinity];
  let big = 0;
  for (let i = 0; i < tri.length; i++) lo[i % 3] = Math.min(lo[i % 3], tri[i]);
  for (let i = 0; i < tri.length; i++) big = Math.max(big, tri[i] - lo[i % 3]);
  const step = big / 60000 || 1;
  for (let c = 0; c < corner.length; c++) {
    const key = Math.round((tri[c * 3] - lo[0]) / step) + Math.round((tri[c * 3 + 1] - lo[1]) / step) * 131072 + Math.round((tri[c * 3 + 2] - lo[2]) / step) * 17179869184;
    let id = ids.get(key);
    if (id === undefined) ids.set(key, id = ids.size);
    corner[c] = id;
  }
  return { corner, count: ids.size };
}
function findFaces(tri) {                                 // triangles -> flat patches, and which patches carry on smoothly into each other (a round hole)
  const n = tri.length / 9, { corner, count } = weld(tri), normal = new Float32Array(n * 3), area = new Float32Array(n);
  for (let t = 0; t < n; t++) {
    const at = (k) => [tri[t * 9 + k * 3], tri[t * 9 + k * 3 + 1], tri[t * 9 + k * 3 + 2]], c = cross(minus(at(1), at(0)), minus(at(2), at(0)));
    area[t] = Math.hypot(...c) / 2;
    normal.set(units(c), t * 3);
  }
  const next = new Int32Array(n * 3).fill(-1), edges = new Map();
  for (let t = 0; t < n; t++) for (let e = 0; e < 3; e++) {
    const a = corner[t * 3 + e], b = corner[t * 3 + (e + 1) % 3], key = Math.min(a, b) * count + Math.max(a, b);
    if (a === b) continue;
    const other = edges.get(key);
    if (other === undefined) edges.set(key, t * 3 + e);
    else if (other >= 0) { next[t * 3 + e] = (other / 3) | 0; next[other] = t; edges.set(key, -1); }
  }
  const cos = (a, b) => normal[a * 3] * normal[b * 3] + normal[a * 3 + 1] * normal[b * 3 + 1] + normal[a * 3 + 2] * normal[b * 3 + 2];
  const flat = new Int32Array(n).fill(-1), size = [];
  for (let s = 0; s < n; s++) {
    if (flat[s] >= 0 || !area[s]) continue;
    const todo = [s];
    let sum = 0;
    flat[s] = size.length;
    while (todo.length) {
      const t = todo.pop();
      sum += area[t];
      for (let e = 0; e < 3; e++) {
        const o = next[t * 3 + e];
        if (o >= 0 && flat[o] < 0 && (!area[o] || cos(s, o) > 0.9998)) { flat[o] = size.length; todo.push(o); }
      }
    }
    size.push(sum);
  }
  const smooth = size.map(() => new Set());
  for (let t = 0; t < n; t++) for (let e = 0; e < 3; e++) {
    const o = next[t * 3 + e];
    if (o >= 0 && flat[o] >= 0 && flat[t] >= 0 && flat[o] !== flat[t] && cos(t, o) > 0.88) smooth[flat[t]].add(flat[o]);
  }
  return { tri, normal, area, flat, size, smooth };
}
function faceOf(f, t) {                                   // the whole face around this triangle: a flat side, or all the way round a hole
  const found = new Set([f.flat[t]]), todo = [f.flat[t]];
  while (todo.length) {
    const a = todo.pop();
    for (const b of f.smooth[a]) if (!found.has(b) && f.size[b] < f.size[a] * 4 && f.size[b] > f.size[a] / 4) { found.add(b); todo.push(b); }
  }
  return found;
}
function creases(pos, move) {                             // the sharp edges of the coloured shape, which bend with it
  const n = pos.length / 9, { corner, count } = weld(pos), seen = new Map(), p = [], m = [], normal = new Array(n);
  const at = (t, k) => [pos[t * 9 + k * 3], pos[t * 9 + k * 3 + 1], pos[t * 9 + k * 3 + 2]];
  for (let t = 0; t < n; t++) normal[t] = units(cross(minus(at(t, 1), at(t, 0)), minus(at(t, 2), at(t, 0))));
  for (let t = 0; t < n; t++) for (let e = 0; e < 3; e++) {
    const a = corner[t * 3 + e], b = corner[t * 3 + (e + 1) % 3], key = Math.min(a, b) * count + Math.max(a, b);
    if (a === b) continue;
    const other = seen.get(key);
    if (other === undefined) seen.set(key, t);
    else if (dot3(normal[t], normal[other]) < 0.866) for (const k of [e, (e + 1) % 3]) {
      p.push(...at(t, k));
      m.push(move[t * 9 + k * 3], move[t * 9 + k * 3 + 1], move[t * 9 + k * 3 + 2]);
    }
  }
  return p.length ? shape(wire, { p: [new Float32Array(p), 3], move: [new Float32Array(m), 3] }, p.length / 3) : null;
}
const trianglesOf = (set) => { const out = []; stress.faces.flat.forEach((f, t) => { if (set.has(f)) out.push(t); }); return out; };
const shift = () => model.all[stress.part].off.map((v) => v * parts.apart);

function triangleAt(x, y) {                               // the triangle under the mouse, or -1
  const m = matrices(canvas.width, canvas.height).mvp, off = shift(), f = stress.faces, px = (x / canvas.clientWidth) * 2 - 1, py = 1 - (y / canvas.clientHeight) * 2;
  let best = Infinity, hit = -1;
  const X = [0, 0, 0], Y = [0, 0, 0], Z = [0, 0, 0];
  for (let t = 0; t < f.tri.length / 9; t++) {
    let ok = true;
    for (let k = 0; k < 3; k++) {
      const a = f.tri[t * 9 + k * 3] + off[0], b = f.tri[t * 9 + k * 3 + 1] + off[1], c = f.tri[t * 9 + k * 3 + 2] + off[2], w = m[3] * a + m[7] * b + m[11] * c + m[15];
      if (w <= 0) ok = false;
      X[k] = (m[0] * a + m[4] * b + m[8] * c + m[12]) / w; Y[k] = (m[1] * a + m[5] * b + m[9] * c + m[13]) / w; Z[k] = (m[2] * a + m[6] * b + m[10] * c + m[14]) / w;
    }
    const all = (X[1] - X[0]) * (Y[2] - Y[0]) - (Y[1] - Y[0]) * (X[2] - X[0]);
    if (!ok || !all) continue;
    const u = ((px - X[0]) * (Y[2] - Y[0]) - (py - Y[0]) * (X[2] - X[0])) / all, v = ((X[1] - X[0]) * (py - Y[0]) - (Y[1] - Y[0]) * (px - X[0])) / all;
    if (u < 0 || v < 0 || u + v > 1) continue;
    const z = Z[0] + u * (Z[1] - Z[0]) + v * (Z[2] - Z[0]);
    if (z < best) { best = z; hit = t; }
  }
  return hit;
}

// ---------------------------------------------------------------- things to draw
function shape(prog, attrs, count) {                      // attrs: name -> [numbers, how many each]
  const vao = gl.createVertexArray();
  gl.bindVertexArray(vao);
  const bufs = Object.entries(attrs).map(([k, [data, size]]) => buffer(data, gl.getAttribLocation(prog, k), size));
  gl.bindVertexArray(null);
  return { vao, bufs, count };
}
function drop(s) { if (s) { s.bufs.forEach((b) => gl.deleteBuffer(b)); gl.deleteVertexArray(s.vao); } return null; }
function patch(list) {
  const p = new Float32Array(list.length * 9), n = new Float32Array(list.length * 9), f = stress.faces;
  list.forEach((t, i) => { p.set(f.tri.subarray(t * 9, t * 9 + 9), i * 9); for (let k = 0; k < 3; k++) n.set(f.normal.subarray(t * 3, t * 3 + 3), i * 9 + k * 3); });
  return list.length ? shape(tint, { p: [p, 3], n: [n, 3] }, list.length * 3) : null;
}
const upward = () => (view.tip ? [0, 0, 1] : [0, 1, 0]);
function direction() {                                    // which way the force goes, as an arrow of length 1
  const f = stress.faces, out = [0, 0, 0], up = upward();
  for (const t of trianglesOf(stress.pushed)) for (let k = 0; k < 3; k++) out[k] += f.normal[t * 3 + k] * f.area[t];
  const total = [...stress.pushed].reduce((s, i) => s + f.size[i], 0), round = Math.hypot(...out) < total * 0.2;
  if (stress.way === "down" || (round && (stress.way === "in" || stress.way === "out"))) return up.map((v) => (stress.way === "out" ? v : -v));        // a whole hole has no "into"
  if (stress.way === "up") return up;
  if (stress.way === "side") return stress.side % 2 ? cross(up, [1, 0, 0]).map((v) => (stress.side > 1 ? -v : v)) : [stress.side > 1 ? -1 : 1, 0, 0];
  return units(out).map((v) => (stress.way === "in" ? -v : v));
}
function arrows() {                                       // a few, spread over what is pushed, the way the load is
  const f = stress.faces, list = trianglesOf(stress.pushed), out = [0, 0, 0], spots = [];
  let total = 0, j = 0;
  const upto = list.map((t) => (total += f.area[t]));
  for (const t of list) for (let k = 0; k < 3; k++) out[k] += f.normal[t * 3 + k] * f.area[t];
  for (let i = 0; i < 240; i++) {                          // places spread evenly over the surface
    while (upto[j] < ((i + 0.5) / 240) * total && j < list.length - 1) j++;
    const t = list[j], r = Math.sqrt((i * 0.7548776662) % 1), s = (i * 0.569840291) % 1, w = [1 - r, r * (1 - s), r * s];
    spots.push([0, 1, 2].map((k) => w[0] * f.tri[t * 9 + k] + w[1] * f.tri[t * 9 + 3 + k] + w[2] * f.tri[t * 9 + 6 + k]));
  }
  const mid = [0, 1, 2].map((k) => spots.reduce((s, q) => s + q[k], 0) / spots.length), far = (a, b) => Math.hypot(...minus(a, b));
  const picked = [spots.reduce((a, b) => (far(b, mid) < far(a, mid) ? b : a))];
  while (picked.length < 5) {                             // each next one as far from the others as it can be
    let best = null, gap = view.size * 0.17;
    for (const q of spots) { const d = Math.min(...picked.map((c) => far(q, c))); if (d > gap) { gap = d; best = q; } }
    if (!best) break;
    picked.push(best);
  }
  const d = direction(), long = view.size * (picked.length > 1 ? 0.3 : 0.42), pulls = dot3(d, out) > total * 0.3;
  const a = units(cross(d, Math.abs(d[1]) < 0.9 ? [0, 1, 0] : [1, 0, 0])), b = cross(d, a), p = [], n = [];
  for (const spot of picked) {
    const from = spot.map((v, k) => v - (pulls ? 0 : d[k] * long));                  // it ends at the face, or leaves from it when it pulls
    const at = (along, r, g) => from.map((v, k) => v + d[k] * along * long + (a[k] * Math.cos(g) + b[k] * Math.sin(g)) * r * long), nor = (g) => a.map((v, k) => v * Math.cos(g) + b[k] * Math.sin(g));
    for (let i = 0; i < 24; i++) {
      const g = (i / 24) * 2 * Math.PI, h = ((i + 1) / 24) * 2 * Math.PI;
      for (const [z0, r0, z1, r1] of [[0, 0, 0, 0.034], [0, 0.034, 0.64, 0.034], [0.64, 0.034, 0.64, 0.11], [0.64, 0.11, 1, 0]]) {
        p.push(...at(z0, r0, g), ...at(z0, r0, h), ...at(z1, r1, h), ...at(z0, r0, g), ...at(z1, r1, h), ...at(z1, r1, g));
        n.push(...nor(g), ...nor(h), ...nor(h), ...nor(g), ...nor(h), ...nor(g));
      }
    }
  }
  return shape(tint, { p: [new Float32Array(p), 3], n: [new Float32Array(n), 3] }, p.length / 3);
}

stress.covers = (i) => stress.on && stress.got && i === stress.part;                   // the coloured one is drawn in its place
stress.look = () => [stress.rev, stress.grow, stress.reveal, view.aside].join();
stress.step = (dt) => {                                   // it moves over clear of the panel, the colours come up, and it bends slowly into place
  const room = stress.on || (window.motion && motion.on) || (window.tools && tools.on) ? 164 / canvas.clientHeight : 0, off = room - (view.aside || 0);
  view.aside = Math.abs(off) < 0.001 ? room : (view.aside || 0) + off * (1 - Math.exp(-9 * dt));
  stress.reveal = stress.got ? Math.min(1, stress.reveal + dt / 0.9) : 0;
  const want = stress.got && stress.bend ? 1 : 0, left = want - stress.grow;
  stress.grow = Math.abs(left) < 0.002 ? want : stress.grow + left * (1 - Math.exp(-4 * dt));
};
const kg = () => Math.max(0.01, +$("force").value || 0), force = () => kg() * G, material = () => MATERIALS[$("stuff").value];
const infill = () => (material()[2] === "print" ? Math.min(100, Math.max(0, Math.round(+$("fillpc").value || 0))) : 100);     // metal is metal all through
stress.draw = (m) => {
  const mark = $("weak");
  if (!stress.on || !stress.faces) { mark.hidden = true; return; }
  const off = shift(), got = stress.got, dpr = window.devicePixelRatio || 1;
  const set = (prog) => {
    gl.useProgram(prog);
    gl.uniformMatrix4fv(gl.getUniformLocation(prog, "mvp"), false, m.mvp);
    gl.uniformMatrix3fv(gl.getUniformLocation(prog, "rot"), false, m.rot);
    gl.uniform3fv(gl.getUniformLocation(prog, "shift"), off);
  };
  const number = (prog, name, v) => gl.uniform1f(gl.getUniformLocation(prog, name), v);
  const paint = (s, how = gl.TRIANGLES) => { gl.bindVertexArray(s.vao); gl.drawArrays(how, 0, s.count); };
  const colour = (prog, c) => gl.uniform4fv(gl.getUniformLocation(prog, "col"), c);
  gl.enable(gl.BLEND);
  gl.blendFuncSeparate(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA, gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
  if (got) {
    const bend = stress.grow * got.bigger, smooth = stress.reveal * stress.reveal * (3 - 2 * stress.reveal);
    set(heat);
    number(heat, "scale", smooth / got.peak);
    number(heat, "over", stress.reveal > 0.9 ? stress.over : 1e30);
    number(heat, "grow", bend);
    paint(got.shape);
    if (got.lines) {
      set(wire);
      number(wire, "grow", bend);
      colour(wire, [0.01, 0.02, 0.05, 0.5]);
      paint(got.lines, gl.LINES);
      if (stress.grow > 0.02) {                              // where it was before it bent
        number(wire, "grow", 0);
        colour(wire, [1, 1, 1, 0.34 * stress.grow]);
        paint(got.lines, gl.LINES);
      }
    }
  }
  set(tint);
  for (const [s, col, lift, stripes] of [[!got && stress.heldShape, [...HELD, 1], 0.0002, 3 * dpr], [!got && stress.pushedShape, [...PUSHED, 1], 0.0002, 0],
    [!got && stress.hover, [...(stress.mode === "held" ? HELD : PUSHED), 0.55], 0.0005, 0], [stress.arrows, [...PUSHED, 1], 0, 0]]) if (s) {
    colour(tint, col);
    number(tint, "lift", lift);
    number(tint, "stripes", stripes);
    paint(s);
  }
  gl.disable(gl.BLEND);
  gl.bindVertexArray(null);
  mark.hidden = !got;
  if (got) {
    const p = got.where.map((v, k) => v + off[k] + got.whereMove[k] * stress.grow * got.bigger), a = m.mvp, w = a[3] * p[0] + a[7] * p[1] + a[11] * p[2] + a[15];
    mark.style.left = ((a[0] * p[0] + a[4] * p[1] + a[8] * p[2] + a[12]) / w + 1) * 50 + "%";
    mark.style.top = (1 - (a[1] * p[0] + a[5] * p[1] + a[9] * p[2] + a[13]) / w) * 50 + "%";
    mark.style.opacity = stress.reveal;
    const now = performance.now();
    if (now - (got.looked || 0) > 250) { got.looked = now; got.hidden = !seen(); }
    mark.lastElementChild.textContent = stress.mark + (got.hidden ? " (behind, click to see)" : "");
    mark.classList.toggle("broken", stress.over < 1e30);
  }
};

// ---------------------------------------------------------------- the panel
const round2 = (v) => (v >= 100 ? Math.round(v / 10 ** (Math.floor(Math.log10(v)) - 1)) * 10 ** (Math.floor(Math.log10(v)) - 1) : +v.toPrecision(2)).toLocaleString("en-US", { maximumFractionDigits: 4 });
const weight = (k) => (k < 1 ? round2(k * 1000) + " g" : round2(k) + " kg");
function panel() {
  const count = (set) => {                                 // faces as you clicked them, not the little flat pieces of a round one
    if (!stress.faces) return "";
    const left = new Set(set);
    let n = 0;
    for (const f of set) if (left.has(f)) { n++; for (const g of faceOf(stress.faces, stress.faces.flat.indexOf(f))) left.delete(g); }
    return n ? `${n} face${n > 1 ? "s" : ""}` : "";
  };
  const got = stress.got, ready = stress.held.size && stress.pushed.size, f = force();
  for (const [k, number] of [["held", "1"], ["pushed", "2"]]) {
    const b = $(k), done = stress[k].size > 0;
    $(k + "n").textContent = count(stress[k]);
    b.classList.toggle("on", stress.mode === k);
    b.classList.toggle("done", done);
    b.querySelector("b").textContent = done ? "\u2713" : number;
  }
  for (const b of document.querySelectorAll("[data-way]")) b.classList.toggle("on", b.dataset.way === stress.way);
  $("kilos").textContent = "That is " + round2(f) + " N of force";
  $("forces").style.setProperty("--at", (100 * (+$("forces").value + 1)) / 4 + "%");
  $("setup").hidden = $("ways").hidden = $("test").hidden = !!got;
  $("printing").hidden = material()[2] !== "print";
  for (const b of document.querySelectorAll("[data-walls]")) b.classList.toggle("on", +b.dataset.walls === stress.walls);
  $("fills").style.setProperty("--at", $("fills").value + "%");
  $("result").classList.toggle("stale", !!(got && stress.busy));
  $("kilos").hidden = !!got;
  $("result").hidden = $("after").hidden = $("legend").hidden = !got;
  $("testhint").textContent = !stress.faces ? "Getting the part ready" : stress.problem || (got && stress.busy ? "Working it out again, a few seconds" : "");
  $("testhint").classList.toggle("bad", !!stress.problem);
  $("testhint").hidden = !$("testhint").textContent;
  $("test").disabled = !ready || !!stress.busy;
  $("test").classList.toggle("busy", !!stress.busy);
  $("test").querySelector("span").textContent = stress.busy ? "Working it out" : "Test it";
  $("small").hidden = !got;
  if (!got) return;
  const [stiff, strong, note] = material(), top = got.peak * f, times = strong / top, bends = (got.most * f) / stiff, far = bends > got.span * 0.1;
  const how = times < 1 ? "no" : times < 1.5 ? "close" : "yes";
  const breaks = strong / got.peak / G, word = note === "print" ? "break" : "bend for good";          // the weight it takes, in kg
  $("verdict").textContent = how === "no" ? "It will " + word : how === "close" ? "It only just holds" : "It holds";
  $("verdict").className = $("gaugefill").className = how;
  $("breaklabel").textContent = note === "print" ? "Breaks at" : "Bends for good at";
  $("factor").textContent = breaks >= 1000 ? "1,000+" : round2(breaks);
  $("gaugefill").style.width = Math.min(100, 100 / times) + "%";
  $("used").textContent = times < 1 ? `Your ${weight(kg())} is ${round2(1 / times)}\u00d7 more than it can take` : `Your ${weight(kg())} is ${Math.max(1, Math.round(100 / times))}% of that`;
  $("safety").textContent = times > 100 ? "100+" : round2(times);
  $("bends").textContent = far ? "A lot" : bends < 0.001 ? "<0.001" : round2(bends);
  $("top").textContent = $("legendtop").textContent = round2(top);
  $("overkey").hidden = how !== "no";
  $("bend").classList.toggle("on", stress.bend);
  $("small").textContent = (far ? "It would bend very far, so take this as rough. " : "") + (times > 100 ? "Barely strained: try pushing further from the hold. " : "")
    + (note === "print" ? (got.infill < 100 ? `An estimate: ${got.walls} walls, ${got.infill}% infill.` : "An estimate for a solid print.") : `An estimate for ${$("stuff").value.toLowerCase()} (${note}).`) + (got.mm ? "" : " Sizes read as mm.");
  stress.mark = (how === "no" ? "Breaks here" : "Breaks here first") + " \u00b7 " + (breaks >= 1000 ? "over 1,000 kg" : weight(breaks));
  if (note !== "print") stress.mark = stress.mark.replace("Breaks", "Gives");
  stress.over = how === "no" ? strong / f : 1e30;          // stress (for 1 N) above this has gone past what the material takes
  redraw();
}
function seen() {                                          // is the place really in sight, with nothing of the part in front of it?
  const g = stress.got, m = matrices(canvas.width, canvas.height), a = m.mvp, off = shift(), p = g.pos;
  if (m.rot[2] * g.whereNormal[0] + m.rot[5] * g.whereNormal[1] + m.rot[8] * g.whereNormal[2] < 0.15) return false;      // turned away
  const X = [0, 0, 0], Y = [0, 0, 0], W = [0, 0, 0];
  const put = (k, x, y, z) => { W[k] = a[3] * x + a[7] * y + a[11] * z + a[15]; X[k] = (a[0] * x + a[4] * y + a[8] * z + a[12]) / W[k]; Y[k] = (a[1] * x + a[5] * y + a[9] * z + a[13]) / W[k]; };
  put(0, ...g.where.map((v, k) => v + off[k]));
  const px = X[0], py = Y[0], near = W[0] - view.size * 0.04;
  for (let t = 0; t < p.length; t += 9) {
    for (let k = 0; k < 3; k++) put(k, p[t + k * 3] + off[0], p[t + k * 3 + 1] + off[1], p[t + k * 3 + 2] + off[2]);
    const all = (X[1] - X[0]) * (Y[2] - Y[0]) - (Y[1] - Y[0]) * (X[2] - X[0]);
    if (!all) continue;
    const u = ((px - X[0]) * (Y[2] - Y[0]) - (py - Y[0]) * (X[2] - X[0])) / all, v = ((X[1] - X[0]) * (py - Y[0]) - (Y[1] - Y[0]) * (px - X[0])) / all;
    if (u >= 0 && v >= 0 && u + v <= 1 && W[0] + u * (W[1] - W[0]) + v * (W[2] - W[0]) < near) return false;
  }
  return true;
}
function showBreak() {                                     // turn the model until the place is in sight
  const g = stress.got, n = view.tip ? [g.whereNormal[0], -g.whereNormal[2], g.whereNormal[1]] : g.whereNormal;
  if (seen()) return;
  const yaw = Math.atan2(-n[0], n[2]), pitch = Math.atan2(n[1], Math.hypot(n[0], n[2])), was = view.q;
  let best = null;
  for (const [a, b] of [[0.4, 0.3], [-0.4, 0.3], [0, 0], [0.8, 0.5], [-0.8, 0.5], [0, 0.8], [0.4, -0.4], [-0.4, -0.4]]) {
    view.q = facing(yaw + a, pitch + b);
    if (seen()) { best = view.q; break; }
  }
  view.q = was;
  goal = best || facing(yaw + 0.4, pitch + 0.3);
  view.vYaw = view.vPitch = 0;
}
let hoverAt = 0, hoverOn = -1;
function unhover() {
  if (stress.hover) { stress.hover = drop(stress.hover); redraw(); }
  hoverOn = -1;
  canvas.style.cursor = "";
}
function chosen() {                                       // the faces, or the direction, have changed
  stress.asked = 0;
  stress.busy = 0;
  if (stress.got) { drop(stress.got.shape); drop(stress.got.lines); stress.got = null; stress.grow = stress.reveal = 0; parts.rev++; }
  stress.problem = "";
  unhover();
  drop(stress.heldShape); drop(stress.pushedShape); drop(stress.arrows);
  stress.heldShape = stress.faces && patch(trianglesOf(stress.held));
  stress.pushedShape = stress.faces && patch(trianglesOf(stress.pushed));
  stress.arrows = stress.pushed.size ? arrows() : null;
  redraw();
  panel();
}
function point(i) {                                       // light up a part while you choose which one to test
  parts.picked = new Set(i < 0 ? [] : [i]);
  parts.rev++;
}
canvas.addEventListener("pointermove", (e) => {           // shows what a click would take
  if (e.buttons || !model || performance.now() - hoverAt < 40) return;
  if (!stress.asking && !(stress.on && stress.faces && !stress.got)) return;
  hoverAt = performance.now();
  const t = stress.asking ? partAt(e.clientX, e.clientY) : triangleAt(e.clientX, e.clientY);
  const on = stress.asking || t < 0 ? t : stress.faces.flat[t];
  if (on === hoverOn) return;
  unhover();
  hoverOn = on;
  if (stress.asking) point(on);
  else if (on >= 0) stress.hover = patch(trianglesOf(faceOf(stress.faces, t)));
  canvas.style.cursor = on >= 0 ? "pointer" : "";
  redraw();
});
canvas.addEventListener("pointerleave", () => { if (stress.asking) point(-1); unhover(); });

stress.click = (x, y) => {                                // true: the click was for the test
  if (stress.asking) {
    const i = partAt(x, y);
    if (i >= 0) stress.enter(i);
    return true;
  }
  if (!stress.on) return false;
  const t = stress.faces ? triangleAt(x, y) : -1;
  if (t < 0 || stress.faces.flat[t] < 0) return true;
  if (stress.got) return true;                            // "Change setup" first: a stray click would throw the answer away
  const face = faceOf(stress.faces, t), mine = stress[stress.mode], other = stress[stress.mode === "held" ? "pushed" : "held"], had = mine.has(stress.faces.flat[t]);
  for (const f of face) { other.delete(f); if (had) mine.delete(f); else mine.add(f); }
  chosen();
  return true;
};

stress.start = () => {                                    // the button
  if (!model) return;
  if (stress.on || stress.asking) return stress.leave();
  if (window.motion) motion.leave();
  if (window.tools) tools.leave();
  const shownOnes = parts.alone ? [...parts.alone] : parts.picked.size ? [...parts.picked] : model.all.length === 1 ? [0] : [];
  if (shownOnes.length === 1) return stress.enter(shownOnes[0]);
  stress.asking = true;
  $("stressbtn").classList.add("on");
  clearTimeout(saying);
  $("say").textContent = "Click the part you want to test.";
  $("say").hidden = false;
};
stress.enter = async (i) => {
  stress.asking = false;
  unhover();
  point(-1);
  $("say").hidden = true;
  Object.assign(stress, { on: true, part: i, faces: null, mode: "held", way: "in", side: 0, bend: true, problem: "" });
  stress.held.clear(); stress.pushed.clear();
  stress.mine = model.all.length > 1 && !(parts.alone && parts.alone.size === 1);
  if (stress.mine) isolate([i]);
  if (view.spin) $("spin").onclick();
  document.body.classList.add("testing");
  $("stressbtn").classList.add("on");
  $("testname").textContent = model.all.length > 1 ? title(model.all[i], i) : $("name").textContent;
  panel();
  const [piece, , from, corners] = model.all[i].at, id = shown;
  try {
    const buf = await (await fetch(`mesh/${id}/${piece}`)).arrayBuffer();
    if (!stress.on || stress.part !== i || id !== shown) return;
    const start = 4 + new DataView(buf).getUint32(0, true) + from * 12;
    stress.faces = findFaces(new Float32Array(buf.slice(start, start + corners * 12)));
  } catch (err) { stress.problem = "I couldn't get this part ready."; }
  chosen();
};
stress.leave = () => {
  if (stress.asking) { $("say").hidden = true; point(-1); }
  stress.asking = false;
  unhover();
  $("stressbtn").classList.remove("on");
  if (!stress.on) return;
  stress.held.clear(); stress.pushed.clear();
  chosen();
  stress.on = false;
  stress.faces = null;
  $("weak").hidden = true;
  document.body.classList.remove("testing");
  if (stress.mine && model && parts.alone) rejoin();
  redraw();
};

$("test").onclick = async () => {
  const [piece, k] = model.all[stress.part].at, asked = stress.asked = stress.busy = performance.now() + Math.random();
  const asking = { infill: infill(), walls: stress.walls };
  stress.problem = "";
  unhover();
  panel();
  let problem = "", got = null;
  try {
    const res = await fetch(`stress/${shown}/${piece}/${k}`, { method: "POST", body: JSON.stringify({ held: trianglesOf(stress.held), pushed: trianglesOf(stress.pushed), way: direction(), ...asking }) });
    if (!res.ok) throw 0;
    const buf = await res.arrayBuffer(), n = new DataView(buf).getUint32(0, true), note = JSON.parse(new TextDecoder().decode(new Uint8Array(buf, 4, n)));
    if (note.error) problem = note.error;
    else {
      let at = 4 + n;
      const take = (count) => { const a = new Float32Array(buf, at, count); at += count * 4; return a; };
      if (asked !== stress.asked) return;
      const c = note.corners, attrs = { p: [take(c * 3), 3], n: [take(c * 3), 3], move: [take(c * 3), 3], s: [take(c), 1] };
      const p = model.all[stress.part], span = Math.hypot(...p.hi.map((v, i) => v - p.lo[i]));
      let near = Infinity, spot = 0;
      for (let i = 0; i < c; i++) { const d = Math.hypot(attrs.p[0][i * 3] - note.where[0], attrs.p[0][i * 3 + 1] - note.where[1], attrs.p[0][i * 3 + 2] - note.where[2]); if (d < near) { near = d; spot = i; } }
      got = { ...note, ...asking, pos: attrs.p[0], shape: shape(heat, attrs, c), lines: creases(attrs.p[0], attrs.move[0]), span, bigger: (span * 0.06) / (note.most || 1), whereMove: [...attrs.move[0].subarray(spot * 3, spot * 3 + 3)], whereNormal: [...attrs.n[0].subarray(spot * 3, spot * 3 + 3)] };
    }
  } catch (err) { problem = "That didn't work. Try it again."; }
  if (asked !== stress.asked) return;
  stress.busy = 0;
  stress.problem = problem;
  if (stress.got) { drop(stress.got.shape); drop(stress.got.lines); }
  stress.got = got;
  stress.grow = stress.reveal = 0;
  parts.rev++;
  redraw();
  panel();
  if (got) showBreak();
};
for (const k of ["held", "pushed"]) $(k).onclick = () => { stress.mode = k; unhover(); panel(); };
for (const b of document.querySelectorAll("[data-way]")) b.onclick = () => {
  if (b.dataset.way === "side" && stress.way === "side") stress.side = (stress.side + 1) % 4;                 // each click turns it a quarter
  stress.way = b.dataset.way;
  chosen();
};
$("stuff").replaceChildren(...Object.keys(MATERIALS).map((m) => new Option(m, m)));
const again = () => {                                      // the infill or walls changed what is being tested
  panel();
  if (stress.got && (stress.got.infill !== infill() || (infill() < 100 && stress.got.walls !== stress.walls))) $("test").onclick();
};
$("stuff").onchange = again;
$("fills").oninput = () => { $("fillpc").value = $("fills").value; panel(); };
$("fillpc").oninput = () => { $("fills").value = infill(); panel(); };
$("fills").onchange = $("fillpc").onchange = () => { $("fillpc").value = $("fills").value = infill(); again(); };
for (const b of document.querySelectorAll("[data-walls]")) b.onclick = () => { stress.walls = +b.dataset.walls; again(); };
$("forces").oninput = () => { $("force").value = round2(10 ** (+$("forces").value)).replace(/,/g, ""); panel(); };
$("force").oninput = () => { $("forces").value = Math.log10(kg()); panel(); };
$("bend").onclick = () => { stress.bend = !stress.bend; panel(); };
$("change").onclick = chosen;
$("weak").onclick = showBreak;
$("testdone").onclick = stress.leave;
$("stressbtn").onclick = stress.start;
window.stress = stress;
return stress;
})();
