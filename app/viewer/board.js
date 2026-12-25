"use strict";
/* The whiteboard. EDITH's drawing arrives as steps (vo_board.py); each one is drawn stroke by stroke while it is being said. */
const board = (() => {
  const $ = (id) => document.getElementById(id);
  const NS = "http://www.w3.org/2000/svg";
  const INK = { white: "#f4f5f7", blue: "#6db1ff", green: "#6fe3a1", yellow: "#ffd866", pink: "#ff8bb0", orange: "#ffab66", grey: "#9aa3b2" };
  const SOLID = {};                    // a part's tint, solid, so it hides what is behind it
  for (const c in INK) SOLID[c] = "#" + [1, 3, 5].map((i, n) => Math.round(parseInt(INK[c].slice(i, i + 2), 16) * .24 + [16, 18, 22][n] * .76).toString(16).padStart(2, "0")).join("");
  const calm = matchMedia("(prefers-reduced-motion: reduce)");
  let id = 0, steps = [], state = {}, on = false;
  let drawn = -1;                      // the last step put on the board
  let items = [];                      // everything on it: { el, id, strokes, text, from, till, done }
  let moves = [];                      // what turns, slides, flows or glows: { t, id, x, y, speed, dx, dy, secs, from }
  let lit = null;                      // the ids being talked about; null when all of it matters
  const view = { x: 0, y: 0, w: 1600, h: 800 }, aim = { ...view };                             // the part of the board in sight, and where that is going
  let waiting = 0;
  const line = spokenLine($("said"));

  const make = (tag, attrs, parent) => {
    const el = document.createElementNS(NS, tag);
    for (const k in attrs) el.setAttribute(k, attrs[k]);
    if (parent) parent.append(el);
    return el;
  };

  // ---- the shapes, as SVG paths
  const circle = (x, y, rx, ry = rx) => `M ${x} ${y - ry} A ${rx} ${ry} 0 1 1 ${x - 0.01} ${y - ry} Z`;
  function gear({ x, y, r, teeth }) {
    const depth = Math.min(r * 0.3, Math.PI * r / teeth * 0.85), root = r - depth, p = [];
    for (let i = 0; i < teeth; i++) for (const [k, rad] of [[-.32, root], [-.18, r], [.18, r], [.32, root]]) {
      const a = (i + k) / teeth * 2 * Math.PI;
      p.push(`${(x + rad * Math.sin(a)).toFixed(1)} ${(y - rad * Math.cos(a)).toFixed(1)}`);
    }
    return [`M ${p.join(" L ")} Z`, circle(x, y, Math.max(5, r * 0.16))];
  }
  function along({ p: [x1, y1, x2, y2], turns, w }, loops) {
    const len = Math.hypot(x2 - x1, y2 - y1), ux = (x2 - x1) / len, uy = (y2 - y1) / len, n = turns * 24, pts = [];
    const back = loops ? Math.min(w * 0.3, len / turns * 0.75) : 0;     // a coil leans back over itself, a wave doesn't
    for (let i = 0; i <= n; i++) {
      const a = i / 24 * 2 * Math.PI, side = Math.sin(a) * w / 2, on_ = len * i / n + back * (Math.cos(a) - 1) / 2 * (loops ? 1 : 0);
      pts.push(`${(x1 + ux * on_ - uy * side).toFixed(1)} ${(y1 + uy * on_ + ux * side).toFixed(1)}`);
    }
    return `M ${pts.join(" L ")}`;
  }
  const outline = (d) => ({
    line: () => ["M " + d.p.join(" ")],
    arrow: () => ["M " + d.p.join(" ")],
    rod: () => ["M " + d.p.join(" ")],
    rect: () => { const r = Math.min(10, d.w / 4, d.h / 4), { x, y, w, h } = d;
      return [`M ${x + r} ${y} H ${x + w - r} Q ${x + w} ${y} ${x + w} ${y + r} V ${y + h - r} Q ${x + w} ${y + h} ${x + w - r} ${y + h} H ${x + r} Q ${x} ${y + h} ${x} ${y + h - r} V ${y + r} Q ${x} ${y} ${x + r} ${y} Z`]; },
    circle: () => [circle(d.x, d.y, d.r)],
    oval: () => [circle(d.x, d.y, d.rx, d.ry)],
    curve: () => [d.d],
    gear: () => gear(d),
    coil: () => [along(d, true)],
    wave: () => [along(d, false)],
  }[d.t] || (() => []))();

  function put(d) {
    const el = make("g", {}, $("ink")), ink = INK[d.c] || INK.white;
    const item = { el, id: d.id, of: d.of, dim: 1, strokes: [], text: null, from: 0, till: 0, done: false };
    if (d.t === "text") {
      item.text = make("text", { x: d.x, y: d.y, fill: ink, "font-size": d.size, "text-anchor": "middle", "dominant-baseline": "central" }, el);
      item.text.textContent = d.s;
      if (d.lead) item.lead = { p: d.lead, line: make("path", { d: "M " + d.lead.join(" "), stroke: ink, class: "lead", fill: "none", opacity: 0 }, el) };
      item.length = 160 + d.s.length * 22;
    } else {
      for (const path of outline(d)) {
        const p = make("path", { d: path, stroke: ink, fill: d.fill && !item.strokes.length ? SOLID[d.c] || SOLID.white : "none", "fill-opacity": 0 }, el);
        if (d.thin) p.classList.add("thin");
        const len = p.getTotalLength();
        if (!len) { p.remove(); continue; }
        p.style.strokeDasharray = `${len} ${len + 10}`;
        item.strokes.push({ p, len });
      }
      item.length = item.strokes.reduce((n, s) => n + s.len, 0);
      const last = item.strokes[item.strokes.length - 1];
      if (last && (d.t === "arrow" || d.arrow)) {
        const end = last.p.getPointAtLength(last.len), was = last.p.getPointAtLength(Math.max(0, last.len - 14)), a = Math.atan2(end.y - was.y, end.x - was.x);
        const wing = (k) => `${(end.x - 22 * Math.cos(a + k)).toFixed(1)} ${(end.y - 22 * Math.sin(a + k)).toFixed(1)}`;
        item.head = make("path", { d: `M ${wing(.45)} L ${end.x} ${end.y} L ${wing(-.45)}`, stroke: ink, fill: "none", opacity: 0 }, el);
      }
      item.fill = d.fill;
      if (d.t === "circle") item.round = d;
      if (d.t === "rod") item.rod = d;
    }
    show(item, 0);
    items.push(item);
    return item;
  }

  /** How much of one thing has been drawn, 0 to 1. Returns where the pen is. */
  function show(item, k) {
    if (item.text) {
      item.text.style.clipPath = k >= 1 ? "" : `inset(-20% ${(100 - 100 * k).toFixed(1)}% -20% 0)`;
      item.text.style.opacity = k > 0 ? 1 : 0;
      if (item.lead) item.lead.line.setAttribute("opacity", Math.max(0, k * 2 - 1) * .65);
      if (k <= 0 || k >= 1) return null;
      const b = item.text.getBBox();
      return { x: b.x + b.width * k, y: b.y + b.height * .62 };
    }
    let left = item.length * k, pen = null;
    for (const s of item.strokes) {
      const now = Math.max(0, Math.min(s.len, left));
      s.p.style.strokeDashoffset = s.len - now;
      s.p.style.visibility = now > 0 ? "visible" : "hidden";
      if (now > 0 && now < s.len) pen = s.p.getPointAtLength(now);
      left -= s.len;
    }
    if (item.fill && item.strokes[0]) item.strokes[0].p.setAttribute("fill-opacity", Math.max(0, k * 2 - 1).toFixed(3));
    if (item.head) item.head.setAttribute("opacity", k >= 0.97 ? 1 : 0);
    if (k >= 1 && !item.done) for (const s of item.strokes) { s.p.style.strokeDasharray = ""; s.p.style.strokeDashoffset = ""; }
    return pen;
  }

  const ACTS = new Set(["spin", "orbit", "slide", "flow", "pulse", "stop", "remove"]);
  function act(d, now) {
    if (d.t === "stop" || d.t === "remove") moves = moves.filter((m) => m.id !== d.id || (d.t === "stop" && rest(m, now)));
    if (d.t === "remove") {
      for (const it of items.filter((i) => i.id === d.id)) { it.el.style.transition = "opacity .3s"; it.el.style.opacity = 0; setTimeout(() => it.el.remove(), 320); }
      items = items.filter((i) => i.id !== d.id);
    } else if (d.t !== "stop") {
      moves = moves.filter((m) => m.id !== d.id || m.t !== d.t);
      moves.push({ ...d, from: now });
      const same = items.filter((i) => i.id === d.id), rim = same[0] && same[0].round;
      if (d.t === "spin" && same.every((i) => i.round && Math.hypot(i.round.x - d.x, i.round.y - d.y) < 3) && rim) {      // a bare circle doesn't look like it turns: give it a spoke
        const spoke = put({ t: "line", id: d.id, c: rim.c, p: [d.x, d.y, d.x, d.y - rim.r] });
        show(spoke, 1);
        spoke.done = true;
      }
    }
  }
  function rest(m, now) { m.held ??= now; return m.t === "spin" || m.t === "orbit" || m.t === "slide"; }          // what stops stays where it got to

  /** Put a step on the board: finished at once, or drawn over the time it takes to say. */
  let queue = [], framed = false;
  function step(n, animate, now) {
    const s = steps[n];
    if (!s) return;
    settle(now);
    lit = s.focus && s.focus.length && s.focus.some((i) => items.some((it) => it.id === i) || s.draw.some((d) => d.id === i)) ? new Set(s.focus) : null;
    if (lit) for (const d of s.draw) if (d.id) lit.add(d.id);
    if (!animate || calm.matches) {
      for (const d of s.draw) ACTS.has(d.t) ? act(d, now) : (show(put(d), 1), items[items.length - 1].done = true);
      return;
    }
    const plan = s.draw.map((d) => ACTS.has(d.t) ? { d } : { d, item: put(d) });
    const time = (i) => i ? Math.min(1500, Math.max(260, 180 + i.length * 0.75)) : 0;
    const total = plan.reduce((t, x) => t + time(x.item), 0), room = Math.max(900, (state.secs || 6) * 1000 * 0.82);
    const pace = Math.min(1.5, room / (total || 1)), gap = Math.min(500, Math.max(0, room - total * pace) / plan.length);
    let at = now;
    for (const x of plan) {
      x.at = at;
      if (x.item) { x.item.from = at; x.item.till = at + time(x.item) * pace; at = x.item.till + gap; }
    }
    queue = plan;
  }
  /** Whatever is still being drawn is finished now. */
  function settle(now) {
    for (const x of queue) if (x.item) { if (!x.item.done) { show(x.item, 1); x.item.done = true; } } else act(x.d, now);
    queue = [];
  }
  function wipe(soft) {
    const old = $("ink");
    const fresh = make("g", { id: "ink" });
    old.after(fresh);
    old.removeAttribute("id");
    framed = false;
    if (soft) { old.style.transition = "opacity .35s"; old.style.opacity = 0; setTimeout(() => old.remove(), 360); } else old.remove();
    items = []; moves = []; queue = []; lit = null;
  }
  /** Move closer when only part of the board is used, so the drawing is always as big as it can be. */
  function look(n, at_once) {
    let x0 = 1e9, y0 = 1e9, x1 = -1e9, y1 = -1e9;
    for (const it of items) {
      const b = it.el.getBBox();
      if (!b.width && !b.height) continue;
      x0 = Math.min(x0, b.x); y0 = Math.min(y0, b.y); x1 = Math.max(x1, b.x + b.width); y1 = Math.max(y1, b.y + b.height);
    }
    for (const m of moves) if (m.t === "slide") { x0 = Math.min(x0, x0 + m.dx); x1 = Math.max(x1, x1 + m.dx); }
    if (x1 < x0) return;
    const pad = 45, w = Math.max(900, x1 - x0 + pad * 2), h = Math.max(520, y1 - y0 + pad * 2), cx = (x0 + x1) / 2, cy = (y0 + y1) / 2;
    const grow = n > 0 && !at_once;                                    // only ever backs off while explaining: zooming in and out would be tiring
    const now = { x: cx - w / 2, y: cy - h / 2, w, h };
    if (grow && aim.w) {
      const l = Math.min(now.x, aim.x), t = Math.min(now.y, aim.y);
      now.w = Math.max(now.x + now.w, aim.x + aim.w) - l; now.h = Math.max(now.y + now.h, aim.y + aim.h) - t; now.x = l; now.y = t;
    }
    Object.assign(aim, now);
    if (at_once || n === 0) Object.assign(view, aim);
  }

  /** What the board should look like now, from what is there already if possible. */
  function follow(now) {
    const want = Math.min(state.now, steps.length - 1);
    if (want === drawn) return;
    if (want === drawn + 1) step(want, true, now);
    else {
      wipe(false);
      for (let n = 0; n < want; n++) step(n, false, now);
      if (want >= 0) step(want, state.state === "playing", now);
    }
    look(want, want !== drawn + 1);
    drawn = want;
    caption(want, now);
    buttons();
  }
  function caption(n, now) {
    const s = steps[n];
    line.set(s ? s.say : "");
  }

  function buttons() {
    const list = $("steps");
    while (list.children.length > steps.length) list.lastChild.remove();
    while (list.children.length < steps.length) {
      const b = document.createElement("button"), n = list.children.length;
      b.setAttribute("aria-label", "Step " + (n + 1));
      b.onclick = () => tell("go/" + n);
      list.append(b);
    }
    [...list.children].forEach((b, n) => { b.className = n === state.now ? "on" : n < state.now ? "past" : ""; });
    $("play").textContent = { playing: "Pause", ended: "Play again" }[state.state] || "Continue";
    $("earlier").disabled = state.now <= 0;
    $("later").disabled = state.now >= steps.length - 1;
    $("tell").hidden = !steps.length;
  }
  const tell = (what) => fetch("board/" + what, { method: "POST" });
  $("play").onclick = () => tell(state.state === "playing" ? "pause" : "play");
  $("earlier").onclick = () => tell("go/" + Math.max(0, state.now - 1));
  $("later").onclick = () => tell("go/" + (state.now + 1));

  /** The finished drawing by itself, for the list of saved boards and for a picture. */
  function thumb(all) {
    const svg = make("svg", { xmlns: NS, viewBox: "0 0 1600 800" }), gone = new Set(all.flatMap((s) => s.draw).filter((d) => d.t === "remove").map((d) => d.id));
    let x0 = 1e9, y0 = 1e9, x1 = -1e9, y1 = -1e9;
    const reach = (...p) => { for (let i = 0; i + 1 < p.length; i += 2) { x0 = Math.min(x0, p[i]); x1 = Math.max(x1, p[i]); y0 = Math.min(y0, p[i + 1]); y1 = Math.max(y1, p[i + 1]); } };
    const pen = { "stroke-linecap": "round", "stroke-linejoin": "round" };
    for (const d of all.flatMap((s) => s.draw)) {
      if (ACTS.has(d.t) || gone.has(d.id)) continue;
      const ink = INK[d.c] || INK.white;
      if (d.t === "text") {
        if (d.lead) make("path", { d: "M " + d.lead.join(" "), stroke: ink, "stroke-width": 2.5, opacity: .65, fill: "none" }, svg);
        make("text", { x: d.x, y: d.y, fill: ink, "font-size": d.size, "font-weight": 600, "font-family": "Segoe UI, sans-serif", "text-anchor": "middle", "dominant-baseline": "central" }, svg).textContent = d.s;
        reach(d.x - d.s.length * d.size * .28, d.y - d.size / 2, d.x + d.s.length * d.size * .28, d.y + d.size / 2);
        continue;
      }
      outline(d).forEach((path, i) => {
        const p = make("path", { d: path, stroke: ink, "stroke-width": d.thin ? 2.5 : 5, fill: d.fill && !i ? SOLID[d.c] || SOLID.white : "none", ...pen }, svg), len = p.getTotalLength();
        for (let k = 0; k <= 12; k++) { const at = p.getPointAtLength(len * k / 12); reach(at.x, at.y); }
        if (d.t !== "arrow" && !d.arrow || !len) return;
        const end = p.getPointAtLength(len), was = p.getPointAtLength(Math.max(0, len - 14)), a = Math.atan2(end.y - was.y, end.x - was.x);
        const wing = (k) => `${end.x - 22 * Math.cos(a + k)} ${end.y - 22 * Math.sin(a + k)}`;
        make("path", { d: `M ${wing(.45)} L ${end.x} ${end.y} L ${wing(-.45)}`, stroke: ink, "stroke-width": 5, fill: "none", ...pen }, svg);
      });
    }
    if (x1 > x0) svg.setAttribute("viewBox", [x0 - 40, y0 - 40, x1 - x0 + 80, y1 - y0 + 80].map((v) => v.toFixed(0)).join(" "));
    return svg;
  }
  /** Save the drawing as a picture, with its title above it. */
  async function snap() {
    const svg = thumb(steps), [x, y, w, h] = svg.getAttribute("viewBox").split(" ").map(Number), top = 90, wide = Math.max(w, 1000), k = 2;
    svg.setAttribute("viewBox", `${x} ${y} ${w} ${h}`); svg.setAttribute("width", w * k); svg.setAttribute("height", h * k);
    const img = new Image();
    img.src = "data:image/svg+xml;charset=utf-8," + encodeURIComponent(new XMLSerializer().serializeToString(svg));
    await img.decode();
    const c = document.createElement("canvas"), g = c.getContext("2d");
    c.width = wide * k; c.height = (h + top) * k;
    g.fillStyle = "#101216"; g.fillRect(0, 0, c.width, c.height);
    g.fillStyle = "#fff"; g.font = `600 ${36 * k}px "Segoe UI", sans-serif`; g.fillText(state.title, 40 * k, 62 * k);
    g.drawImage(img, (wide - w) / 2 * k, top * k);
    const png = await new Promise((done) => c.toBlob(done, "image/png"));
    const ok = (await fetch("board/picture", { method: "POST", body: png })).ok;
    $("shot").textContent = ok ? "Saved in Pictures" : "Couldn't save";
    setTimeout(() => { $("shot").textContent = "Picture"; }, 2600);
  }
  let snaps = 0;
  $("shot").onclick = snap;
  $("save").onclick = () => tell("save");

  // ---- the news from EDITH
  async function news(b) {
    on = !!b;
    document.body.classList.toggle("board", on);
    if (!b) { state = {}; return; }
    if (b.id !== id) {
      id = b.id; steps = []; drawn = -1; state = b;
      wipe(document.body.classList.contains("open"));
      line.set(""); snaps = b.snap;
    }
    state = b;
    line.hear(b);
    $("tools").hidden = !b.count; $("save").disabled = b.saved; $("save").textContent = b.saved ? "Saved" : "Save";
    $("topic").textContent = b.title || "";
    $("thinking").hidden = b.count > 0 && b.now >= 0;
    $("wondering").hidden = !b.asking || b.now < 0;
    $("wonder").textContent = b.asking || "";
    $("said").hidden = !$("wondering").hidden;
    if (b.count > steps.length) {
      const mine = ++waiting, got = await (await fetch("board/" + b.id)).json();
      if (mine !== waiting || got.id !== id) return;
      steps = got.steps;
    }
    follow(performance.now());
    buttons();
    if (b.snap > snaps) { snaps = b.snap; snap(); }
  }

  // ---- every frame
  /** Where a point fixed to the thing called id has got to. */
  function carried(id, x, y, now, still) {                   // still: leave out turning on the spot
    let dx = 0, dy = 0;
    const about = (m, t) => { const a = m.speed * t * Math.PI / 180, u = x - m.x, v = y - m.y; x = m.x + u * Math.cos(a) - v * Math.sin(a); y = m.y + u * Math.sin(a) + v * Math.cos(a); };
    for (const kind of still ? ["orbit", "slide"] : ["spin", "orbit", "slide"]) for (const m of moves) if (m.id === id && m.t === kind) {
      const t = ((m.held ?? now) - m.from) / 1000, soft = t < 1 ? t * t / 2 : t - 0.5;
      if (kind === "slide") { const k = (1 - Math.cos(soft / m.secs * 2 * Math.PI)) / 2; dx += m.dx * k; dy += m.dy * k; } else about(m, soft);
    }
    return [x + dx, y + dy];
  }
  function place(item, now) {
    if (item.rod && item.done) {
      const seen = !lit || item.rod.ids.some((i) => lit.has(i)) || lit.has(item.id);
      item.dim += ((seen ? 1 : .5) - item.dim) * .09;
      item.el.style.opacity = item.dim.toFixed(3);
      const { p, ids } = item.rod;
      item.strokes[0].p.setAttribute("d", "M " + [...carried(ids[0], p[0], p[1], now), ...carried(ids[1], p[2], p[3], now)].map((v) => v.toFixed(1)).join(" "));
      return;
    }
    let turn = "", round = "", x = 0, y = 0, glow = 1;
    for (const m of moves) {
      if (m.id !== item.id) continue;
      const t = ((m.held ?? now) - m.from) / 1000, soft = t < 1 ? t * t / 2 : t - 0.5;      // starts gently
      if (m.t === "spin") turn = `rotate(${(m.speed * soft % 360).toFixed(2)} ${m.x} ${m.y})`;
      if (m.t === "orbit") round = `rotate(${(m.speed * soft % 360).toFixed(2)} ${m.x} ${m.y}) `;
      if (m.t === "slide") { const k = (1 - Math.cos(soft / m.secs * 2 * Math.PI)) / 2; x += m.dx * k; y += m.dy * k; }
      if (m.t === "pulse") glow = 0.7 + 0.3 * Math.cos(t * 3.4);
      if (m.t === "flow" && item.done) for (const s of item.strokes) { s.p.style.strokeDasharray = "16 13"; s.p.style.strokeDashoffset = -t * 62; }
    }
    item.el.setAttribute("transform", (x || y ? `translate(${x.toFixed(1)} ${y.toFixed(1)}) ` : "") + round + turn);
    const seen = !lit || lit.has(item.id) || lit.has(item.of) || !item.done || (item.rod && item.rod.ids.some((i) => lit.has(i)));
    item.dim += ((seen ? 1 : .5) - item.dim) * .09;
    item.el.style.opacity = (glow * item.dim).toFixed(3);
    if (item.lead && item.done) {                            // the line from a label follows its part when that travels
      const { p, line } = item.lead;
      if (moves.some((m) => m.id === item.of && m.t !== "spin")) line.setAttribute("d", `M ${p[0]} ${p[1]} L ` + carried(item.of, p[2], p[3], now, true).map((v) => v.toFixed(1)).join(" "));
    }
  }
  function frame(now) {
    requestAnimationFrame(frame);
    if (!on || !document.body.classList.contains("open")) return;
    let pen = null;
    while (queue.length && now >= queue[0].at) {
      const { d, item } = queue[0];
      if (!item) { act(d, now); queue.shift(); continue; }
      const k = Math.min(1, (now - item.from) / Math.max(1, item.till - item.from));
      pen = show(item, k < 1 ? (1 - Math.cos(k * Math.PI)) / 2 : 1);
      if (k < 1) break;
      item.done = true;
      queue.shift();
    }
    const tip = $("pen");
    tip.style.opacity = pen ? 1 : 0;
    if (pen) tip.setAttribute("transform", `translate(${pen.x} ${pen.y})`);
    for (const it of items) place(it, now);
    if (Math.abs(aim.w - view.w) + Math.abs(aim.x - view.x) + Math.abs(aim.y - view.y) + Math.abs(aim.h - view.h) > .4 || !framed) {
      const k = calm.matches ? 1 : .07;
      for (const i in view) view[i] += (aim[i] - view[i]) * k;
      $("paper").setAttribute("viewBox", [view.x, view.y, view.w, view.h].map((v) => v.toFixed(1)).join(" "));
      framed = true;
    }
    line.frame(now);
  }
  requestAnimationFrame(frame);
  return { news, thumb };
})();
