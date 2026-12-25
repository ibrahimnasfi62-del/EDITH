"use strict";
/* What the printer will lay down, line by line, drawn as little bars on the plate. Drag to turn it, scroll to come closer, and slide through the layers. */
const printView = (() => {
  const make = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text) e.textContent = text; return e; };
  const el = make("div", "view"), canvas = make("canvas"), row = make("div", "slide"), play = make("button", "", "Watch it print"), slider = make("input"), count = make("span"), legend = make("p", "legend");
  slider.type = "range"; slider.min = 1; slider.setAttribute("aria-label", "Layer");
  legend.append(make("i"), "Support, to break off"); row.append(play, slider, count); el.append(canvas, legend, row); row.hidden = legend.hidden = true;
  const gl = canvas.getContext("webgl2", { antialias: true, alpha: true });
  const BYTES = 32, SHELL = new Set([0, 2, 3, 6, 7]);              // what can be seen from outside; the rest is only drawn in the newest layers
  let seenBoard = 0, shown = 0, drawn = 0, peeked = 0, inside = false, job = null, layer = 0, plate = [256, 256, 256], view = { yaw: -0.6, pitch: 0.5, dist: 3 }, dirty = true, playing = 0;

  function program(vs, fs) {
    const p = gl.createProgram();
    for (const [type, src] of [[gl.VERTEX_SHADER, vs], [gl.FRAGMENT_SHADER, fs]]) { const s = gl.createShader(type); gl.shaderSource(s, "#version 300 es\nprecision highp float;\n" + src); gl.compileShader(s); gl.attachShader(p, s); }
    gl.linkProgram(p);
    if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(p));
    return p;
  }
  let bars, floor, cube, grid, gridN;
  function setup() {
    bars = program(`layout(location=0) in vec3 c; layout(location=1) in vec3 n; layout(location=2) in vec4 line; layout(location=3) in vec4 more; uniform mat4 mvp; out vec3 col; out vec3 nrm; flat out float top; uniform float now;
      void main(){ vec2 a = line.xy, b = line.zw, d = b - a; float l = max(length(d), 1e-5); d /= l; vec2 s = vec2(-d.y, d.x); float w = more.y;
        vec2 at = mix(a - d * w * .35, b + d * w * .35, c.x) + s * (c.y - .5) * w; gl_Position = mvp * vec4(at, more.x - more.z * (1. - c.z), 1.);
        nrm = vec3(d * n.x + s * n.y, n.z); int k = int(more.w + .5);
        col = k == 6 ? vec3(1., .70, .25) : k == 7 ? vec3(.45, .49, .56) : k == 4 ? vec3(.42, .50, .64) : k == 5 || k == 1 ? vec3(.66, .71, .80) : vec3(.84, .87, .92); top = more.x > now - .001 ? 1. : 0.; }`,
      `in vec3 col; in vec3 nrm; flat in float top; out vec4 o; void main(){ vec3 n = normalize(nrm); float l = .42 + .40 * max(0., dot(n, normalize(vec3(-.45, -.6, .75)))) + .22 * max(0., dot(n, normalize(vec3(.8, .25, .45)))); o = vec4(col * l * (1. + .12 * top), 1.); }`);
    floor = program(`layout(location=0) in vec3 p; uniform mat4 mvp; void main(){ gl_Position = mvp * vec4(p, 1.); }`, `uniform vec4 c; out vec4 o; void main(){ o = vec4(c.rgb * c.a, c.a); }`);
    const c = [];
    for (const [ax, dir] of [[0, 0], [0, 1], [1, 0], [1, 1], [2, 0], [2, 1]]) for (const [u, v] of [[0, 0], [1, 0], [1, 1], [0, 0], [1, 1], [0, 1]]) {
      const p = [0, 0, 0], n = [0, 0, 0]; p[ax] = dir; p[(ax + 1) % 3] = u; p[(ax + 2) % 3] = v; n[ax] = dir * 2 - 1; c.push(...p, ...n);
    }
    cube = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, cube); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(c), gl.STATIC_DRAW);
    grid = gl.createBuffer();
  }
  function lay() {
    const [w, d] = plate, g = [];
    for (const [x, y] of [[0, 0], [w, 0], [w, d], [0, 0], [w, d], [0, d]]) g.push(x, y, -0.15);
    for (let i = 0; i <= w; i += 32) g.push(i, 0, 0, i, d, 0);
    for (let i = 0; i <= d; i += 32) g.push(0, i, 0, w, i, 0);
    gridN = g.length / 3 - 6; gl.bindBuffer(gl.ARRAY_BUFFER, grid); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(g), gl.STATIC_DRAW);
  }
  const mul = (a, b) => { const o = new Float32Array(16); for (let i = 0; i < 4; i++) for (let j = 0; j < 4; j++) for (let k = 0; k < 4; k++) o[i * 4 + j] += b[i * 4 + k] * a[k * 4 + j]; return o; };

  function draw() {
    const r = Math.min(2, devicePixelRatio || 1), w = Math.round(canvas.clientWidth * r), h = Math.round(canvas.clientHeight * r);
    if (!w || !h) return;
    if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; }
    gl.viewport(0, 0, w, h); gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT); gl.enable(gl.DEPTH_TEST); gl.enable(gl.BLEND); gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
    const mid = job ? job.mid : [plate[0] / 2, plate[1] / 2, 0], size = job ? job.size : plate[0] / 2, far = view.dist * size, f = 1 / Math.tan(0.3), near = Math.max(.5, far - size * 3 - 400), end = far + 900;
    const cy = Math.cos(view.yaw), sy = Math.sin(view.yaw), cp = Math.cos(view.pitch), sp = Math.sin(view.pitch);
    const cam = mul([1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, size * .06, -far, 1], mul([cy, sy * sp, -sy * cp, 0, -sy, cy * sp, -cy * cp, 0, 0, cp, sp, 0, 0, 0, 0, 1], [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, -mid[0], -mid[1], -mid[2], 1]));
    const mvp = mul([f * h / w, 0, 0, 0, 0, f, 0, 0, 0, 0, -(end + near) / (end - near), -1, 0, 0, -2 * end * near / (end - near), 0], cam);
    for (let i = 0; i < 4; i++) gl.disableVertexAttribArray(i);
    gl.useProgram(floor); gl.uniformMatrix4fv(gl.getUniformLocation(floor, "mvp"), false, mvp); gl.bindBuffer(gl.ARRAY_BUFFER, grid); gl.enableVertexAttribArray(0); gl.vertexAttribDivisor(0, 0); gl.vertexAttribPointer(0, 3, gl.FLOAT, false, 0, 0);
    const tint = gl.getUniformLocation(floor, "c");
    gl.uniform4f(tint, .20, .22, .27, sp > 0 ? 1 : .35); gl.drawArrays(gl.TRIANGLES, 0, 6); gl.uniform4f(tint, 1, 1, 1, .10); gl.drawArrays(gl.LINES, 6, gridN);
    if (mode === "hold") for (let c = 0; c < 16; c += 4) mvp[c] += mvp[c + 3] * Math.min(.45, 252 / Math.max(1, canvas.clientWidth));      // out from under the box
    mvpNow = mvp;
    eye = [mid[0] - far * cp * sy, mid[1] - far * cp * cy, mid[2] + far * sp];
    if (mode !== "layers" && mesh) return drawPart(mvp);
    if (!job) return;
    gl.useProgram(bars); gl.uniformMatrix4fv(gl.getUniformLocation(bars, "mvp"), false, mvp); gl.uniform1f(gl.getUniformLocation(bars, "now"), layer < job.layers ? job.heights[layer - 1] : 1e9);
    gl.bindBuffer(gl.ARRAY_BUFFER, cube);
    for (const i of [0, 1]) { gl.enableVertexAttribArray(i); gl.vertexAttribDivisor(i, 0); gl.vertexAttribPointer(i, 3, gl.FLOAT, false, 24, i * 12); }
    const part = (set, from, to) => {
      const a = set.starts[from], n = set.starts[to] - a;
      if (n <= 0) return;
      gl.bindBuffer(gl.ARRAY_BUFFER, set.buffer);
      for (const i of [2, 3]) { gl.enableVertexAttribArray(i); gl.vertexAttribDivisor(i, 1); gl.vertexAttribPointer(i, 4, gl.FLOAT, false, BYTES, a * BYTES + (i - 2) * 16); }
      gl.drawArraysInstanced(gl.TRIANGLES, 0, 36, n);
    };
    const cut = Math.max(0, layer - 8);
    part(job.shell, 0, cut); part(job.all, cut, layer);
  }

  function load(buf) {
    const [n, layers] = new Uint32Array(buf, 0, 2), starts = [...new Uint32Array(buf, 8, layers), n], heights = new Float32Array(buf, 8 + layers * 4, layers), rows = new Float32Array(buf, 8 + layers * 8, n * 8);
    const upload = (data) => { const b = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, b); gl.bufferData(gl.ARRAY_BUFFER, data, gl.STATIC_DRAW); return b; };
    const shell = new Float32Array(rows.length), from = [0], lo = [1e9, 1e9, 0], hi = [-1e9, -1e9, 0];
    const filled = new Float32Array(layers);                       // how much infill each layer has
    let put = 0, support = false;
    for (let l = 0; l < layers; l++) {
      for (let i = starts[l]; i < starts[l + 1]; i++) {
        const o = i * 8, kind = rows[o + 7];
        if (kind === 6) support = true;
        if (kind === 4) filled[l] += Math.hypot(rows[o + 2] - rows[o], rows[o + 3] - rows[o + 1]);
        if (kind !== 7) for (const k of [0, 1]) { lo[k] = Math.min(lo[k], rows[o + k]); hi[k] = Math.max(hi[k], rows[o + k]); }
        if (SHELL.has(kind)) { shell.set(rows.subarray(o, o + 8), put); put += 8; }
      }
      from.push(put / 8);
    }
    hi[2] = heights[layers - 1] || 1;
    if (job) { gl.deleteBuffer(job.all.buffer); gl.deleteBuffer(job.shell.buffer); }
    job = { layers, heights, all: { buffer: upload(rows), starts }, shell: { buffer: upload(shell.subarray(0, put)), starts: from }, support,
            mid: lo.map((v, k) => (v + hi[k]) / 2), size: Math.max(12, Math.hypot(hi[0] - lo[0], hi[1] - lo[1], hi[2]) / 2) };
    const same = drawn === +shown.split("/")[0], part = same && layer ? layer / +slider.max : 1;      // the same model again: keep looking from the same side, at the same height
    slider.max = layers; if (!same) home();
    const most = Math.max(...filled); at(inside && most ? filled.findLastIndex((v) => v > most * .8) + 1 : part * layers); if (inside && most) view.pitch = Math.max(view.pitch, .85); inside = false; drawn = +shown.split("/")[0]; row.hidden = mode !== "layers"; legend.hidden = !support || mode !== "layers";
  }
  function at(n) { layer = Math.max(1, Math.min(job.layers, Math.round(n))); slider.value = layer; count.textContent = `Layer ${layer} of ${job.layers}`; dirty = true; }
  function home() { view = { yaw: -0.6, pitch: 0.5, dist: 4.1 }; dirty = true; }

  let last = 0;
  function frame(now) {
    requestAnimationFrame(frame);
    const dt = Math.min(.05, (now - last) / 1000); last = now;
    if (!canvas.isConnected) { playing = 0; return; }
    if (playing) { playing += dt * job.layers / Math.min(14, 4 + job.layers / 60); at(playing); if (playing >= job.layers) stop(); }
    if (canvas.clientWidth * Math.min(2, devicePixelRatio || 1) - canvas.width > 1 || canvas.width - canvas.clientWidth * Math.min(2, devicePixelRatio || 1) > 1) dirty = true;
    if (dirty) { dirty = false; draw(); }
  }
  function stop() { playing = 0; play.textContent = "Watch it print"; }
  play.onclick = () => { if (playing) return stop(); playing = layer < job.layers ? layer : 1; play.textContent = "Stop"; };
  slider.oninput = () => { stop(); at(+slider.value); };
  let held = null;
  canvas.onpointerdown = (e) => { canvas.setPointerCapture(e.pointerId); held = [e.clientX, e.clientY]; downAt = [e.clientX, e.clientY]; };
  let downAt = null;
  canvas.onpointermove = (e) => { if (!held) return hoverOver(e.clientX, e.clientY); view.yaw += (e.clientX - held[0]) * .008; view.pitch = Math.max(-1.2, Math.min(1.55, view.pitch + (e.clientY - held[1]) * .008)); held = [e.clientX, e.clientY]; dirty = true; };
  canvas.onpointerup = (e) => { held = null; if (downAt && Math.hypot(e.clientX - downAt[0], e.clientY - downAt[1]) < 6) clickAt(e.clientX, e.clientY); downAt = null; };
  canvas.onpointercancel = () => { held = downAt = null; };
  canvas.onwheel = (e) => { e.preventDefault(); view.dist = Math.max(1.2, Math.min(14, view.dist * Math.exp(e.deltaY * .001))); dirty = true; };
  canvas.ondblclick = home;

  // ---- the part itself: its thin walls, and clicking where it is held and pushed
  const modes = make("div", "modes"), box = make("div", "strength"), key = make("p", "thinkey");
  el.append(modes, box, key);
  let mode = "layers", data = {}, mesh = null, thinMesh = null, faces = null, showing = "", solid = null, mvpNow = null, eye = [0, 0, 1], hover = null, step = "held", how = "push", need = 20;
  const picked = { held: new Set(), pushed: new Set() };
  const tabs = [["layers", "Layers"], ["walls", "Thin walls"], ["hold", "Make it hold"]].map(([k, label]) => {
    const b = make("button", "", label);
    b.onclick = () => { mode = k; hover = null; look(); };
    modes.append(b);
    return [k, b];
  });
  box.innerHTML = `<div class="kg"><span>It needs to hold</span><label><input type="number" min="0.1" step="any" value="20" aria-label="Weight it needs to hold, in kilograms">kg</label></div>
    <div class="two"><button data-step="held"><i></i><span>Hold it</span><em></em></button><button data-step="pushed"><i></i><span>Push it</span><em></em></button></div>
    <small class="hint"></small>
    <div class="three"><button data-how="push">Push</button><button data-how="pull">Pull</button><button data-how="down">Down</button></div>
    <button class="main go">Find the settings</button>
    <p role="status"></p>`;
  const kg = box.querySelector("input"), go = box.querySelector(".go"), says = box.querySelector("p"), hint = box.querySelector(".hint");
  kg.oninput = () => { need = +kg.value; words(); };
  for (const b of box.querySelectorAll("[data-step]")) b.onclick = () => { step = b.dataset.step; words(); };
  for (const b of box.querySelectorAll("[data-how]")) b.onclick = () => { how = b.dataset.how; words(); };
  go.onclick = () => {
    fetch("screen/hold", { method: "POST", body: JSON.stringify({ held: triangles("held"), pushed: triangles("pushed"), how, need }) });
    data = { ...data, strength: { busy: true, need } };
    words();
  };
  const triangles = (which) => { const out = []; if (faces) faces.flat.forEach((f, t) => { if (picked[which].has(f)) out.push(t); }); return out; };
  function words() {
    const s = data.strength, busy = !!(s && s.busy);
    for (const b of box.querySelectorAll("[data-step]")) {
      const n = faces ? new Set([...picked[b.dataset.step]]).size : 0;
      b.classList.toggle("on", step === b.dataset.step);
      b.lastElementChild.textContent = n ? "\u2713" : "";
    }
    for (const b of box.querySelectorAll("[data-how]")) b.classList.toggle("on", how === b.dataset.how);
    hint.textContent = !faces ? "Getting the part\u2026" : step === "held" ? "Click a face that can't move." : "Click where the weight pushes.";
    go.disabled = busy || !picked.held.size || !picked.pushed.size || !(need > 0);
    go.textContent = busy ? "Working it out\u2026" : "Find the settings";
    says.textContent = busy ? "About half a minute." : s ? s.text || "" : "";
    says.className = s && !busy ? (s.ok ? "yes" : "no") : "";
  }
  const meshShader = () => program(`layout(location=0) in vec3 p; layout(location=1) in float k; uniform mat4 mvp; out vec3 at; out float kind;
      void main(){ at = p; kind = k; gl_Position = mvp * vec4(p, 1.); }`,
    `in vec3 at; in float kind; uniform vec3 eye; out vec4 o;
      void main(){ vec3 n = normalize(cross(dFdx(at), dFdy(at))); if (dot(n, eye - at) < 0.) n = -n;
        vec3 c = kind > 3.5 ? vec3(1., .25, .22) : kind > 2.5 ? vec3(.95, .97, 1.) : kind > 1.5 ? vec3(1., .55, .12) : kind > .5 ? vec3(.25, .58, 1.) : vec3(.66, .71, .80);
        o = vec4(c * (.42 + .40 * max(0., dot(n, normalize(vec3(-.45, -.6, .75)))) + .22 * max(0., dot(n, normalize(vec3(.8, .25, .45))))), 1.); }`);
  function upload(points, kinds) {
    const p = gl.createBuffer(), k = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, p); gl.bufferData(gl.ARRAY_BUFFER, points, gl.STATIC_DRAW);
    gl.bindBuffer(gl.ARRAY_BUFFER, k); gl.bufferData(gl.ARRAY_BUFFER, kinds, gl.DYNAMIC_DRAW);
    return { p, k, kinds, points, n: points.length / 3 };
  }
  const drop = (m) => { if (m) { gl.deleteBuffer(m.p); gl.deleteBuffer(m.k); } };
  function paintKinds() {                                        // which triangles are held, pushed or under the mouse
    if (!mesh || !faces) return;
    faces.flat.forEach((f, t) => mesh.kinds.fill(picked.held.has(f) ? 1 : picked.pushed.has(f) ? 2 : hover && hover.has(f) ? 3 : 0, t * 3, t * 3 + 3));
    gl.bindBuffer(gl.ARRAY_BUFFER, mesh.k); gl.bufferSubData(gl.ARRAY_BUFFER, 0, mesh.kinds);
    dirty = true;
  }
  async function fetchMesh(url) {
    const r = await fetch(url);
    if (!r.ok) throw new Error("no shape");
    const buf = await r.arrayBuffer(), n = new DataView(buf).getUint32(0, true);
    return new Float32Array(buf, 8, n * 9);
  }
  async function look() {                                        // show what the mode asks for, fetching it if need be
    for (const [k, b] of tabs) b.classList.toggle("on", k === mode);
    box.hidden = mode !== "hold";
    key.hidden = mode !== "walls";
    row.hidden = mode !== "layers" || !job;
    legend.hidden = mode !== "layers" || !job || !job.support;
    canvas.style.cursor = "";
    dirty = true;
    words();
    if (mode === "layers" || !showing) return;
    const asked = showing, m = mode;
    if (!mesh || mesh.key !== asked) {
      const points = await fetchMesh("pmesh/" + asked).catch(() => null);
      if (!points || asked !== showing) return;
      drop(mesh);
      mesh = upload(points, new Float32Array(points.length / 3));
      mesh.key = asked;
      if (!faces || faces.tri.length !== points.length) { faces = stress.findFaces(points); picked.held.clear(); picked.pushed.clear(); }
      else faces = { ...faces, tri: points };
      paintKinds();
      words();
    }
    if (m === "walls" && (!thinMesh || thinMesh.key !== asked)) {
      key.textContent = "Measuring the walls\u2026";
      const points = await fetchMesh("thin/" + asked).catch(() => null);
      if (!points || asked !== showing) return;
      drop(thinMesh);
      thinMesh = upload(points, new Float32Array(points.length / 3).fill(4));
      thinMesh.key = asked;
    }
    if (m === "walls") {
      let area = 0;
      const p = thinMesh.points;
      for (let t = 0; t < p.length; t += 9) {
        const u = [p[t + 3] - p[t], p[t + 4] - p[t + 1], p[t + 5] - p[t + 2]], v = [p[t + 6] - p[t], p[t + 7] - p[t + 1], p[t + 8] - p[t + 2]];
        area += Math.hypot(u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]) / 2;
      }
      key.textContent = area < 2 ? "All its walls are thick enough to print." : "The red places are thinner than 0.8 mm and may print badly.";
      key.className = "thinkey " + (area < 2 ? "yes" : "no");
    }
    dirty = true;
  }
  function drawPart(mvp) {
    if (!solid) solid = meshShader();
    gl.useProgram(solid);
    gl.uniformMatrix4fv(gl.getUniformLocation(solid, "mvp"), false, mvp);
    gl.uniform3fv(gl.getUniformLocation(solid, "eye"), eye);
    for (let i = 2; i < 4; i++) gl.disableVertexAttribArray(i);
    const paint = (m, lift) => {
      gl.bindBuffer(gl.ARRAY_BUFFER, m.p); gl.enableVertexAttribArray(0); gl.vertexAttribDivisor(0, 0); gl.vertexAttribPointer(0, 3, gl.FLOAT, false, 0, 0);
      gl.bindBuffer(gl.ARRAY_BUFFER, m.k); gl.enableVertexAttribArray(1); gl.vertexAttribDivisor(1, 0); gl.vertexAttribPointer(1, 1, gl.FLOAT, false, 0, 0);
      if (lift) { gl.enable(gl.POLYGON_OFFSET_FILL); gl.polygonOffset(-2, -4); }
      gl.drawArrays(gl.TRIANGLES, 0, m.n);
      gl.disable(gl.POLYGON_OFFSET_FILL);
    };
    paint(mesh, false);
    if (mode === "walls" && thinMesh && thinMesh.key === mesh.key && thinMesh.n) paint(thinMesh, true);
  }
  function triangleAt(x, y) {                                    // the triangle under the mouse, or -1
    const r = canvas.getBoundingClientRect(), px = ((x - r.left) / r.width) * 2 - 1, py = 1 - ((y - r.top) / r.height) * 2, m = mvpNow, p = mesh.points;
    const X = [0, 0, 0], Y = [0, 0, 0], Z = [0, 0, 0];
    let best = Infinity, hit = -1;
    for (let t = 0; t < p.length; t += 9) {
      for (let k = 0; k < 3; k++) {
        const a = p[t + k * 3], b = p[t + k * 3 + 1], c = p[t + k * 3 + 2], w = m[3] * a + m[7] * b + m[11] * c + m[15];
        X[k] = (m[0] * a + m[4] * b + m[8] * c + m[12]) / w; Y[k] = (m[1] * a + m[5] * b + m[9] * c + m[13]) / w; Z[k] = (m[2] * a + m[6] * b + m[10] * c + m[14]) / w;
      }
      const all = (X[1] - X[0]) * (Y[2] - Y[0]) - (Y[1] - Y[0]) * (X[2] - X[0]);
      if (!all) continue;
      const u = ((px - X[0]) * (Y[2] - Y[0]) - (py - Y[0]) * (X[2] - X[0])) / all, v = ((X[1] - X[0]) * (py - Y[0]) - (Y[1] - Y[0]) * (px - X[0])) / all;
      if (u < 0 || v < 0 || u + v > 1) continue;
      const z = Z[0] + u * (Z[1] - Z[0]) + v * (Z[2] - Z[0]);
      if (z < best) { best = z; hit = t / 9; }
    }
    return hit;
  }
  const picking = () => mode === "hold" && mesh && faces && mvpNow && mesh.key === showing && !(data.strength && data.strength.busy);
  function clickAt(x, y) {
    if (!picking()) return;
    const t = triangleAt(x, y);
    if (t < 0) return;
    const face = stress.faceOf(faces, t), mine = picked[step], other = picked[step === "held" ? "pushed" : "held"], had = mine.has(faces.flat[t]), first = !mine.size;
    for (const f of face) if (had) mine.delete(f); else { mine.add(f); other.delete(f); }
    if (step === "held" && first && !picked.pushed.size) step = "pushed";
    paintKinds();
    words();
  }
  let hoverAt = 0;
  function hoverOver(x, y) {
    if (!picking() || performance.now() - hoverAt < 60 || mesh.n > 600000) return;
    hoverAt = performance.now();
    const t = triangleAt(x, y);
    hover = t < 0 ? null : stress.faceOf(faces, t);
    canvas.style.cursor = t < 0 ? "" : "pointer";
    paintKinds();
  }

  /** The view, showing the layers with this number. 0: none yet. */
  function show(board, key, size, peek = 0, d = null) {
    if (!gl) return el;
    if (d) {
      data = d;
      const now = d.sel === null || d.sel === undefined || d.stage ? "" : board + "/" + (d.round * 10 + d.sel);
      if (seenBoard !== board) { seenBoard = board; mode = "layers"; faces = null; picked.held.clear(); picked.pushed.clear(); drop(mesh); drop(thinMesh); mesh = thinMesh = null; step = "held"; showing = ""; }
      modes.hidden = !d.material || !!d.failed;
      if (now) showing = now;
      setTimeout(look);
    }
    if (!bars) { setup(); requestAnimationFrame(frame); }
    if (size) plate = size;
    lay(); dirty = true;
    const want = key ? board + "/" + key : 0;
    if (drawn && drawn !== board) { job = null; drawn = peeked = 0; row.hidden = legend.hidden = true; }
    if (want && want !== shown) {
      if (peek > peeked) { inside = true; peeked = peek; }
      shown = want; stop();
      fetch("layers/" + want).then((r) => { if (!r.ok) throw new Error("no layers"); return r.arrayBuffer(); }).then((b) => { if (shown === want) load(b); }).catch(() => { if (shown === want) shown = 0; });
    }
    return el;
  }
  return { show, has: (board) => drawn === board };
})();
