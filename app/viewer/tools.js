"use strict";
// The "Tools" menu of the 3D view: build guide, shopping list and grip check. They share one side panel.
(() => {
const tools = { on: "", rev: 0, poses: new Map(), shown: null };
window.tools = tools;
const esc = (s) => String(s).replace(/[&<>]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" }[c]));
const size = (i) => model.all[i].lo.map((v, k) => model.all[i].hi[k] - v);
const bulk = (i) => size(i).reduce((a, v) => a * Math.max(v, 0.5), 1);
const decal = (i) => Math.min(...size(i)) < 0.25;                          // printed lettering on a servo, not a thing you hold
const HARDWARE = /\b(AS|BS|DIN|ISO) ?\d|screw|\bnut\b|bolt|washer|socket|\bpin\b|\bM\d/i;
const BOUGHT = /servo|motor|\bMG ?\d|\bSG ?\d|horn|bearing|spring|magnet|arduino|battery|switch/i;
const round2 = (v) => (v >= 100 ? Math.round(v).toLocaleString("en-US") : +v.toPrecision(2));
const body = () => $("toolbody");
const changedLook = () => { tools.rev++; parts.rev++; };

async function mesh(piece) {                                // a piece's triangles and normals, per part
  const buf = await (await fetch(`mesh/${shown}/${piece}`)).arrayBuffer(), n = new DataView(buf).getUint32(0, true);
  return { buf, start: 4 + n, total: JSON.parse(new TextDecoder().decode(new Uint8Array(buf, 4, n))).corners };
}

// ---------------------------------------------------------------- shopping list
const NAMES = [
  [/AS ?1420.*M([\d,.]+) ?x ?([\d,.]+)/i, (m) => `M${m[1]} \u00d7 ${m[2]} socket head screw`],
  [/BS ?4168.*M([\d,.]+) ?x ?([\d,.]+)/i, (m) => `M${m[1]} \u00d7 ${m[2]} socket head screw`],
  [/AS ?1427.*M([\d,.]+) ?x ?([\d,.]+)/i, (m) => `M${m[1]} \u00d7 ${m[2]} machine screw`],
  [/AS ?1474.*M([\d,.]+)/i, (m) => `M${m[1]} nut`],
  [/socket.*head.*M([\d,.]+) ?x ?([\d,.]+)/i, (m) => `M${m[1]} \u00d7 ${m[2]} socket head screw`],
  [/horn/i, () => "Servo horn (comes with the servo)"],
  [/\b(MG ?90S?|SG ?90|MG ?996R?)(?=\b|_| )/i, (m) => m[1].toUpperCase().replace(" ", "").replace(/^MG90$/, "MG90S") + " servo"]];
function buyName(i) {
  const raw = model.all[i].name.replace(/_/g, " ");
  for (const [re, say] of NAMES) { const m = raw.match(re); if (m) return say(m).replace(/,/g, "."); }
  return title(model.all[i], i).replace(/\s*v\d+$/i, "");
}
function volumeArea(p, from, corners) {
  let vol = 0, area = 0;
  for (let t = from * 3; t < (from + corners) * 3; t += 9) {
    const [ax, ay, az, bx, by, bz, cx, cy, cz] = p.subarray(t, t + 9);
    vol += (ax * (by * cz - bz * cy) + ay * (bz * cx - bx * cz) + az * (bx * cy - by * cx)) / 6;
    const u = [bx - ax, by - ay, bz - az], v = [cx - ax, cy - ay, cz - az];
    area += Math.hypot(u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]) / 2;
  }
  return [Math.abs(vol), area];
}
async function list() {
  $("toolname").textContent = $("name").textContent;
  body().innerHTML = "<p class='wait'>Counting\u2026</p>";
  const loaded = {}, buy = new Map(), print = new Map(), id = shown;
  for (let i = 0; i < model.all.length; i++) {
    if (decal(i)) continue;
    const name = model.all[i].name, bought = HARDWARE.test(name) || BOUGHT.test(name), label = bought ? buyName(i) : title(model.all[i], i).replace(/\s*v\d+$/i, "");
    const row = (bought ? buy : print).get(label) || { ids: [], grams: 0 };
    row.ids.push(i);
    if (!bought) {
      const [piece, , from, corners] = model.all[i].at;
      const m = loaded[piece] || (loaded[piece] = await mesh(piece));
      const [vol, area] = volumeArea(new Float32Array(m.buf, m.start, m.total * 3), from, corners), wall = Math.min(vol, area * 0.84);
      row.grams += ((wall + (vol - wall) * 0.15) * 1.24) / 1000;
    }
    (bought ? buy : print).set(label, row);
  }
  if (tools.on !== "list" || id !== shown) return;
  const rows = [], section = (head, map) => !map.size ? "" : `<small>${head}</small>` + [...map].sort((a, b) => a[0].localeCompare(b[0], undefined, { numeric: true })).map(([label, r]) => {
    rows.push(r);
    return `<button class="item" data-row="${rows.length - 1}"><b>${r.ids.length}\u00d7</b><span>${esc(label)}</span><em>${r.grams ? round2(r.grams) + " g" : ""}</em></button>`;
  }).join("");
  const total = [...print.values()].reduce((s, r) => s + r.grams, 0);
  body().innerHTML = section("To buy", buy) + section("To print", print) + `<small>${total ? `About ${round2(total)} g of PLA in all, with 2 walls and 15% infill. ` : ""}Press a line to see it.</small><button id="copylist">Copy the list</button>`;
  for (const b of body().querySelectorAll("[data-row]")) b.onclick = () => {
    const on = !b.classList.contains("on");
    for (const other of body().querySelectorAll("[data-row]")) other.classList.remove("on");
    b.classList.toggle("on", on);
    parts.picked = new Set(on ? rows[+b.dataset.row].ids : []);
    changedLook();
  };
  $("copylist").onclick = async () => {
    const lines = (head, map) => (map.size ? [head, ...[...map].map(([l, r]) => `  ${r.ids.length} x ${l}`)] : []);
    try { await navigator.clipboard.writeText([...lines("To buy", buy), ...lines("To print", print)].join("\n").replace(/\u00d7/g, "x")); $("copylist").textContent = "Copied"; }
    catch (err) { $("copylist").textContent = "Couldn't copy it"; }
  };
}

// ---------------------------------------------------------------- build guide
let steps = [], at = 0, slide = 1, playing = 0;
function plan() {                                           // an order to put it together: the big part first, then what touches what is there
  const all = model.all.map((p, i) => i), labels = all.filter(decal), real = all.filter((i) => !decal(i)), hard = (i) => HARDWARE.test(model.all[i].name);
  const touch = (i, j) => [0, 1, 2].every((k) => model.all[i].lo[k] <= model.all[j].hi[k] + 0.6 && model.all[j].lo[k] <= model.all[i].hi[k] + 0.6);
  const main = real.filter((i) => !hard(i)), start = (main.length ? main : real).reduce((a, b) => (bulk(b) > bulk(a) ? b : a));
  const placed = new Set([start]), out = [[start]], name = (i) => (hard(i) || BOUGHT.test(model.all[i].name) ? buyName(i) : title(model.all[i], i));
  while (placed.size < real.length) {
    const left = real.filter((i) => !placed.has(i)), near = left.filter((i) => [...placed].some((j) => touch(i, j)));
    const ready = (i) => !hard(i) || main.every((j) => placed.has(j) || !touch(i, j));       // a screw goes in once what it holds is there
    const pool = [near.filter((i) => !hard(i)), near.filter(ready), left.filter((i) => !hard(i)), left].find((l) => l.length);
    const next = pool.reduce((a, b) => (bulk(b) > bulk(a) ? b : a)), same = left.filter((i) => name(i) === name(next) && (i === next || !hard(next) || ready(i)));
    same.forEach((i) => placed.add(i));
    out.push(same);
  }
  for (const d of labels) { const step = out.find((s) => s.some((i) => touch(i, d))); (step || out[0]).push(d); }
  return out;
}
function showStep(n) {
  at = Math.max(0, Math.min(steps.length - 1, n));
  slide = 0;
  const real = steps[at].filter((i) => !decal(i)), label = HARDWARE.test(model.all[real[0]].name) || BOUGHT.test(model.all[real[0]].name) ? buyName(real[0]) : title(model.all[real[0]], real[0]).replace(/\s*v\d+$/i, "");
  tools.shown = new Set(steps.slice(0, at + 1).flat());
  parts.picked = new Set(at ? steps[at] : []);
  body().innerHTML = `<p class="stepno">Step ${at + 1} of ${steps.length}</p><p class="stepdo">${at ? "Add" : "Start with"} ${real.length > 1 ? real.length + " \u00d7 " : "the "}<b>${esc(label)}</b></p>`
    + `<div class="stepbar"><i style="width:${(100 * (at + 1)) / steps.length}%"></i></div>`
    + `<div class="three"><button id="prevstep" ${at ? "" : "disabled"}>Back</button><button id="playsteps" class="main">${playing ? "Pause" : "Play"}</button><button id="nextstep" ${at < steps.length - 1 ? "" : "disabled"}>Next</button></div>`
    + `<small>The order is worked out from which parts touch, so check it before you follow it.</small>`;
  $("prevstep").onclick = () => { stop(); showStep(at - 1); };
  $("nextstep").onclick = () => { stop(); showStep(at + 1); };
  $("playsteps").onclick = () => {
    if (playing) return stop(), showStep(at);
    playing = setInterval(() => (at < steps.length - 1 ? showStep(at + 1) : (stop(), showStep(at))), 2200);
    showStep(at < steps.length - 1 ? at : 0);
  };
  poses();
}
function stop() { clearInterval(playing); playing = 0; }
function poses() {                                          // the parts being added come in from a little way off
  tools.poses.clear();
  const left = (1 - slide) ** 3;
  if (at) for (const i of steps[at]) {
    const off = model.all[i].off, long = Math.hypot(...off) || 1, far = model.radius * 0.45 * left;
    tools.poses.set(i, [0, 0, 0, 1, ...off.map((v) => (v / long) * far), 0]);
  }
  changedLook();
}
tools.step = (dt) => {
  if (tools.on === "guide" && slide < 1) { slide = Math.min(1, slide + dt / 0.8); poses(); }
};

// ---------------------------------------------------------------- grip check
const SERVOS = [["MG90S", 1.8], ["SG90", 1.6], ["MG996R", 10], ["DS3218", 18], ["Other", 0]];
function grip() {
  $("toolname").textContent = $("name").textContent;
  const names = model.all.map((p) => p.name).join(" "), found = Math.max(0, SERVOS.findIndex(([n]) => new RegExp(n.replace("MG90S", "MG ?90"), "i").test(names)));
  const gear = model.all.map((p, i) => i).filter((i) => /gear|pinion/i.test(model.all[i].name)).sort((a, b) => bulk(b) - bulk(a))[0];
  const radius = gear === undefined ? 9 : Math.round(Math.max(...size(gear)) * 0.45 * 10) / 10;
  body().innerHTML = `<div class="line"><span>Servo</span><select id="servo">${SERVOS.map(([n], i) => `<option value="${i}"${i === found ? " selected" : ""}>${n}</option>`).join("")}</select></div>`
    + `<div class="line"><span>Torque</span><span class="amount"><input id="torque" type="number" min="0.1" step="0.1" value="${SERVOS[found][1]}">kg\u00b7cm</span></div>`
    + `<div class="line"><span>Gear radius</span><span class="amount"><input id="radius" type="number" min="1" step="0.5" value="${radius}">mm</span></div>`
    + `<div class="line"><span>Jaw faces</span><select id="grippy"><option value="0.35">Bare plastic</option><option value="0.8">Rubber</option></select></div>`
    + `<div class="line"><span>To lift</span><span class="amount"><input id="load" type="number" min="1" step="10" value="200">g</span></div><div id="gripsays"></div>`
    + `<small>For two jaws driven by one gear between two racks, with 40% lost to rubbing, and twice the weight allowed for. A rule of thumb, not a promise.</small>`;
  const work = () => {
    const torque = (+$("torque").value || 0) * 0.0981, r = (+$("radius").value || 1) / 1000, mu = +$("grippy").value, load = +$("load").value || 0;
    const total = (torque * 0.6) / r, each = total / 2, lifts = ((2 * mu * each) / 9.81 / 2) * 1000, yes = lifts >= load;
    $("gripsays").innerHTML = `<p class="gripbox ${yes ? "yes" : "no"}"><i></i><span><b>${yes ? "It can lift that" : "It can't lift that safely"}</b><small>It lifts about ${round2(lifts)} g.`
      + `${yes ? "" : ` For ${round2(load)} g you need about ${round2(((+$("torque").value || 0) * load) / lifts)} kg\u00b7cm.`}</small></span></p><p class="squeeze">Each jaw squeezes with about <b>${round2(each)} N</b>.</p>`;
  };
  $("servo").onchange = () => { const [, t] = SERVOS[+$("servo").value]; if (t) $("torque").value = t; work(); };
  for (const id of ["torque", "radius", "load"]) $(id).oninput = work;
  $("grippy").onchange = work;
  work();
}

// ---------------------------------------------------------------- the menu and the panel
const TITLES = { list: "Shopping list", guide: "Build guide", grip: "Grip check" };
tools.leave = () => {
  $("toolmenu").hidden = true;
  if (!tools.on) return;
  stop();
  tools.on = "";
  tools.shown = null;
  tools.poses.clear();
  document.body.classList.remove("tooling");
  $("toolsbtn").classList.remove("on");
  if (model) {
    parts.picked.clear();
    changedLook();
    changed();
  }
};
function open(name) {
  tools.leave();
  if (window.stress) stress.leave();
  if (window.motion) motion.leave();
  if (parts.alone) rejoin();
  showAll();
  pull(0);
  if (view.spin) $("spin").onclick();
  parts.picked.clear();
  tools.on = name;
  document.body.classList.add("tooling");
  $("toolsbtn").classList.add("on");
  $("parts").hidden = true;
  $("partsbtn").classList.remove("on");
  $("tooltitle").textContent = TITLES[name];
  changed();
  if (name === "list") list();
  else if (name === "grip") grip();
  else { $("toolname").textContent = $("name").textContent; steps = plan(); showStep(0); }
}
tools.click = () => !!tools.on;                            // while a tool is open, clicking the model picks nothing
tools.hides = (i) => tools.on === "guide" && tools.shown && !tools.shown.has(i);
tools.write = (data, i) => { const p = tools.poses.get(i); if (p) data.set(p, i * 8); };

$("toolsbtn").onclick = () => {
  if (!model) return;
  if (tools.on) return tools.leave();
  $("toolmenu").hidden = !$("toolmenu").hidden;
};
for (const b of document.querySelectorAll("[data-tool]")) b.onclick = () => { $("toolmenu").hidden = true; open(b.dataset.tool); };
$("tooldone").onclick = tools.leave;
})();
