"use strict";
/* The everyday screens (vo_screens.py): your morning, two things compared, your projects and the boards you kept.
   What is on them comes as data; all words are put in as text, never as HTML. */
const screens = (() => {
  const $ = (id) => document.getElementById(id);
  let id = 0, rev = -1, state = {}, page = null, steps = [], told = -1, written = "", asked = 0, kind = "", heard = new Set();
  const line = spokenLine($("line")), pen = spokenLine($("line"));         // the words at the bottom, and the words on a card that is being written

  /** h("div.row.on", { onclick }, "text", child, ...) */
  function h(tag, attrs, ...inside) {
    const [name, ...classes] = tag.split("."), el = document.createElement(name);
    if (classes.length) el.className = classes.join(" ");
    for (const k in attrs || {}) if (attrs[k] !== undefined && attrs[k] !== null) k.startsWith("on") ? (el[k] = attrs[k]) : el.setAttribute(k, attrs[k]);
    el.append(...inside.flat().filter((x) => x !== null && x !== undefined && x !== ""));
    return el;
  }
  const ICONS = {
    tick: "M3.5 8.5l3 3 6-7", close: "M4 4l8 8M12 4l-8 8", back: "M10 3L5 8l5 5", plus: "M8 3v10M3 8h10", reply: "M7 4L3 8l4 4M3 8h6a4 4 0 0 1 4 4",
    file: "M4.5 2h5l3 3v9h-8zM9.5 2v3h3", cube: "M8 1.8l5.5 3v6.4L8 14.2l-5.5-3V4.8zM2.5 4.8L8 8l5.5-3.2M8 8v6.2", bell: "M4 11V7a4 4 0 0 1 8 0v4l1 1.2H3zM7 14h2",
  };
  function icon(name) {
    const s = document.createElementNS("http://www.w3.org/2000/svg", "svg"), p = document.createElementNS(s.namespaceURI, "path");
    s.setAttribute("viewBox", "0 0 16 16"); s.setAttribute("aria-hidden", "true"); p.setAttribute("d", ICONS[name]); s.append(p);
    return s;
  }
  const act = (verb, d = {}) => fetch("screen/" + verb, { method: "POST", body: JSON.stringify(d) });
  const weather = (label, size) => h("img", { src: "icon/" + encodeURIComponent(label), alt: "", width: size, height: size });
  /** A line to type in. Enter sends it. */
  function entry(hint, verb, more = {}) {
    const i = h("input.entry", { placeholder: hint, "aria-label": hint, maxlength: 300, id: "entry-" + verb, autocomplete: "off", spellcheck: "false" });
    i.onkeydown = (e) => { if (e.key === "Enter" && (i.value.trim() || verb === "find")) { act(verb, { ...more, text: i.value }); if (verb !== "find") i.value = ""; } };
    return i;
  }
  const check = (done, text, go) => h("button.check" + (done ? ".done" : ""), { onclick: go, role: "checkbox", "aria-checked": String(done) }, h("i", {}, icon("tick")), h("span", {}, text));
  const loading = () => h("div.loading", { "aria-label": "Loading" }, h("i"), h("i"), h("i"));
  const none = (text) => h("p.none", {}, text);
  const words = (text) => text.split(" ").filter(Boolean).map((t) => h("span.w", {}, t + " "));

  // ---- the pages
  const PAGES = {
    morning(d) {
      const part = (name, title, value, fill) => h("section." + name, { "data-part": name }, h("h2", {}, title), !value ? loading() : value.off ? none(value.off) : fill(value));
      return h("div.morning", {},
        h("section.weather", { "data-part": "weather" }, !d.weather ? loading() : d.weather.off ? none(d.weather.off) : [
          h("div.now", {}, weather(d.weather.label, 104), h("div", {}, h("b", {}, d.weather.temp + "°"), h("p", {}, d.weather.label), h("p.quiet", {}, `${d.weather.title}  ·  High ${d.weather.hi}°, low ${d.weather.lo}°`))),
          h("div.hours", {}, d.weather.hours.map(([t, deg, code]) => h("div", {}, h("span", {}, t.slice(0, 2).replace(/^0(?=\d)/, "") + ":00"), weather(codes(code), 34), h("b", {}, deg + "°")))),
        ]),
        part("calendar", "Calendar", d.calendar, (c) => c.rows.length ? h("ul", {}, c.rows.map((r) => h("li" + (r.past ? ".past" : ""), {}, h("time", {}, r.at), h("span", {}, r.what), h("small", {}, r.long))),
          c.count > c.rows.length ? h("li.past", {}, h("time"), h("span", {}, `${c.count - c.rows.length} more`)) : null) : none("Nothing on today.")),
        part("mail", "Email", d.mail, (m) => m.rows.length ? h("ul", {}, m.rows.map((r) => h("li", {}, h("div", {}, h("b", {}, r.who), h("small", {}, r.when)), h("span", {}, r.note || r.sub), r.tag === "reply" ? h("em", {}, icon("reply"), "Needs a reply") : null)))
          : none(m.unread ? "Only newsletters and notifications." : "Your inbox is clear.")),
        part("todo", "To-do", d.todo, (t) => [h("div.checks", {}, t.rows.map((r) => check(r.done, r.what, () => act("tick", { id: r.id }))), t.reminders.map((r) => h("p.reminder", {}, icon("bell"), h("span", {}, r.what), h("small", {}, r.when)))),
          !t.rows.length && !t.reminders.length ? none("Nothing to do. Enjoy it.") : null, entry("Add something to do", "add")]));
    },

    compare(d) {
      const n = d.items.length, best = (d.pick || {}).n || 0;
      return h("div.compare", { style: `--n:${n}` },
        h("div.heads", {}, h("span"), d.items.map((x, i) => h("div.item" + (best === i + 1 ? ".best" : ""), {},
          h("div.photo", {}, x.pic !== null && x.pic !== undefined ? h("img", { src: `pic/${id}/${x.pic}`, alt: x.name }) : h("span", {}, x.name[0] || "")), h("div", {}, h("h2", {}, x.name), h("p", {}, x.is))))),
        h("div.table", {}, d.rows.map((r) => h("div.cmp", { "data-part": r.id }, h("span", {}, r.name), r.v.map((v, i) => h("p" + (r.best === i + 1 ? ".wins" : ""), {}, r.best === i + 1 ? icon("tick") : null, h("span", {}, v))))),
          loading()),
        d.pick ? h("div.pick", { "data-part": "pick" }, h("b", {}, best ? "I'd pick " + d.items[best - 1].name : "It depends"), h("p", {}, d.pick.why), h("p.quiet", {}, d.pick.else)) : null,
        d.sources.length ? h("div.sources", {}, h("span", {}, "From"), d.sources.map((s, i) => h("button", { onclick: () => act("source", { n: i }), title: s.title }, s.site))) : null);
    },

    recap(d) {
      if (!d.summary && !d.points.length) return h("div.recap", {}, loading());
      const card = (key, title, more) => d[key].length ? h("section." + key, { "data-part": key }, h("h2", {}, title), h("ul", {}, d[key].map((t, i) => h("li", { "data-part": key + i }, h("i"), h("p", {}, words(t))))), more) : null;
      const add = h("button.main", { onclick: () => act("todo"), disabled: d.added ? "" : null }, d.added ? "Added to your list" : "Add to my to-do list");
      const side = [card("decided", "Decided"), card("todo", "To do", add)].filter(Boolean);
      return h("div.recap", {}, d.summary ? h("p.lead", { "data-part": "summary" }, words(d.summary)) : null,
        !d.ready ? loading() : d.points.length || side.length ? h("div.cards", {}, card("points", "Key points"), side.length ? h("div.side", {}, side) : null) : null);
    },

    projects(d) {
      if (d.view === "all") return h("div.gallery", {},
        h("div.grid", {}, d.projects.map((p) => h("button.card", { onclick: () => act("open", { id: p.id }) }, h("h2", {}, p.name),
          h("p", {}, p.next ? "Next: " + p.next : p.done ? "Everything is done" : "No next step yet"),
          p.left + p.done ? h("div.bar", {}, h("i", { style: `width:${100 * p.done / (p.left + p.done)}%` })) : null,
          h("small", {}, [p.left + p.done ? `${p.done} of ${p.left + p.done} done` : "", p.notes ? `${p.notes} note${p.notes > 1 ? "s" : ""}` : "", p.files ? `${p.files} file${p.files > 1 ? "s" : ""}` : ""].filter(Boolean).join("  ·  ") || "Empty")))),
        h("div.foot", {}, entry("New project", "new"), d.away.length ? h("div.away", {}, h("span", {}, "Put away"), d.away.map((p) => h("button", { onclick: () => act("back", { id: p.id }), title: "Bring back" }, p.name))) : null));
      const file = (f, buttons) => h("li" + (f.gone ? ".gone" : ""), {}, h("i.ext", {}, f.ext || "FILE"), h("div", {}, h("span", {}, f.name), h("small", {}, f.gone ? "Not there any more" : f.where)), buttons);
      const x = (what, label) => h("button.x", { onclick: () => act("remove", what), "aria-label": "Remove " + label }, icon("close"));
      return h("div.project", {},
        h("section", {}, h("h2", {}, "Next steps"), h("div.checks", {}, d.next.map((s) => h("div.of", {}, check(s.done, s.text, () => act("tick", { id: s.id })), x({ id: s.id }, s.text)))), !d.next.length ? none("What has to happen first?") : null, entry("Add a step", "step")),
        h("section", {}, h("h2", {}, "Notes"), h("ul", {}, d.notes.map((s) => h("li.of", {}, h("div", {}, h("span", {}, s.text), h("small", {}, s.when)), x({ id: s.id }, "note")))), !d.notes.length ? none("Ideas, sizes, links, anything.") : null, entry("Add a note", "note")),
        h("section.files", {}, h("h2", {}, "Files and models"), h("ul", {}, d.files.map((f) => file(f, [
          f.d3 && !f.gone ? h("button.small", { onclick: () => act("view3d", { n: f.n }) }, "3D") : null, !f.gone ? h("button.small", { onclick: () => act("openfile", { n: f.n }) }, "Open") : null, x({ n: f.n }, f.name)]))),
          !d.files.length && !d.found ? none("Find a file by its name below.") : null,
          d.found ? h("ul.found", {}, d.found.length ? d.found.map((f) => file(f, h("button.small.main", { onclick: () => act("add", { n: f.n }) }, "Add"))) : h("li", {}, none("No file with that name."))) : null,
          entry("Find a file to add", "find")));
    },

    print(d) {
      const pick = (label, on, go) => h("button.chip" + (on ? ".on" : ""), { onclick: go, "aria-pressed": String(!!on) }, label), busy = !!d.stage, w = d.sel === null || d.sel === undefined ? null : d.ways.find((x) => x.n === d.sel);
      const set = (what) => act("set", what), want = d.want || {};
      const step = (label, value, unit, less, more) => h("div.step", {}, h("span", {}, label), h("button", { onclick: () => set(less), "aria-label": "Less: " + label }, "\u2212"), h("b", {}, value + unit), h("button", { onclick: () => set(more), "aria-label": "More: " + label }, "+"));
      const menu = h("select", { "aria-label": "Infill pattern", id: "infill" }, (d.infills || []).map((n) => h("option", { value: n }, n))); menu.value = want.infill; menu.onchange = () => set({ infill: menu.value });
      const over = d.sent ? h("div.over", {}, h("h2", {}, "Opening it in Bambu Studio"), h("p", {}, "Press Print plate there to start.")) : d.failed ? h("div.over", {}, h("h2", {}, "That can't be printed"), h("p", {}, d.failed))
        : busy && !printView.has(id) ? h("div.over", {}, loading(), h("p", {}, d.stage)) : busy ? h("div.working", {}, h("i.spin"), "Slicing") : null;
      const fill = [0, 5, 10, 15, 20, 25, 30, 40, 50, 60, 80, 100], near = (up) => (up ? fill.find((x) => x > want.density) : [...fill].reverse().find((x) => x < want.density)) ?? want.density;
      const size = (by) => ({ scale: Math.max(10, Math.round((want.scale + by) / 10) * 10) });
      return h("div.print", {},
        h("div.see", {}, printView.show(id, w && !busy ? d.round * 10 + d.sel : 0, d.plate, d.peek, d), over),
        d.ways.length > 1 ? h("ul.ways", { "aria-label": "Ways to lay it" }, d.ways.map((x) => h("li", {}, h("button.way" + (x.n === d.sel && !busy ? ".on" : ""), { onclick: () => act("way", { n: x.n }), "aria-pressed": String(x.n === d.sel), disabled: x.time ? null : "", title: x.bad || x.size + (x.support ? ", needs support" : ", no support") },
          h("b", {}, x.name, x.n === d.best ? h("em", {}, "Best") : null), h("small", {}, x.bad ? "Doesn't work" : x.time ? [x.support ? h("i.needs") : null, `${x.time}  \u00b7  ${Math.round(x.grams)} g`] : "Comparing"),
          d.strength && d.strength.ways && x.time ? h("small.holds" + (d.strength.ways[x.n] >= d.strength.need * 0.99 ? ".yes" : ""), {}, `Holds ${d.strength.ways[x.n] >= 10 ? Math.floor(d.strength.ways[x.n]) : d.strength.ways[x.n].toFixed(1)} kg`) : null)))) : null,
        d.material ? h("div.setup", {},
          h("section", {}, h("div.sums", {}, h("div", {}, h("b", {}, w && !busy ? w.time : "\u2026"), h("small", {}, "to print")), h("div", {}, h("b", {}, w && !busy ? w.grams + " g" : "\u2026"), h("small", {}, d.material))),
            h("div.chips", {}, d.chips.map((c) => pick(c, c === d.material, () => c !== d.material && set({ material: c })))),
            h("div.chips", {}, [["fine", "Fine"], ["normal", "Normal"], ["fast", "Fast"]].map(([k, t]) => pick(t, k === want.quality, () => k !== want.quality && set({ quality: k }))), h("span.gap"), pick("Strong", want.strong, () => set({ strong: !want.strong })))),
          h("section.tune", {}, h("div.step", {}, h("span", {}, "Infill"), menu),
            step("Filled", want.density, "%", { density: near(false) }, { density: near(true) }),
            step("Walls", want.walls, "", { walls: Math.max(1, want.walls - 1) }, { walls: want.walls + 1 }),
            step("Size", want.scale, "%", size(-10), size(10)),
            h("div.step", {}, h("span", {}, "Support"), h("button.wide", { onclick: () => set({ support: !want.support }), "aria-pressed": String(!!want.support) }, want.support ? "Where needed" : "None"))),
          h("p.facts", {}, d.facts),
          h("button.main.go", { onclick: () => act("print"), disabled: w && !busy && !d.sent ? null : "" }, "Print")) : null);
    },

    boards(d) {
      if (!d.boards.length) return h("div.gallery", {}, none("Press Save on a whiteboard or a comparison and it will be here."));
      return h("div.gallery", {}, h("div.grid.boards", {}, d.boards.map((b) => h("div.of", {}, h("button.card", { onclick: () => act("open", { id: b.id }) },
        h("div.thumb", {}, b.kind === "compare" ? h("div.duo", {}, b.pics.length ? b.pics.map((n) => h("img", { src: `pic/${id}/${n}`, alt: "" })) : b.names.map((n) => h("b", {}, n))) : board.thumb(b.steps)),
        h("h2", {}, b.title), h("small", {}, (b.kind === "compare" ? "Comparison" : "Whiteboard") + "  ·  " + b.when)),
        h("button.x", { onclick: () => act("remove", { id: b.id }), "aria-label": "Remove " + b.title }, icon("close"))))));
    },
  };
  const codes = (c) => c === 0 ? "Clear" : c === 1 ? "Mostly clear" : c === 2 ? "Partly cloudy" : c === 3 ? "Overcast" : c < 50 ? "Fog" : c < 60 ? "Drizzle" : c === 65 ? "Heavy rain" : c < 70 ? "Rain" : c === 75 ? "Heavy snow" : c < 80 ? "Snow" : c < 82 ? "Showers" : c < 90 ? "Heavy rain" : "Thunderstorm";

  /** A recap is written as large as its cards allow. */
  function fit() {
    const cards = $("content").querySelector(".cards");
    if (!cards) return;
    for (const size of [22, 21, 20, 19, 18, 17]) {
      cards.style.setProperty("--size", size + "px");
      if ([...cards.querySelectorAll("ul")].every((u) => u.scrollHeight <= u.clientHeight + 1) && cards.scrollHeight <= cards.clientHeight + 1) break;
    }
  }
  addEventListener("resize", fit);

  function draw(d, first) {
    const old = $("content"), typing = document.activeElement && document.activeElement.classList.contains("entry") ? document.activeElement : null;
    const seen = {};
    for (const el of old.querySelectorAll("ul, .checks, .table, .grid")) seen[el.className + el.parentElement.className] = el.scrollTop;
    const fresh = PAGES[kind](d);
    old.replaceChildren(fresh);
    old.classList.toggle("fresh", first);
    for (const el of fresh.querySelectorAll("ul, .checks, .table, .grid")) el.scrollTop = seen[el.className + el.parentElement.className] || 0;
    if (typing) { const again = $(typing.id); if (again) { again.value = typing.value; again.focus(); } }
    const one = kind === "projects" && d.view === "one";
    $("home").hidden = !one; $("putaway").hidden = !one;
    $("undo").hidden = !d.undo;
    $("heading").contentEditable = one ? "plaintext-only" : "false";
    $("when").textContent = d.date || "";
    fit();
    light();
  }

  // ---- what is being said
  function caption() {
    const s = steps[state.now], card = kind === "recap" && s && s.focus.length;          // on a recap the words being said are the ones on the card
    written = s ? s.say : "";
    if (!card) line.set(written);
    else { for (const w of $("line").children) w.classList.add("lit"); line.on([]); }          // an answer stays while the cards are written on
    told = state.now;
  }
  function light() {
    const s = steps[state.now], on = new Set(s && state.state !== "ended" ? s.focus : []);
    let near = null;
    if (kind === "recap") return write();
    if (kind === "compare") {                                          // a row, and the choice, are only there once they are being told
      for (const x of steps.slice(0, state.now + 1)) x.focus.forEach((f) => heard.add(f));
      let any = false;
      for (const el of $("content").querySelectorAll("[data-part]")) { const later = state.state !== "ended" && !heard.has(el.dataset.part); el.classList.toggle("later", later); any = any || !later; }
      const dots = $("content").querySelector(".table .loading"); if (dots) dots.classList.toggle("later", any);
    }
    for (const el of $("content").querySelectorAll("[data-part]")) { const lit = on.has(el.dataset.part); el.classList.toggle("lit", lit); if (lit) near = el; }
    if (near && told !== state.now) near.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }
  /** A recap: every card is laid out from the start, and its words appear one after another. No voice. */
  function write() {
    const over = state.state === "ended", s = steps[state.now], part = !over && s && s.focus[0];
    let near = null;
    for (const el of $("content").querySelectorAll("[data-part]")) {
      const at = steps.findIndex((x) => x.focus[0] === el.dataset.part);
      el.classList.toggle("told", over || at >= 0 && at < state.now || el.tagName === "SECTION" && at < 0);
      el.classList.toggle("saying", el.dataset.part === part);
      if (el.tagName === "SECTION") el.classList.toggle("lit", !!part && part.startsWith(el.dataset.part));
      if (el.dataset.part === part) near = el;
    }
    const todo = $("content").querySelector(".todo"), last = steps.findLastIndex((x) => x.focus[0] && x.focus[0].startsWith("todo"));
    if (todo) todo.classList.toggle("whole", over || state.now >= last);          // its button comes with the last task
    pen.on(near && near.tagName !== "SECTION" ? [...near.querySelectorAll(".w")] : []);
    if (near && told !== state.now) near.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }
  function frame(now) {
    requestAnimationFrame(frame);
    if (!kind) return;
    line.frame(now); pen.frame(now);
  }
  requestAnimationFrame(frame);

  async function news(b) {
    document.body.classList.toggle("screen", !!b);
    if (!b) { kind = ""; id = 0; return; }
    const first = b.id !== id;
    if (first) { id = b.id; rev = -1; steps = []; told = -1; heard = new Set(); line.set(""); kind = b.kind; $("screen").dataset.kind = kind; $("content").replaceChildren(); }
    state = b; line.hear(b); pen.hear(b);
    if (document.activeElement !== $("heading")) $("heading").textContent = b.title || "";
    const story = kind === "morning" || kind === "compare" || kind === "print" || kind === "recap";
    $("speech").hidden = !story && !b.count; $("speech").classList.toggle("quiet", !story && (b.state !== "playing" || b.now < 0));      // its place stays, so nothing jumps when the talking stops
    $("ctrl").hidden = !story || !b.count || b.now < 0; $("pause").hidden = kind === "recap";
    $("pause").textContent = { playing: "Pause", ended: "Say it again" }[b.state] || "Continue";
    $("showall").hidden = kind !== "recap" || b.state === "ended" || !b.written;
    $("saidit").hidden = $("copyit").hidden = kind !== "recap" || !b.count;
    $("hint").hidden = kind !== "compare" && kind !== "print" && kind !== "recap"; $("hint").textContent = kind === "print" ? "Hold Ctrl + Alt to change it" : "Hold Ctrl + Alt to ask about it";
    $("keepit").hidden = kind !== "compare" || !b.count; $("keepit").disabled = b.saved; $("keepit").textContent = b.saved ? "Saved" : "Save";
    $("thinks").hidden = !b.asking; $("line").hidden = !!b.asking; $("asked").textContent = b.asking || "";
    if (b.rev !== rev || b.count !== steps.length) {
      const mine = ++asked, got = await (await fetch("board/" + b.id)).json();
      if (mine !== asked || got.id !== id) return;
      steps = got.steps; const changed = got.rev !== rev; rev = got.rev;
      if (changed) draw(got.data, first);
    }
    if (state.now !== told || first || steps[state.now] && steps[state.now].say !== written) { light(); caption(); } else light();
  }

  const tell = (what) => fetch("board/" + what, { method: "POST" });
  $("pause").onclick = () => tell(state.state === "playing" ? "pause" : "play");
  $("showall").onclick = () => tell("all");
  $("saidit").onclick = () => act("said");
  $("copyit").onclick = () => { act("copy"); $("copyit").textContent = "Copied"; setTimeout(() => { $("copyit").textContent = "Copy"; }, 1600); };
  $("keepit").onclick = () => tell("save");
  $("home").onclick = () => act("home");
  $("undo").onclick = () => act("undo");
  $("putaway").onclick = () => act("away");
  $("heading").onkeydown = (e) => { if (e.key === "Enter") { e.preventDefault(); $("heading").blur(); } };
  $("heading").onblur = () => { if (kind === "projects" && $("heading").textContent.trim() !== state.title) act("rename", { text: $("heading").textContent }); };
  return { news };
})();
