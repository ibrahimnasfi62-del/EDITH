"use strict";
// "Move": say which parts slide or turn, and watch them do it. What you set is kept for that file (vo_viewer.py).
// It starts with a guess from the part names, such as two fingers that open and a gear that turns them.
(() => {
const motion = { on: false, rev: 0, moves: [], sel: 0, playing: false, s: 0, t: 0, pinning: false, poses: new Map(), inside: true };
window.motion = motion;
const AXES = [[1, 0, 0], [0, 1, 0], [0, 0, 1]];
const mid = (i) => model.all[i].lo.map((v, k) => (v + model.all[i].hi[k]) / 2);
const size = (i) => model.all[i].lo.map((v, k) => model.all[i].hi[k] - v);
const bulk = (i) => size(i).reduce((a, v) => a * Math.max(v, 0.5), 1);
const sub = (a, b) => a.map((v, k) => v - b[k]), dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const crossed = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
const taken = () => new Set(motion.moves.flatMap((m) => m.parts));
const HARDWARE = /\b(AS|BS|DIN|ISO) ?\d|screw|\bnut\b|bolt|washer|socket|\bpin\b|\bM\d/i;
const ROUND = /gear|pinion|horn|sprocket/i;
const blank = () => ({ parts: [], kind: "slide", axis: 0, amount: 8, sign: 1, opposite: false, pin: null });

function followers(i, not) {                              // the screws and pins sitting in a part go where it goes
  const p = model.all[i];
  return model.all.map((q, j) => j).filter((j) => j !== i && !not.has(j) && bulk(j) < bulk(i) * 0.15 && (HARDWARE.test(model.all[j].name) || bulk(j) < bulk(i) * 0.01) && !ROUND.test(model.all[j].name)
    && mid(j).every((v, k) => v >= p.lo[k] - 0.5 && v <= p.hi[k] + 0.5));
}

// ---------------------------------------------------------------- where everything is
function pivot(m) {                                       // what it turns on: the pin you picked, or the middle of its biggest part
  return mid(m.pin != null ? m.pin : m.parts.reduce((a, b) => (bulk(b) > bulk(a) ? b : a)));
}
function pose() {
  motion.poses.clear();
  for (const m of motion.moves) {
    if (!m.parts.length) continue;
    const axis = AXES[m.axis], at = m.kind === "turn" ? pivot(m) : null;
    const lo = Math.min(...m.parts.map((i) => model.all[i].lo[m.axis])), hi = Math.max(...m.parts.map((i) => model.all[i].hi[m.axis]));
    for (const i of m.parts) {
      const side = m.opposite && mid(i)[m.axis] < (lo + hi) / 2 ? -1 : 1, far = m.amount * m.sign * side * motion.s;
      if (m.kind === "slide") motion.poses.set(i, [0, 0, 0, 1, ...axis.map((v) => v * far), 0]);
      else {
        const half = (far * Math.PI) / 360, q = [...axis.map((v) => v * Math.sin(half)), Math.cos(half)];
        const c = crossed(q, at).map((v, k) => v + q[3] * at[k]), turned = crossed(q, c).map((v, k) => at[k] + 2 * v);      // the pivot, turned
        motion.poses.set(i, [...q, ...sub(at, turned), 0]);
      }
    }
  }
  motion.rev++;
}
const still = [0, 0, 0, 1, 0, 0, 0, 0];
motion.write = (data, i) => data.set(motion.poses.get(i) || still, i * 8);

motion.through = () => motion.on && motion.inside && motion.moves.some((m) => m.parts.length);
motion.ghost = (i) => motion.through() && !motion.moves.some((m) => m.parts.includes(i));

function tint() {                                         // while you set it up, the chosen move's parts are blue
  if (!motion.on || !model) return;
  const m = motion.moves[motion.sel];
  parts.picked = new Set(!motion.playing && (motion.s === 0 || motion.editing) && m ? m.parts : []);
  parts.rev++;
}
motion.step = (dt) => {
  if (!motion.on || !motion.playing || !model) return;
  motion.t += dt;
  motion.s = (1 - Math.cos((motion.t * Math.PI) / 1.6)) / 2;
  $("scrub").value = motion.s;
  pose();
};
function play(yes) {
  motion.editing = false;
  motion.playing = yes && motion.moves.some((m) => m.parts.length);
  if (motion.playing) motion.t = (Math.acos(1 - 2 * motion.s) / Math.PI) * 1.6;       // from where it is
  $("playmove").textContent = motion.playing ? "Pause" : "Play";
  tint();
}
function scrub(s) {
  motion.editing = false;
  motion.s = s;
  $("scrub").value = s;
  pose();
  tint();
}

// ---------------------------------------------------------------- a first guess
async function teeth(finger, gear, axis, way) {           // which way the gear turns: from where the finger's teeth meet it
  try {
    const [piece, , from, corners] = model.all[finger].at;
    const buf = await (await fetch(`mesh/${shown}/${piece}`)).arrayBuffer();
    const p = new Float32Array(buf, 4 + new DataView(buf).getUint32(0, true) + from * 12, corners * 3);
    const at = mid(gear), a = AXES[axis], R = Math.max(...size(gear)) / 2, thick = size(gear)[axis] / 2 + 0.5, sum = [0, 0, 0];
    for (let c = 0; c < p.length; c += 3) {
      const v = [p[c] - at[0], p[c + 1] - at[1], p[c + 2] - at[2]], along = dot(v, a), r = v.map((x, k) => x - a[k] * along);
      if (Math.abs(along) < thick && Math.hypot(...r) < R * 1.3) for (let k = 0; k < 3; k++) sum[k] += r[k];
    }
    const r = sum.map((v, k) => v - way[k] * dot(sum, way));
    return Math.sign(dot(way, crossed(a, r))) || 1;
  } catch (err) { return 1; }
}
async function guess() {
  const named = (re) => model.all.map((p, i) => i).filter((i) => re.test(title(model.all[i], i))), moves = [];
  const jaws = named(/finger|jaw|claw|pincer/i);
  const round = named(ROUND).filter((i) => !jaws.includes(i)), turning = new Set(round);      // the gear gets its screws first
  if (round.length) {
    const gear = round.reduce((a, b) => (bulk(b) > bulk(a) ? b : a));
    for (const f of followers(gear, turning)) turning.add(f);
  }
  let travel = 0, first = null;
  if (jaws.length === 2) {
    const apart = sub(mid(jaws[1]), mid(jaws[0])).map(Math.abs), axis = apart.indexOf(Math.max(...apart));
    travel = Math.round(size(jaws[0])[axis] * 0.2) || 1;
    const all = new Set(jaws);
    for (const j of jaws) for (const f of followers(j, new Set([...all, ...turning]))) all.add(f);
    moves.push({ ...blank(), parts: [...all], axis, amount: travel, opposite: true });
    first = { i: jaws[0], way: AXES[axis].map((v) => v * (mid(jaws[0])[axis] < mid(jaws[1])[axis] ? -1 : 1)) };
  }
  if (round.length) {
    const gear = round.reduce((a, b) => (bulk(b) > bulk(a) ? b : a)), thin = size(gear), axis = thin.indexOf(Math.min(...thin));
    const R = Math.max(...thin) / 2, at = mid(gear);
    const all = [...turning].filter((i) => { const d = sub(mid(i), at); d[axis] = 0; return Math.hypot(...d) < R / 2; });      // only what shares its centre line
    const amount = travel ? Math.round((travel / (R * 0.9)) * (180 / Math.PI)) : 45;
    moves.push({ ...blank(), parts: all, kind: "turn", axis, amount, pin: gear, sign: first ? await teeth(first.i, gear, axis, first.way) : 1 });
  }
  return moves;
}

// ---------------------------------------------------------------- keeping it
let keeping = 0;
function keep() {
  clearTimeout(keeping);
  const id = shown, moves = motion.moves.filter((m) => m.parts.length).map((m) => ({ ...m, names: m.parts.map((i) => model.all[i].name) }));
  keeping = setTimeout(() => fetch("motion/" + id, { method: "POST", body: JSON.stringify(moves) }).catch(() => {}), 400);
}
async function kept() {
  try {
    const saved = await (await fetch("motion/" + shown)).json();
    return saved.filter((m) => m.parts.every((i, n) => model.all[i] && model.all[i].name === m.names[n])).map(({ names, ...m }) => m);
  } catch (err) { return []; }
}

// ---------------------------------------------------------------- the panel
function words(m) {
  if (!m.parts.length) return "No parts yet";
  const main = m.parts.filter((i) => !HARDWARE.test(model.all[i].name)).sort((x, y) => bulk(y) - bulk(x)), rest = m.parts.length - main.length;
  const names = [...new Set(main.map((i) => title(model.all[i], i).replace(/\s*v\d+$/i, "")))];
  const first = !names.length ? "" : names.length === 2 && names.join("").length < 26 ? names.join(" + ") : names[0] + (names.length > 1 ? ` + ${main.length - 1} more` : main.length > 1 ? ` \u00d7${main.length}` : "");
  return first + (rest ? `${first ? " + " : ""}${rest} screw${rest > 1 ? "s" : ""}` : "");
}
const most = (m) => (m.kind === "turn" ? 180 : Math.max(5, Math.round(model.size[m.axis] * 0.5)));
function panel() {
  $("moves").replaceChildren(...motion.moves.map((m, n) => {
    const row = document.createElement("div"), b = document.createElement("button"), x = document.createElement("button");
    row.className = "move" + (n === motion.sel ? " on" : "");
    b.innerHTML = "<strong></strong><small></small>";
    b.firstChild.textContent = words(m);
    b.lastChild.textContent = m.kind === "turn" ? `Turns ${m.amount}°` : `Slides ${m.amount} mm` + (m.opposite ? " each way" : "");
    b.onclick = () => { motion.sel = n; motion.pinning = false; play(false); scrub(0); panel(); };
    x.textContent = "\u00d7";
    x.className = "x";
    x.setAttribute("aria-label", "Remove this move");
    x.onclick = () => { motion.moves.splice(n, 1); if (!motion.moves.length) motion.moves.push(blank()); motion.sel = 0; edited(); };
    row.append(b, x);
    return row;
  }));
  const m = motion.moves[motion.sel], turn = m.kind === "turn";
  for (const b of document.querySelectorAll("[data-kind]")) b.classList.toggle("on", b.dataset.kind === m.kind);
  const names = view.tip ? ["Left / right", "Front / back", "Up / down"] : ["Left / right", "Up / down", "Front / back"];
  document.querySelectorAll("[data-axis]").forEach((b, k) => { b.textContent = names[k]; b.classList.toggle("on", k === m.axis); });
  $("axisword").textContent = turn ? "Turns round the line going" : "Slides";
  $("far").max = most(m);
  $("far").value = m.amount;
  $("far").style.setProperty("--at", (100 * m.amount) / most(m) + "%");
  $("farn").textContent = m.amount + (turn ? "°" : " mm");
  $("opposite").classList.toggle("on", m.opposite);
  $("pin").hidden = !turn;
  $("pin").classList.toggle("on", motion.pinning);
  $("movehint").textContent = motion.pinning ? "Click the pin, screw or shaft it turns on."
    : m.parts.length ? "Click a part to add it or take it out." : "Click the parts that move this way.";
  $("inside").classList.toggle("on", motion.inside);
  $("playmove").disabled = $("scrub").disabled = !motion.moves.some((x) => x.parts.length);
}
function edited() {                                       // something about a move changed
  panel();
  pose();
  tint();
  keep();
}

motion.click = (x, y) => {                                // true: the click was for moving
  if (!motion.on) return false;
  const i = partAt(x, y), m = motion.moves[motion.sel];
  if (i < 0 || !m) return true;
  play(false);
  motion.editing = true;                                    // stay where it is, and show what the move holds
  if (motion.pinning) { m.pin = i; motion.pinning = false; }
  else if (m.parts.includes(i)) { m.parts = m.parts.filter((j) => j !== i); if (m.pin === i) m.pin = null; }
  else {
    for (const other of motion.moves) other.parts = other.parts.filter((j) => j !== i);
    m.parts.push(i, ...followers(i, taken()));
  }
  edited();
  return true;
};

motion.leave = () => {
  if (!motion.on) return;
  motion.on = motion.playing = motion.pinning = false;
  motion.s = 0;
  motion.moves = [];
  motion.poses.clear();
  motion.rev++;
  document.body.classList.remove("moving");
  $("movebtn").classList.remove("on");
  if (model) { parts.picked.clear(); changed(); }
};
motion.start = async () => {
  if (motion.on) return motion.leave();
  if (whole()) return;
  if (window.stress) stress.leave();
  if (window.tools) tools.leave();
  if (parts.alone) rejoin();
  showAll();
  pull(0);
  if (view.spin) $("spin").onclick();
  Object.assign(motion, { on: true, sel: 0, s: 0, moves: [blank()], playing: false, pinning: false, inside: true });
  document.body.classList.add("moving");
  $("movebtn").classList.add("on");
  $("parts").hidden = true;
  $("partsbtn").classList.remove("on");
  $("movename").textContent = $("name").textContent;
  $("guessed").hidden = true;
  panel();
  tint();
  const id = shown;
  let moves = await kept();
  const fresh = !moves.length;
  if (fresh) moves = await guess();
  if (!motion.on || id !== shown || taken().size || !moves.length) return;
  motion.moves = moves;
  $("guessed").hidden = !fresh;
  panel();
  play(true);
};

$("movebtn").onclick = () => motion.start();
$("movedone").onclick = motion.leave;
$("addmove").onclick = () => {
  if (motion.moves[motion.moves.length - 1].parts.length) motion.moves.push(blank());
  motion.sel = motion.moves.length - 1;
  play(false);
  scrub(0);
  panel();
};
for (const b of document.querySelectorAll("[data-kind]")) b.onclick = () => {
  const m = motion.moves[motion.sel];
  if (m.kind === b.dataset.kind) return;
  Object.assign(m, { kind: b.dataset.kind, amount: b.dataset.kind === "turn" ? 45 : Math.max(1, Math.round(most({ ...m, kind: "slide" }) / 5)) });
  motion.pinning = false;
  edited();
};
document.querySelectorAll("[data-axis]").forEach((b, k) => { b.onclick = () => { motion.moves[motion.sel].axis = k; edited(); if (!motion.playing) play(true); }; });
$("far").oninput = () => { motion.moves[motion.sel].amount = +$("far").value; if (!motion.playing) scrub(1); edited(); };
$("otherway").onclick = () => { motion.moves[motion.sel].sign *= -1; edited(); };
$("inside").onclick = () => { motion.inside = !motion.inside; parts.rev++; panel(); };
$("opposite").onclick = () => { motion.moves[motion.sel].opposite = !motion.moves[motion.sel].opposite; edited(); };
$("pin").onclick = () => { motion.pinning = !motion.pinning; play(false); scrub(0); panel(); };
$("playmove").onclick = () => play(!motion.playing);
$("scrub").oninput = () => { play(false); scrub(+$("scrub").value); };
})();
