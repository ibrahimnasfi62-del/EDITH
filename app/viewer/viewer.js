"use strict";
// The 3D view: its own small WebGL renderer, mouse control, and hand control through the camera.
const $ = (id) => document.getElementById(id);
const canvas = $("gl");
const gl = canvas.getContext("webgl2", { antialias: true, alpha: true, premultipliedAlpha: false });

// ---------------------------------------------------------------- shaders
function program(vs, fs) {
  const p = gl.createProgram();
  for (const [type, src] of [[gl.VERTEX_SHADER, vs], [gl.FRAGMENT_SHADER, fs]]) {
    const s = gl.createShader(type);
    gl.shaderSource(s, "#version 300 es\nprecision highp float;\n" + src);
    gl.compileShader(s);
    if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s));
    gl.attachShader(p, s);
  }
  gl.linkProgram(p);
  return p;
}
// Every part has a spot in a small table (a texture): where it moves when pulled apart, and 0 hidden, 1 shown, 2 picked. So a whole
// model is still drawn in one go, however many parts are hidden or moved.
const PART = `uniform highp sampler2D info, moved; uniform float apart; in float id;
   vec4 pose(int k){ int i = int(id + 0.5); return texelFetch(moved, ivec2((i & 1023) * 2 + k, i >> 10), 0); }                  // turned (a quaternion), then shifted
   vec3 spun(vec3 v){ vec4 q = pose(0); return v + 2.0 * cross(q.xyz, cross(q.xyz, v) + q.w * v); }
   vec4 part(){ int i = int(id + 0.5); return texelFetch(info, ivec2(i & 1023, i >> 10), 0); }
   vec4 place(mat4 mvp, vec3 p, vec4 d){ return d.w < 0.5 ? vec4(2.0, 2.0, 2.0, 1.0) : mvp * vec4(spun(p) + pose(1).xyz + d.xyz * apart, 1.0); }
`;
const solid = program(PART +
  `in vec3 p; in vec3 n; in vec3 c; uniform mat4 mvp; uniform mat3 rot; uniform float through; out vec3 vn; out vec3 vc;
   void main(){ vec4 d = part(); vn = rot * spun(n); vc = mix(c, vec3(1.0), 0.07); if (d.w > 1.5 && d.w < 2.5) vc = mix(vc, vec3(0.20, 0.55, 1.0), 0.7);
     gl_Position = (d.w > 2.5) == (through > 0.5) ? place(mvp, p, d) : vec4(2.0, 2.0, 2.0, 1.0); }`,        // see-through parts are drawn afterwards
  `in vec3 vn; in vec3 vc; uniform float through; out vec4 o;
   void main(){
     vec3 n = normalize(vn); if (n.z < 0.0) n = -n;
     float key  = max(dot(n, normalize(vec3(-0.45, 0.65, 0.60))), 0.0);
     float fill = max(dot(n, normalize(vec3( 0.75, 0.05, 0.45))), 0.0);
     float sky  = 0.5 + 0.5 * n.y;
     float spec = pow(max(dot(n, normalize(vec3(-0.25, 0.40, 1.0))), 0.0), 40.0);
     float rim  = pow(1.0 - n.z, 3.0);
     vec3 col = vc * (0.20 + 0.22 * sky + 0.55 * key + 0.20 * fill) + spec * 0.22 + rim * vec3(0.16, 0.20, 0.28);
     o = vec4(col, 1.0);
     if (through > 0.5) o = vec4(vec3(0.55, 0.68, 0.88), 0.035 + 0.30 * pow(1.0 - n.z, 2.5));
   }`);
const which = program(PART + `in vec3 p; uniform mat4 mvp; flat out float at; void main(){ at = id + 1.0; gl_Position = place(mvp, p, part()); }`,
  `flat in float at; out vec4 o; void main(){ float r = mod(at, 256.0); o = vec4(r / 255.0, (at - r) / 65280.0, 0.0, 1.0); }`);      // for finding what you clicked
const lines = program(PART +
  `in vec3 p; uniform mat4 mvp; flat out float thin; void main(){ vec4 d = part(); thin = d.w > 2.5 ? 1.0 : 0.0; gl_Position = place(mvp, p, d); gl_Position.z -= 0.0003 * gl_Position.w; }`,
  `flat in float thin; out vec4 o; void main(){ o = thin > 0.5 ? vec4(0.62, 0.74, 0.92, 0.17) : vec4(0.02, 0.03, 0.05, 0.55); }`);

// ---------------------------------------------------------------- model
let model = null;                      // {pieces, lo, hi, mid, size, radius, all: the parts}
// q is which way it faces, as a quaternion [x, y, z, w], so it can be turned any way at all.
const view = { q: [0, 0, 0, 1], dist: 1, panX: 0, panY: 0, vYaw: 0, vPitch: 0, spin: false, edges: true, tip: false, mid: [0, 0, 0], size: 1 };     // mid, size: what it is looking at (see aim in parts.js)
let goal = null;                       // where a view button is taking it
const VIEWS = { iso: [-0.7, 0.45], front: [0, 0], side: [-Math.PI / 2, 0], top: [0, Math.PI / 2] };

const facing = (yaw, pitch) => mul(about([1, 0, 0], pitch), about([0, 1, 0], yaw));      // the rest of the turning maths is in hands.js

function buffer(data, loc, size) {
  const b = gl.createBuffer();
  gl.bindBuffer(gl.ARRAY_BUFFER, b);
  gl.bufferData(gl.ARRAY_BUFFER, data, gl.STATIC_DRAW);
  gl.enableVertexAttribArray(loc);
  gl.vertexAttribPointer(loc, size, data instanceof Uint16Array ? gl.UNSIGNED_SHORT : gl.FLOAT, false, 0, 0);
  return b;
}

function addPiece(buf, piece) {
  const n = new DataView(buf).getUint32(0, true);
  const note = JSON.parse(new TextDecoder().decode(new Uint8Array(buf, 4, n)));
  let at = 4 + n;
  const next = (count) => { const a = new Float32Array(buf, at, count); at += count * 4; return a; };
  const start = model ? model.all.length : 0, ids = new Uint16Array(note.corners), edgeIds = new Uint16Array(note.edges);
  let a = 0, b = 0;
  note.list.forEach((p, i) => { ids.fill(start + i, a, (a += p.corners)); edgeIds.fill(start + i, b, (b += p.edges)); });
  const vao = gl.createVertexArray(), edgeVao = gl.createVertexArray(), whichVao = gl.createVertexArray();
  gl.bindVertexArray(vao);
  const bufs = ["p", "n", "c"].map((k) => buffer(next(note.corners * 3), gl.getAttribLocation(solid, k), 3));
  bufs.push(buffer(ids, gl.getAttribLocation(solid, "id"), 1));
  gl.bindVertexArray(whichVao);
  for (const [k, from, size, type] of [["p", 0, 3, gl.FLOAT], ["id", 3, 1, gl.UNSIGNED_SHORT]]) {
    const loc = gl.getAttribLocation(which, k);
    gl.bindBuffer(gl.ARRAY_BUFFER, bufs[from]);
    gl.enableVertexAttribArray(loc);
    gl.vertexAttribPointer(loc, size, type, false, 0, 0);
  }
  gl.bindVertexArray(edgeVao);
  bufs.push(buffer(next(note.edges * 3), gl.getAttribLocation(lines, "p"), 3));
  bufs.push(buffer(edgeIds, gl.getAttribLocation(lines, "id"), 1));
  gl.bindVertexArray(null);
  const first = !model;
  if (first) model = { pieces: [], lo: [...note.lo], hi: [...note.hi], all: [] };
  model.pieces.push({ vao, whichVao, count: note.corners, edgeVao, edgeCount: note.edges, bufs });
  let from = 0;
  note.list.forEach((p, k) => { model.all.push({ ...p, hidden: false, at: [piece, k, from, p.corners] }); from += p.corners; });      // at: where its shape is
  for (let k = 0; k < 3; k++) { model.lo[k] = Math.min(model.lo[k], note.lo[k]); model.hi[k] = Math.max(model.hi[k], note.hi[k]); }
  model.size = model.lo.map((v, k) => model.hi[k] - v);
  model.mid = model.lo.map((v, k) => (model.hi[k] + v) / 2);
  const was = model.radius;
  model.radius = Math.hypot(...model.size) / 2 || 1;
  spread();
  Object.assign(view, aim());
  if (first) home(); else view.dist *= model.radius / was;          // keeps it framed while it grows
}

function clearModel() {
  for (const p of model ? model.pieces : []) {
    p.bufs.forEach((b) => gl.deleteBuffer(b));
    gl.deleteVertexArray(p.vao);
    gl.deleteVertexArray(p.edgeVao);
    gl.deleteVertexArray(p.whichVao);
  }
  model = null;
  drawn = "";
  $("list").replaceChildren();
  tidy();
}

const table = gl.createTexture(), poses = gl.createTexture();
let tabled = -1, posed = "";
function useTable(prog) {                                 // hands the table of parts to the shaders, after sending any changes in it
  if (tabled !== parts.rev) {
    tabled = parts.rev;
    const rows = Math.ceil(model.all.length / 1024), data = new Float32Array(rows * 4096);
    model.all.forEach((p, i) => data.set([...p.off, p.hidden || (window.stress && stress.covers(i)) || (window.tools && tools.hides(i)) ? 0 : window.motion && motion.ghost(i) ? 3 : parts.picked.has(i) ? 2 : 1], i * 4));
    gl.bindTexture(gl.TEXTURE_2D, table);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA32F, 1024, rows, 0, gl.RGBA, gl.FLOAT, data);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.NEAREST);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.NEAREST);
  }
  const pose = `${window.motion ? motion.rev : 0}/${window.tools ? tools.rev : 0}/${model.all.length}`;
  if (posed !== pose) {                                   // and where each part has moved to (move.js)
    posed = pose;
    const rows = Math.ceil(model.all.length / 1024), data = new Float32Array(rows * 8192);
    model.all.forEach((p, i) => { if (window.motion) motion.write(data, i); else data[i * 8 + 3] = 1; if (window.tools) tools.write(data, i); });
    gl.activeTexture(gl.TEXTURE1);
    gl.bindTexture(gl.TEXTURE_2D, poses);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA32F, 2048, rows, 0, gl.RGBA, gl.FLOAT, data);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.NEAREST);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.NEAREST);
    gl.activeTexture(gl.TEXTURE0);
  }
  gl.useProgram(prog);
  gl.uniform1i(gl.getUniformLocation(prog, "moved"), 1);
  gl.bindTexture(gl.TEXTURE_2D, table);
  gl.uniform1f(gl.getUniformLocation(prog, "apart"), parts.apart);
}
const extent = () => {                                    // how far from the middle of the picture there can be something to draw
  const shift = Math.hypot(...view.mid.map((v, k) => v - model.mid[k]));
  return parts.alone ? view.size : model.radius + (parts.reach - model.radius) * parts.apart + shift;
};

let spot = null;
function partAt(x, y) {                                   // the number of the part drawn at this place on the page, or -1
  if (!spot) {
    spot = gl.createFramebuffer();
    gl.bindFramebuffer(gl.FRAMEBUFFER, spot);
    for (const [kind, where] of [[gl.RGBA8, gl.COLOR_ATTACHMENT0], [gl.DEPTH_COMPONENT24, gl.DEPTH_ATTACHMENT]]) {
      const r = gl.createRenderbuffer();
      gl.bindRenderbuffer(gl.RENDERBUFFER, r);
      gl.renderbufferStorage(gl.RENDERBUFFER, kind, 1, 1);
      gl.framebufferRenderbuffer(gl.FRAMEBUFFER, where, gl.RENDERBUFFER, r);
    }
  }
  const w = canvas.width, h = canvas.height, k = w / canvas.clientWidth, out = new Uint8Array(4);
  gl.bindFramebuffer(gl.FRAMEBUFFER, spot);
  gl.viewport(-Math.floor(x * k), -(h - 1 - Math.floor(y * k)), w, h);                // only the one dot under the mouse
  gl.clearColor(0, 0, 0, 0);
  gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
  gl.enable(gl.DEPTH_TEST);
  useTable(which);
  gl.uniformMatrix4fv(gl.getUniformLocation(which, "mvp"), false, matrices(w, h).mvp);
  for (const p of model.pieces) { gl.bindVertexArray(p.whichVao); gl.drawArrays(gl.TRIANGLES, 0, p.count); }
  gl.readPixels(0, 0, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, out);
  gl.bindVertexArray(null);
  gl.bindFramebuffer(gl.FRAMEBUFFER, null);
  return out[0] + out[1] * 256 - 1;
}

function home() {
  view.q = facing(...VIEWS.iso);
  Object.assign(view, aim());
  view.dist = view.size * 3.3;
  view.panX = view.panY = view.vYaw = view.vPitch = 0;
  goal = null;
}

// ---------------------------------------------------------------- loading
function waiting(text, error) {
  $("wait").hidden = !text;
  $("wait").classList.toggle("error", !!error);
  $("waittext").textContent = text || "";
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const status = async (id) => (await fetch("job/" + id)).json();

async function load(id) {
  clearModel();
  view.tip = false;
  $("tip").classList.remove("on");
  $("info").textContent = "";
  $("parts").hidden = $("say").hidden = true;
  for (const b of ["explode", "partsbtn"]) $(b).classList.add("dim");
  $("partsbtn").classList.remove("on");
  waiting("Preparing");
  const have = new Set();
  let own = false;
  try {
    while (id === shown) {
      const info = await status(id);
      if (info.error) throw new Error(info.error);
      $("name").textContent = info.name;
      document.title = "3D View - " + info.name;
      for (const i of info.built) {
        if (have.has(i)) continue;
        const res = await fetch(`mesh/${id}/${i}`);
        if (!res.ok) throw new Error("The file couldn't be loaded.");
        const buf = await res.arrayBuffer();
        if (id !== shown) return;
        have.add(i);
        addPiece(buf, i);
        waiting("");
      }
      const done = have.size + info.failed.length;
      if (info.pieces && done >= info.pieces) return finished(info);
      if (info.pieces > 1) model ? ($("info").textContent = `building ${done} of ${info.pieces}`) : waiting("Building the 3D shape");
      else if (info.pieces) waiting("Building the 3D shape");
      if (info.pieces && !info.building && !own) {               // the hidden page isn't running: build it here
        own = true;
        await sleep(300);
        buildPieces(await status(id), 2);
      }
      await sleep(200);
    }
  } catch (err) {
    if (id === shown) waiting(err.message || String(err), true);
  }
}

function finished(info) {
  if (!model) throw new Error("I couldn't build a shape from this file. Try saving it as STL and opening that.");
  const f = (v) => (v >= 100 ? v.toFixed(0) : +v.toPrecision(3));
  const units = info.kind === "step" || info.kind === "iges" ? "mm" : "units";
  $("info").textContent = `${f(model.size[0])} × ${f(model.size[2])} × ${f(model.size[1])} ${units}  ·  ${model.all.length} part${model.all.length > 1 ? "s" : ""}`
    + (info.failed.length ? `  ·  ${info.failed.length} of ${info.pieces} pieces missing` : "");
  listParts();
}

let shown = -1;
function watch() {                       // EDITH says which model to show, and when the bar has stretched out or is about to fold up
  const news = new EventSource("events");
  news.onmessage = (e) => {
    const { id, open, board: drawing } = JSON.parse(e.data);
    board.news(drawing && !drawing.kind ? drawing : null);
    screens.news(drawing && drawing.kind ? drawing : null);
    if (id !== shown && id > 0) { shown = id; load(id); }
    if (open === document.body.classList.contains("open")) return;
    document.body.classList.toggle("open", open);
    if (open && model) { tidy(); home(); }                             // each time from the start
    if (!open && !$("cam").hidden) $("hand").onclick();       // the camera never stays on out of sight
  };
}
$("close").onclick = () => fetch("close", { method: "POST" });

// ---------------------------------------------------------------- drawing
function matrices(w, h) {
  const [x, y, z, w1] = view.q;
  let rot = [1 - 2 * (y * y + z * z), 2 * (x * y + z * w1), 2 * (x * z - y * w1), 2 * (x * y - z * w1), 1 - 2 * (x * x + z * z), 2 * (y * z + x * w1),
    2 * (x * z + y * w1), 2 * (y * z - x * w1), 1 - 2 * (x * x + y * y)];                      // column by column
  if (view.tip) rot = [...rot.slice(0, 3), ...rot.slice(6, 9), ...rot.slice(3, 6).map((x) => -x)];   // for models drawn with Y up
  const f = 1 / Math.tan(0.30), near = Math.max(view.dist - extent() * 1.3, view.dist / 100), far = view.dist + extent() * 4;
  const a = f / (w / h), c = (far + near) / (near - far), d = (2 * far * near) / (near - far);
  const c0 = view.mid, at = [0, 1, 2].map((k) => -(rot[k] * c0[0] + rot[3 + k] * c0[1] + rot[6 + k] * c0[2]));
  at[0] += view.panX - (view.aside || 0) * view.dist * 0.62; at[1] += view.panY; at[2] -= view.dist;
  const mv = [rot[0], rot[1], rot[2], 0, rot[3], rot[4], rot[5], 0, rot[6], rot[7], rot[8], 0, ...at, 1];
  const mvp = new Float32Array(16);
  for (let col = 0; col < 4; col++) {
    const x = mv[col * 4], y = mv[col * 4 + 1], z = mv[col * 4 + 2], s = mv[col * 4 + 3];
    mvp.set([a * x, f * y, c * z + d * s, -z], col * 4);
  }
  return { mvp, rot: new Float32Array(rot) };
}

let last = performance.now();
let drawn = "";                        // what the last picture showed: the same again isn't drawn twice
document.addEventListener("visibilitychange", () => { drawn = ""; });
function frame(now) {
  if (stream && now - last < 7) { requestAnimationFrame(frame); return; }     // fast screens: every other frame, so the hand tracker gets its share
  const dt = Math.min(0.05, (now - last) / 1000);
  last = now;
  if (window.stress) stress.step(dt);
  if (window.motion) motion.step(dt);
  if (window.tools) tools.step(dt);
  const byHand = hands.step(now, dt);
  if (byHand.turn) view.q = unit(mul(byHand.turn, view.q));
  if (byHand.zoom !== 1) zoom(byHand.zoom);
  if (hands.holding) { goal = null; view.vYaw = view.vPitch = 0; }
  if (!hands.holding && !drag) {                      // after you let go it keeps turning, then settles
    spinBy(view.vYaw * dt + (view.spin ? 0.5 * dt : 0), view.vPitch * dt);
    const k = Math.exp(-4 * dt);
    view.vYaw *= k; view.vPitch *= k;
    if (goal) {
      const left = mul(goal, undo(view.q));
      view.q = unit(mul(part(left, 1 - Math.exp(-12 * dt)), view.q));
      if (turned(left) < 0.002) goal = null;
    }
  }
  if (model && parts.apart !== parts.want) {          // gliding apart or back together, always all in the picture
    const left = parts.want - parts.apart;
    parts.apart = Math.abs(left) < 0.0005 ? parts.want : parts.apart + left * (1 - Math.exp(-7 * dt));
  }
  if (model) {                                        // moving in on an isolated part or back out, without losing how far you had zoomed
    const to = aim(), k = 1 - Math.exp(-9 * dt), far = Math.abs(to.size / view.size - 1) + Math.hypot(...to.mid.map((v, i) => v - view.mid[i])) / to.size;
    const size = far < 0.001 ? to.size : view.size * Math.pow(to.size / view.size, k);
    view.mid = far < 0.001 ? to.mid : view.mid.map((v, i) => v + (to.mid[i] - v) * k);
    view.dist *= size / view.size;
    view.size = size;
  }
  const scale = window.devicePixelRatio || 1;
  const w = Math.round(canvas.clientWidth * scale), h = Math.round(canvas.clientHeight * scale);
  if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; }
  const shows = [w, h, view.dist, ...view.mid, view.panX, view.panY, view.tip, view.edges, ...view.q, model && model.pieces.length, model && model.radius, parts.apart, parts.rev, window.stress && stress.look(), window.motion && motion.rev, window.tools && tools.rev].join();
  if (shows === drawn) { requestAnimationFrame(frame); return; }
  drawn = shows;
  gl.viewport(0, 0, w, h);
  gl.clearColor(0, 0, 0, 0);
  gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
  if (model) {
    const m = matrices(w, h);
    gl.enable(gl.DEPTH_TEST);
    useTable(solid);
    gl.uniformMatrix4fv(gl.getUniformLocation(solid, "mvp"), false, m.mvp);
    gl.uniformMatrix3fv(gl.getUniformLocation(solid, "rot"), false, m.rot);
    gl.uniform1f(gl.getUniformLocation(solid, "through"), 0);
    for (const p of model.pieces) { gl.bindVertexArray(p.vao); gl.drawArrays(gl.TRIANGLES, 0, p.count); }
    if (window.motion && motion.through()) {             // the parts that stay still, as glass
      gl.enable(gl.BLEND);
      gl.blendFuncSeparate(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA, gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
      gl.depthMask(false);
      gl.uniform1f(gl.getUniformLocation(solid, "through"), 1);
      for (const p of model.pieces) { gl.bindVertexArray(p.vao); gl.drawArrays(gl.TRIANGLES, 0, p.count); }
      gl.depthMask(true);
      gl.disable(gl.BLEND);
    }
    if (view.edges) {
      gl.enable(gl.BLEND);
      gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
      useTable(lines);
      gl.uniformMatrix4fv(gl.getUniformLocation(lines, "mvp"), false, m.mvp);
      for (const p of model.pieces) if (p.edgeCount) { gl.bindVertexArray(p.edgeVao); gl.drawArrays(gl.LINES, 0, p.edgeCount); }
      gl.disable(gl.BLEND);
    }
    gl.bindVertexArray(null);
    if (window.stress) stress.draw(m);
  }
  requestAnimationFrame(frame);
}

// ---------------------------------------------------------------- moving it
function spinBy(yaw, pitch) {                         // round the model's own upright, and tipped towards or away from you
  if (yaw || pitch) view.q = unit(mul(about([1, 0, 0], pitch), mul(view.q, about([0, 1, 0], yaw))));
}
const upsideDown = () => view.q[0] ** 2 + view.q[2] ** 2 > 0.5;
function turn(dx, dy, dt) {                           // dx, dy in "window heights"
  spinBy(dx * 4.0, dy * 4.0);
  const k = 0.35;
  view.vYaw += (dx * 4.0 / Math.max(dt, 0.008) - view.vYaw) * k;
  view.vPitch += (dy * 4.0 / Math.max(dt, 0.008) - view.vPitch) * k;
  goal = null;
}
function zoom(factor) {
  if (model) view.dist = Math.max(view.size * 0.6, Math.min(view.size * 14, view.dist * factor));
}

let drag = null;
canvas.addEventListener("pointerdown", (e) => {
  canvas.setPointerCapture(e.pointerId);
  drag = { x: e.clientX, y: e.clientY, t: e.timeStamp, pan: e.button === 2 || e.shiftKey, way: upsideDown() ? -1 : 1, from: [e.clientX, e.clientY], at: e.timeStamp, button: e.button };
  view.vYaw = view.vPitch = 0;
});
canvas.addEventListener("pointermove", (e) => {
  if (!drag || !model) return;
  const h = canvas.clientHeight, dx = (e.clientX - drag.x) / h, dy = (e.clientY - drag.y) / h;
  if (!drag.moved && Math.hypot(e.clientX - drag.from[0], e.clientY - drag.from[1]) < 4) return;       // still a click
  drag.moved = true;
  if (drag.pan) { view.panX += dx * view.dist * 0.62; view.panY -= dy * view.dist * 0.62; }
  else turn(dx * drag.way, dy, (e.timeStamp - drag.t) / 1000);
  drag.x = e.clientX; drag.y = e.clientY; drag.t = e.timeStamp;
});
canvas.addEventListener("pointerup", (e) => {
  if (drag && e.timeStamp - drag.t > 80) view.vYaw = view.vPitch = 0;      // held still before letting go
  if (drag && model && !drag.button && !drag.moved && e.timeStamp - drag.at < 500) {      // a click: for the stress test, or pick that part, or none
    if (!(window.tools && tools.click(e.clientX, e.clientY)) && !(window.motion && motion.click(e.clientX, e.clientY)) && !(window.stress && stress.click(e.clientX, e.clientY)) && model.all.length > 1) {
      const i = partAt(e.clientX, e.clientY);
      pick(i < 0 || parts.picked.has(i) ? [] : [i]);
    }
  }
  drag = null;
});
canvas.addEventListener("pointercancel", () => { drag = null; });
canvas.addEventListener("wheel", (e) => { e.preventDefault(); zoom(Math.exp(e.deltaY * 0.0012)); }, { passive: false });
canvas.addEventListener("dblclick", () => model && home());
canvas.addEventListener("contextmenu", (e) => e.preventDefault());
for (const b of document.querySelectorAll("[data-view]")) b.onclick = () => {
  goal = facing(...VIEWS[b.dataset.view]);
  view.vYaw = view.vPitch = 0;
};
$("edges").onclick = () => { view.edges = !view.edges; $("edges").classList.toggle("on", view.edges); };
$("tip").onclick = () => { view.tip = !view.tip; $("tip").classList.toggle("on", view.tip); };
$("spin").onclick = () => { view.spin = !view.spin; $("spin").classList.toggle("on", view.spin); };

// ---------------------------------------------------------------- hand control
// Right hand open, as if holding a ball: the model turns with it. A fist lets go, so you can bring your hand back without the
// model following. A pinch stops the turning. Pinch with both hands and pull apart or bring together: zoom. See hands.js.
const hands = handControl();
const BONES = [[0, 1], [1, 2], [2, 3], [3, 4], [0, 5], [5, 6], [6, 7], [7, 8], [5, 9], [9, 10], [10, 11], [11, 12], [9, 13], [13, 14], [14, 15], [15, 16], [13, 17], [17, 18], [18, 19], [19, 20], [0, 17]];
function drawHands(list) {
  const c = $("dots").getContext("2d");
  c.clearRect(0, 0, 320, 320);
  for (const p of list) {
    const on = hands.picked.includes(p);
    c.strokeStyle = !on ? "rgba(255,255,255,.25)" : hands.mode === "zoom" || hands.mode === "pinch" ? "#7cb7ff" : hands.mode === "turn" ? "#6ee7a8" : "rgba(255,255,255,.8)";
    c.lineWidth = 3;
    c.beginPath();
    for (const [a, b] of BONES) { c.moveTo(p[a].x * 320, p[a].y * c.canvas.height); c.lineTo(p[b].x * 320, p[b].y * c.canvas.height); }
    c.stroke();
    c.fillStyle = c.strokeStyle;
    for (const i of [4, 8]) { c.beginPath(); c.arc(p[i].x * 320, p[i].y * c.canvas.height, 6, 0, 7); c.fill(); }
  }
}

let tracker = null, stream = null, onHands = null;
function makeTracker() {                                      // looking for hands runs beside this page: see hands-worker.js
  return new Promise((good, bad) => {
    const w = new Worker("hands-worker.js");
    w.onerror = () => bad(new Error("the hand tracker didn't load"));
    w.onmessage = ({ data }) => {
      if (data.ready) good(w);
      else if (data.error) bad(new Error(data.error));
      else if (onHands) onHands(data);
    };
  });
}

// Phone-as-webcam and virtual cameras often come first in the list but only show a placeholder, so a real camera is preferred.
const NOT_REAL = /droidcam|iriun|epoccam|ivcam|camo\b|virtual|obs|manycam|snap camera|xsplit|ndi|splitcam|infrared|\bir\b/i;
let choice = localStorage.getItem("camera") || "";           // the name you picked in the menu, if you did

function bestCamera(cams) {
  return cams.find((c) => c.label === choice) || cams.find((c) => c.label && !NOT_REAL.test(c.label)) || cams[0];
}

const cameras = async () => (await navigator.mediaDevices.enumerateDevices()).filter((d) => d.kind === "videoinput");
const openCamera = (cam) => navigator.mediaDevices.getUserMedia({ audio: false,
  video: Object.assign({ width: { ideal: 1280 }, height: { ideal: 720 }, frameRate: { ideal: 60 } }, cam && cam.deviceId ? { deviceId: { exact: cam.deviceId } } : {}) });

async function rightCamera() {
  let cams = await cameras();
  let got = await openCamera(cams.some((c) => c.label) ? bestCamera(cams) : null);
  cams = await cameras();                                     // names are only given once the camera is allowed
  const best = bestCamera(cams);
  if (best && got.getVideoTracks()[0].label !== best.label) {
    got.getTracks().forEach((t) => t.stop());
    got = await openCamera(best);
  }
  const menu = $("which");
  menu.replaceChildren(...cams.map((c) => new Option(c.label.replace(/\s*\([0-9a-f]{4}:[0-9a-f]{4}\)$/i, ""), c.label, false, c.label === best.label)));
  menu.hidden = cams.length < 2;
  return got;
}
$("which").onchange = () => {
  choice = $("which").value;
  localStorage.setItem("camera", choice);
  stopStream();
  startHands();
};

function tooDark(video) {                                     // a closed camera cover gives a black picture
  const c = document.createElement("canvas");
  c.width = 32; c.height = 24;
  const x = c.getContext("2d");
  x.drawImage(video, 0, 0, 32, 24);
  return x.getImageData(0, 0, 32, 24).data.every((n, i) => i % 4 === 3 || n < 24);
}

async function startHands() {
  const video = $("video");
  $("cam").hidden = false;
  $("hand").textContent = "Stop the camera";
  $("camtext").textContent = "Starting the camera. Click Allow if Edge asks.";
  try {
    const got = await rightCamera();
    if ($("cam").hidden) { got.getTracks().forEach((t) => t.stop()); return; }
    stream = got;
    video.srcObject = stream;
    await video.play();
    $("camtext").textContent = "Loading hand tracking";
    tracker = tracker || (await makeTracker());
    const aspect = hands.aspect = video.videoHeight / video.videoWidth || 0.75;
    $("dots").height = Math.round(320 * aspect);
    let lastHand = performance.now(), hint = "Show me your right hand", busy = 0, latest = 0;
    const mine = stream;
    onHands = ({ found, t }) => {
      busy = 0;
      if (stream !== mine || t < latest) return;
      latest = t;
      const now = performance.now(), any = found && found.landmarks.length;
      $("camtext").textContent = hands.see(any ? found : null, t) || hint;
      if (any) lastHand = now;
      else if (now - lastHand > 2500) {
        lastHand = now;
        hint = tooDark(video) ? "The picture is black. Open the camera cover, or pick another camera." : "Show me your right hand";
      }
      drawHands(any ? found.landmarks : []);
    };
    const step = async () => {                                // each new camera picture, unless the last one is still being looked at
      if (stream !== mine) return;
      video.requestVideoFrameCallback(step);
      const t = performance.now();
      if (busy && t - busy < 1000) return;
      busy = t;
      try {
        const picture = await createImageBitmap(video);
        tracker.postMessage({ picture, t }, [picture]);
      } catch (err) { busy = 0; }
    };
    video.requestVideoFrameCallback(step);
  } catch (err) {
    stopStream();
    $("camtext").textContent = err.name === "NotAllowedError" ? "The camera was blocked. Allow it from the icon in the title bar, then try again."
      : err.name === "NotFoundError" ? "I can't find a camera." : err.name === "NotReadableError" ? "Another app is using the camera. Close it, or pick another camera." : "Hand tracking didn't start: " + err.message;
    $("hand").textContent = "Turn with my hand";
  }
}
function stopStream() {
  if (stream) stream.getTracks().forEach((t) => t.stop());
  stream = null;
  onHands = null;
  hands.stop();
}
$("hand").onclick = () => {
  if (stream || !$("cam").hidden) {                    // the camera light goes off
    stopStream();
    $("cam").hidden = true;
    $("hand").textContent = "Turn with my hand";
  } else startHands();
};

watch();
requestAnimationFrame(frame);
