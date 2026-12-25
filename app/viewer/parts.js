"use strict";
// The parts of the model: which are hidden, which is picked, how far apart they are pulled, and the list on the left.
// viewer.js draws from what is kept here: model.all = [{name, group, lo, hi, off, hidden}] and parts.apart (0 together, 1 fully apart).
const parts = { apart: 0, want: 0, picked: new Set(), rev: 0, reach: 1, alone: null, before: null };     // alone: the isolated parts, before: what was hidden until then

const middle = (p) => p.lo.map((v, k) => (v + p.hi[k]) / 2);
const neat = (name) => name.replace(/\((?:mirror|\d+)\)|<\d+>/gi, "").replace(/_/g, " ").replace(/\s+/g, " ").trim();      // "axe(Mirror)" is an axe
const title = (p, i) => neat(p.name) || "Part " + (i + 1);

function spread() {                                       // where each part goes when the model is pulled apart
  const groups = new Map();
  for (const p of model.all) {
    if (!groups.has(p.group)) groups.set(p.group, { lo: [...p.lo], hi: [...p.hi], n: 0 });
    const g = groups.get(p.group);
    g.n++;
    for (let k = 0; k < 3; k++) { g.lo[k] = Math.min(g.lo[k], p.lo[k]); g.hi[k] = Math.max(g.hi[k], p.hi[k]); }
  }
  const whole = Math.hypot(...model.size) || 1;
  parts.reach = model.radius;
  const longest = Math.max(...model.size), more = model.size.map((s) => Math.min(2, Math.sqrt(longest / (s || longest))));       // a flat model opens up more across its thin side
  for (const p of model.all) {                            // an assembly moves out as one, and its own parts move out from its middle
    const g = groups.get(p.group), c = middle(p), big = Math.hypot(...g.hi.map((v, k) => v - g.lo[k])) > whole * 0.7;
    const gc = big ? c : middle(g);
    p.off = c.map((v, k) => ((gc[k] - model.mid[k]) * 1.3 + (v - gc[k]) * 1.9) * more[k]);
    parts.reach = Math.max(parts.reach, Math.hypot(...c.map((v, k) => v + p.off[k] - model.mid[k])) + Math.hypot(...p.hi.map((v, k) => v - p.lo[k])) / 2);
  }
  parts.reach = Math.max(model.radius, parts.reach * 0.85);      // the few parts furthest out may come close to the edge
  parts.rev++;
}

function changed() {                                      // after hiding, showing or picking
  parts.rev++;
  const hidden = model ? model.all.filter((p) => p.hidden).length : 0, n = parts.picked.size;
  const first = n ? [...parts.picked][0] : -1;
  $("pick").hidden = !n && !hidden;
  const alone = parts.alone && [...parts.alone];
  $("picked").textContent = n ? title(model.all[first], first) + (n > 1 ? `  ×${n}` : "")
    : alone ? "Only " + (alone.length > 1 ? alone.length + " parts" : title(model.all[alone[0]], alone[0])) : `${hidden} part${hidden > 1 ? "s" : ""} hidden`;
  $("hide").hidden = $("only").hidden = !n;
  $("back").hidden = !hidden;
  $("back").textContent = alone ? "Exit isolate" : "Show all";
  for (const li of $("list").children) {
    li.classList.toggle("on", li.ids.every((i) => parts.picked.has(i)));
    li.classList.toggle("off", li.ids.every((i) => model.all[i].hidden));
  }
}

function pick(ids) { parts.picked = new Set(ids); changed(); }
function setHidden(ids, hidden) {
  for (const i of ids) { model.all[i].hidden = hidden; if (hidden) parts.picked.delete(i); else if (parts.alone) parts.alone.add(i); }
  changed();
}
function isolate(ids) {                                    // only these are left, and the view moves in on them
  if (!ids.length) return;
  if (!parts.alone) parts.before = model.all.map((p) => p.hidden);
  parts.alone = new Set(ids);
  model.all.forEach((p, i) => { p.hidden = !parts.alone.has(i); });
  view.panX = view.panY = 0;
  pick([]);
}
function rejoin() {                                       // back to how it was before
  model.all.forEach((p, i) => { p.hidden = parts.before[i]; });
  parts.alone = parts.before = null;
  view.panX = view.panY = 0;
  changed();
}
function aim() {                                          // what the view should look at, and how big that is
  if (!parts.alone) return { mid: model.mid, size: model.radius + (parts.reach - model.radius) * parts.apart };
  const lo = [Infinity, Infinity, Infinity], hi = [-Infinity, -Infinity, -Infinity];
  for (const i of parts.alone) for (let k = 0, p = model.all[i]; k < 3; k++) {
    lo[k] = Math.min(lo[k], p.lo[k] + p.off[k] * parts.apart);
    hi[k] = Math.max(hi[k], p.hi[k] + p.off[k] * parts.apart);
  }
  return { mid: lo.map((v, k) => (v + hi[k]) / 2), size: Math.hypot(...lo.map((v, k) => hi[k] - v)) / 2 || model.radius };
}
function showAll() { parts.alone = parts.before = null; if (model) { for (const p of model.all) p.hidden = false; changed(); } }
function pull(amount) {                                   // 0 to 1; it glides there
  parts.want = amount;
  $("amount").value = amount * 100;
  $("explode").classList.toggle("on", amount > 0);
  $("apart").hidden = !(amount > 0);
}
function tidy() {                                         // a new model, or the window opened again
  if (window.stress) stress.leave();
  if (window.motion) motion.leave();
  if (window.tools) tools.leave();
  parts.apart = 0;
  parts.picked.clear();
  pull(0);
  if (model) showAll(); else changed();
}

const EYE = '<svg viewBox="0 0 16 16" width="16" height="16"><path d="M1.5 8S4 3.8 8 3.8 14.5 8 14.5 8 12 12.2 8 12.2 1.5 8 1.5 8z"/><path d="M8 6.2a1.8 1.8 0 1 0 0 3.6 1.8 1.8 0 0 0 0-3.6z"/><path class="slash" d="M3 13L13 3"/></svg>';
function row(name, ids, inside) {
  const li = document.createElement("li");
  li.ids = ids;
  const add = (cls, label, act) => {
    const b = document.createElement("button");
    b.className = cls;
    b.setAttribute("aria-label", label);
    b.onclick = act;
    li.append(b);
    return b;
  };
  li.arrow = add("open none", "Show what is in " + name, null);
  li.arrow.textContent = "\u203a";
  const b = add("name", name, () => pick(li.classList.contains("on") ? [] : li.ids.filter((i) => !model.all[i].hidden)));
  b.textContent = name + (ids.length > 1 ? `  ×${ids.length}` : "");
  b.title = name;
  add("eye", "Hide or show " + name, () => setHidden(li.ids, !li.classList.contains("off"))).innerHTML = EYE;
  if (inside) li.classList.add("in");
  return li;
}
function byName(ids) {                                    // the same part used several times is one row
  const rows = new Map();
  for (const i of ids) { const t = title(model.all[i], i); if (!rows.has(t)) rows.set(t, []); rows.get(t).push(i); }
  return [...rows].sort((a, b) => a[0].localeCompare(b[0], undefined, { numeric: true }));
}
function listParts() {
  const groups = new Map();
  model.all.forEach((p, i) => { if (!groups.has(p.group)) groups.set(p.group, []); groups.get(p.group).push(i); });
  const top = [...groups.keys()].reduce((a, b) => (b.split("#").length < a.split("#").length ? b : a));       // the whole model isn't a group in itself
  const rows = byName(groups.get(top)).map(([name, ids]) => row(name, ids));
  for (const [path, ids] of groups) {
    if (path === top) continue;
    const name = neat(path.slice(path.lastIndexOf("/") + 1)) || "Group", li = row(name, ids);
    li.querySelector(".name").textContent = `${name}  ·  ${ids.length} parts`;
    li.arrow.classList.remove("none");
    li.arrow.onclick = () => {
      const open = li.arrow.classList.toggle("down");
      if (open) li.after(...byName(ids).map(([name, some]) => { const r = row(name, some, true); r.owner = li; return r; }));
      else for (const r of [...$("list").children]) if (r.owner === li) r.remove();
      changed();
    };
    rows.push(li);
  }
  $("list").replaceChildren(...rows);
  const several = model.all.length > 1;                   // one solid piece can't be taken apart
  for (const b of ["explode", "partsbtn"]) $(b).classList.toggle("dim", !several);
  if (!several) $("parts").hidden = true;
  changed();
}

$("hide").onclick = () => setHidden([...parts.picked], true);
$("only").onclick = () => isolate([...parts.picked]);
$("back").onclick = () => (parts.alone ? rejoin() : showAll());
$("all").onclick = showAll;
let saying = 0;
function whole() {                                        // true, and says why, when there is nothing to take apart
  if (model && model.all.length > 1) return false;
  $("say").textContent = model ? "This model is one solid piece, so there are no parts to take apart." : "The model is still loading.";
  $("say").hidden = false;
  clearTimeout(saying);
  saying = setTimeout(() => { $("say").hidden = true; }, 4000);
  return true;
}
$("explode").onclick = () => whole() || pull(parts.want > 0 ? 0 : 0.6);
$("amount").oninput = () => { parts.want = $("amount").value / 100; };
$("partsbtn").onclick = () => { if (whole()) return; $("parts").hidden = !$("parts").hidden; $("partsbtn").classList.toggle("on", !$("parts").hidden); };
