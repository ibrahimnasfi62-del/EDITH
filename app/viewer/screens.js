"use strict";
/* The everyday screens (vo_screens.py): your morning, two things compared, your projects and the boards you kept.
   What is on them comes as data; all words are put in as text, never as HTML. */
const screens = (() => {
  const $ = (id) => document.getElementById(id);
  let helpTab = 0, tuneOpen = false;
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
  const check = (done, text, go, sub) => h("button.check" + (done ? ".done" : ""), { onclick: go, role: "checkbox", "aria-checked": String(done) }, h("i", {}, icon("tick")), h("span", {}, text, sub ? h("small", {}, sub) : null));
  const loading = () => h("div.loading", { "aria-label": "Loading" }, h("i"), h("i"), h("i"));
  const none = (text) => h("p.none", {}, text);
  const words = (text) => text.split(" ").filter(Boolean).map((t) => h("span.w", {}, t + " "));

  /** Everything at once: what needs you on the left, your projects beside it, and one box to tell her the lot. */
  function tracking(d) {
    const row = (r) => r.id
      ? check(r.done, r.what, () => act("done", { id: r.id }), [r.project, r.when].filter(Boolean).join("  \u00b7  "))
      : h("button.check.go", { onclick: () => act("open", { id: r.pid }) }, h("span", {}, r.what, h("small", {}, `${r.project}  \u00b7  ${r.when}`)));
    const group = (name, rows) => rows.length ? h("div.group" + (name === "Late" ? ".late" : ""), {}, h("h3", {}, name, h("span", {}, String(rows.length))), h("div.checks", {}, rows.map(row))) : null;
    const t = d.track, calm = !t.late.length && !t.today.length && !t.week.length && !t.anytime.length;
    const big = entry("Tell me what you're working on and when it's due", "plan");
    big.maxLength = 3000;
    return h("div.tracking", {},
      h("section.due", {}, h("h2", {}, "What needs you"), h("div.scroll", {},
        calm ? none(d.projects.length ? "Nothing is late or due this week." : "Nothing yet.") : null,
        group("Late", t.late), group("Today", t.today), group("This week", t.week), group("Later", t.later.slice(0, 4)), group("Any time", t.anytime),
        d.quiet.length ? h("div.group", {}, h("h3", {}, "Gone quiet"), d.quiet.map((q) => h("button.check.go", { onclick: () => act("open", { id: q.id }) },
          h("span", {}, q.name, h("small", {}, `Nothing has happened for ${q.days} days`))))) : null)),
      h("div.mine", {},
        d.projects.length ? h("div.grid", {}, d.projects.map((p) => h("button.card", { onclick: () => act("open", { id: p.id }) },
          h("h2", {}, p.name), p.when ? h("em.when" + (p.when.endsWith("late") || p.when === "today" ? ".now" : ""), {}, p.when.endsWith("late") ? p.when : "Due " + p.when) : null,
          h("p", {}, p.next ? "Next: " + p.next : p.done ? "Everything is done" : "No next step yet"),
          p.left + p.done ? h("div.bar", {}, h("i", { style: `width:${100 * p.done / (p.left + p.done)}%` })) : null,
          h("small", {}, [p.left + p.done ? `${p.done} of ${p.left + p.done} done` : "", p.notes ? `${p.notes} note${p.notes > 1 ? "s" : ""}` : "", p.files ? `${p.files} file${p.files > 1 ? "s" : ""}` : ""].filter(Boolean).join("  \u00b7  ") || "Empty"))))
          : h("div.start", {}, h("b", {}, "What are you working on?"), h("p", {}, "Say it all at once, with any dates. For example:"),
              h("p.quiet", {}, "\u201cOrganize this: the robot arm is due Friday, I need to order bolts and print the grip. Math homework tomorrow.\u201d")),
        d.folders.length ? h("div.folders", {}, h("span", {}, "On your laptop"), d.folders.map((f) => h("button.small", { onclick: () => act("adopt", { n: f.n }), "aria-label": "Add " + f.name + " as a project" }, icon("plus"), f.name))) : null),
      h("div.foot", {}, big, entry("New project", "new"), d.away.length ? h("div.away", {}, h("span", {}, "Put away"), d.away.map((p) => h("button", { onclick: () => act("back", { id: p.id }), title: "Bring back" }, p.name))) : null));
  }
  /** How she would sort what you said. Nothing is saved until you press the button. */
  function sorting(plan, note) {
    if (!plan) return h("div.sorting", {}, loading(), none(note || "Sorting what you said into projects."));
    const task = (s) => h("li", {}, h("span", {}, s.text), s.when ? h("em.when", {}, s.when) : null);
    return h("div.sorting", {},
      h("div.grid", {}, plan.projects.map((p) => h("section", {}, h("h2", {}, p.name), p.when ? h("em.when", {}, "Due " + p.when) : null, h("ul", {}, p.steps.map(task)))),
        plan.todos.length ? h("section", {}, h("h2", {}, "To-dos"), h("ul", {}, plan.todos.map(task))) : null),
      h("div.row", {}, h("button.small.main", { onclick: () => act("planyes") }, "Add these"), h("button.small", { onclick: () => act("planno") }, "Cancel")));
  }

  // ---- the pages
  const PAGES = {
    morning(d) {
      const cal = d.calendar, sky = d.weather, mail = d.mail, todo = d.todo;
      const busy = (v, fill) => !v ? loading() : v.off ? none(v.off) : fill(v);
      // the top line says what is next; everything below is in the order you'd act on it
      const coming = cal && !cal.off ? cal.rows.find((r) => !r.past && r.at !== "All day") || cal.rows.find((r) => !r.past) : null;
      const head = !cal ? "Getting your day" : cal.off ? "Your day" : coming ? (coming.at === "All day" ? coming.what + ", all day" : `Next: ${coming.what} at ${coming.at}`)
        : cal.count ? "Nothing else on your calendar today" : "Your calendar is empty today";
      const many = (n, one, more) => n ? `${n} ${n === 1 ? one : more}` : "";
      const replies = mail && !mail.off ? mail.rows.filter((r) => r.tag === "reply") : [];
      const counts = [many(todo && todo.rows ? todo.rows.filter((r) => !r.done).length : 0, "to-do", "to-dos"),
        many(replies.length, "email to answer", "emails to answer")].filter(Boolean).join("  \u00b7  ");
      const top = h("div.top", {}, h("div.headline", {}, h("b", {}, head), h("small", {}, counts)),
        h("div.sky", { "data-part": "weather" }, busy(sky, (w) => [weather(w.label, 48), h("b", {}, w.temp + "\u00b0"), h("div", {}, h("p", {}, w.label), h("small", {}, `${w.title}  \u00b7  High ${w.hi}\u00b0, low ${w.lo}\u00b0`))])));
      const act_ = h("section.act", {}, h("h2", {}, "To do"), h("div.scroll", {},
        h("div.group", { "data-part": "todo" }, h("h3", {}, "Your list"), busy(todo, (t) => [h("div.checks", {}, t.rows.map((r) => check(r.done, r.what, () => act("tick", { id: r.id })))), !t.rows.length ? none("Nothing on your list.") : null]))),
        entry("Add something to do", "add"));
      const day = h("section.day", { "data-part": "calendar" }, h("h2", {}, "Schedule"), h("div.scroll.calendar", {}, busy(cal, (c) => c.rows.length
          ? h("ul", {}, c.rows.map((r) => h("li" + (r.past ? ".past" : r === coming ? ".next" : ""), {}, h("time", {}, r.at), h("span", {}, r.what), h("small", {}, r.long))),
            c.count > c.rows.length ? h("li.past", {}, h("time"), h("span", {}, `${c.count - c.rows.length} more`)) : null) : none("Nothing on today.")),
          todo && !todo.off ? todo.reminders.map((r) => h("p.reminder", {}, icon("bell"), h("span", {}, r.what), h("small", {}, r.when))) : null),
        sky && !sky.off ? h("div.hours", { "data-part": "weather" }, sky.hours.map(([t, deg, code]) => h("div", {}, h("span", {}, t.slice(0, 2).replace(/^0(?=\d)/, "") + ":00"), weather(codes(code), 32), h("b", {}, deg + "\u00b0")))) : null);
      const post = h("section.mail", { "data-part": "mail" }, h("h2", {}, "Email"), h("div.scroll", {}, busy(mail, (m) => m.rows.length
        ? h("ul", {}, [...replies, ...m.rows.filter((r) => r.tag !== "reply")].map((r) => h("li", {}, h("div", {}, h("b", {}, r.who), h("small", {}, r.when)), h("span", {}, r.note || r.sub), r.tag === "reply" ? h("em", {}, icon("reply"), "Needs a reply") : null)))
        : none(m.unread ? "Only newsletters and notifications." : "Your inbox is clear."))));
      return h("div.morning", {}, top, act_, day, post);
    },

    compare(d) {
      const n = d.items.length, best = (d.pick || {}).n || 0;
      return h("div.compare", { style: `--n:${n}` },
        h("div.all", {},
          h("div.heads", {}, h("span"), d.items.map((x, i) => h("div.item" + (best === i + 1 ? ".best" : ""), {},
            h("div.photo", {}, x.pic !== null && x.pic !== undefined ? h("img", { src: `pic/${id}/${x.pic}`, alt: x.name }) : h("span", {}, x.name[0] || "")), h("div", {}, h("h2", {}, x.name), h("p", {}, x.is))))),
          h("div.table", {}, d.rows.map((r) => h("div.cmp", { "data-part": r.id }, h("span", {}, r.name), r.v.map((v, i) => h("p" + (r.best === i + 1 ? ".wins" : ""), {}, r.best === i + 1 ? icon("tick") : null, h("span", {}, v))))),
            loading())),
        // the answer has its own column, so it is the first thing you find
        h("div.answer", {},
          d.pick ? h("div.pick", { "data-part": "pick" }, h("small", {}, best ? "I'd pick" : "My answer"), h("b", {}, best ? d.items[best - 1].name : "It depends"), h("p", {}, d.pick.why), h("p.quiet", {}, d.pick.else)) : null,
          d.sources.length ? h("div.sources", {}, h("span", {}, "From"), d.sources.map((s, i) => h("button", { onclick: () => act("source", { n: i }), title: s.title }, s.site))) : null));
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
      if (d.view === "plan") return sorting(d.plan, d.note);
      if (d.view === "all") return tracking(d);
      const file = (f, buttons) => h("li" + (f.gone ? ".gone" : ""), {}, h("i.ext", {}, f.ext || "FILE"), h("div", {}, h("span", {}, f.name), h("small", {}, f.gone ? "Not there any more" : f.where)), buttons);
      const x = (what, label) => h("button.x", { onclick: () => act("remove", what), "aria-label": "Remove " + label }, icon("close"));
      const left = d.next.filter((s) => !s.done).length, done = d.next.length - left, first = d.next.find((s) => !s.done);
      return h("div.project", {},
        h("div.top", {}, h("div.headline", {}, h("small", {}, [first ? "Next" : d.next.length ? "All done" : "Not started", d.when ? (d.when.endsWith("late") ? d.when : "Due " + d.when) : ""].filter(Boolean).join("  \u00b7  ")), h("b", {}, first ? first.text : d.next.length ? "Every step is ticked off." : "What has to happen first?")),
          d.next.length ? h("div.progress", {}, h("small", {}, `${done} of ${d.next.length} done`), h("div.bar", {}, h("i", { style: `width:${100 * done / d.next.length}%` }))) : null),
        h("section.steps", {}, h("h2", {}, "Steps"), h("div.checks", {}, d.next.map((s) => h("div.of", {}, check(s.done, s.text, () => act("tick", { id: s.id }), s.done ? "" : s.when), x({ id: s.id }, s.text)))), entry("Add a step", "step")),
        h("div.side", {},
          h("section.files", {}, h("h2", {}, "Files and models"), d.folder ? h("button.small", { onclick: () => act("openfolder") }, "Open the " + d.folder + " folder") : null, h("ul", {}, d.files.map((f) => file(f, [
            f.d3 && !f.gone ? h("button.small", { onclick: () => act("view3d", { n: f.n }) }, "3D") : null, !f.gone ? h("button.small", { onclick: () => act("openfile", { n: f.n }) }, "Open") : null, x({ n: f.n }, f.name)]))),
            !d.files.length && !d.found ? none("Find a file by its name below.") : null,
            d.found ? h("ul.found", {}, d.found.length ? d.found.map((f) => file(f, h("button.small.main", { onclick: () => act("add", { n: f.n }) }, "Add"))) : h("li", {}, none("No file with that name."))) : null,
            entry("Find a file to add", "find")),
          h("section.notes", {}, h("h2", {}, "Notes"), h("ul", {}, d.notes.map((s) => h("li.of", {}, h("div", {}, h("span", {}, s.text), h("small", {}, s.when)), x({ id: s.id }, "note")))), !d.notes.length ? none("Ideas, sizes, links, anything.") : null, entry("Add a note", "note"))));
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
      // read top to bottom: what it's made of, how it should come out, anything finer, then what you get and Print
      const summary = [`${want.density}% filled`, `${want.walls} walls`, want.support ? "with support" : "no support", want.scale === 100 ? "" : `${want.scale}% size`].filter(Boolean).join(", ");
      const choose = () => h("div.choose", {},
        h("section", {}, h("h3", {}, "Material"), h("div.chips", {}, d.chips.map((c) => pick(c, c === d.material, () => c !== d.material && set({ material: c }))))),
        h("section", {}, h("h3", {}, "Quality"), h("div.seg", { role: "group", "aria-label": "Quality" }, [["fine", "Fine"], ["normal", "Normal"], ["fast", "Fast"]].map(([k, t]) =>
            h("button" + (k === want.quality ? ".on" : ""), { onclick: () => k !== want.quality && set({ quality: k }), "aria-pressed": String(k === want.quality) }, t))),
          h("button.switch", { onclick: () => set({ strong: !want.strong }), role: "switch", "aria-checked": String(!!want.strong) }, h("span", {}, h("b", {}, "Extra strong"), h("small", {}, "More walls and filling")), h("i"))),
        h("details.tune", { open: tuneOpen ? "" : null, ontoggle: (e) => { tuneOpen = e.target.open; } }, h("summary", {}, h("b", {}, "Fine-tune"), h("small", {}, summary)),
          h("div.step", {}, h("span", {}, "Infill"), menu),
          step("Filled", want.density, "%", { density: near(false) }, { density: near(true) }),
          step("Walls", want.walls, "", { walls: Math.max(1, want.walls - 1) }, { walls: want.walls + 1 }),
          step("Size", want.scale, "%", size(-10), size(10)),
          h("div.step", {}, h("span", {}, "Support"), h("button.wide", { onclick: () => set({ support: !want.support }), "aria-pressed": String(!!want.support) }, want.support ? "Where needed" : "None"))));
      return h("div.print", {},
        h("div.see", {}, printView.show(id, w && !busy ? d.round * 10 + d.sel : 0, d.plate, d.peek, d), over),
        d.ways.length > 1 ? h("div.lay", {}, h("h3", {}, "How it sits on the plate"), h("ul.ways", { "aria-label": "Ways to lay it" }, d.ways.map((x) => h("li", {}, h("button.way" + (x.n === d.sel && !busy ? ".on" : ""), { onclick: () => act("way", { n: x.n }), "aria-pressed": String(x.n === d.sel), disabled: x.time ? null : "", title: x.bad || x.size + (x.support ? ", needs support" : ", no support") },
          h("b", {}, x.name, x.n === d.best ? h("em", {}, "Best") : null), h("small", {}, x.bad ? "Doesn't work" : x.time ? [x.support ? h("i.needs") : null, `${x.time}  \u00b7  ${Math.round(x.grams)} g`] : "Comparing"),
          d.strength && d.strength.ways && x.time ? h("small.holds" + (d.strength.ways[x.n] >= d.strength.need * 0.99 ? ".yes" : ""), {}, `Holds ${d.strength.ways[x.n] >= 10 ? Math.floor(d.strength.ways[x.n]) : d.strength.ways[x.n].toFixed(1)} kg`) : null))))) : null,
        d.material ? h("div.setup", {}, choose(),
          h("div.result", {},
            h("div.sums", {}, h("b", {}, w && !busy ? w.time : "\u2026"), h("span", {}, w && !busy ? `${w.grams} g of ${d.material}` : d.material)),
            h("small", {}, d.facts),
            h("button.main.go", { onclick: () => act("print"), disabled: w && !busy && !d.sent ? null : "" }, "Print"))) : null);
    },

    boards(d) {
      if (!d.boards.length) return h("div.gallery", {}, none("Press Save on a whiteboard or a comparison and it will be here."));
      return h("div.gallery", {}, h("div.grid.boards", {}, d.boards.map((b) => h("div.of", {}, h("button.card", { onclick: () => act("open", { id: b.id }) },
        h("div.thumb", {}, b.kind === "compare" ? h("div.duo", {}, b.pics.length ? b.pics.map((n) => h("img", { src: `pic/${id}/${n}`, alt: "" })) : b.names.map((n) => h("b", {}, n))) : board.thumb(b.steps)),
        h("h2", {}, b.title), h("small", {}, (b.kind === "compare" ? "Comparison" : "Whiteboard") + "  ·  " + b.when)),
        h("button.x", { onclick: () => act("remove", { id: b.id }), "aria-label": "Remove " + b.title }, icon("close"))))));
    },

    help(d) {
      const tabs = h("div.tabs", { role: "group", "aria-label": "Kind of thing" }), items = h("div.items");
      const show = (n) => {
        helpTab = n;
        tabs.replaceChildren(...d.groups.map((g, i) => h("button.small" + (i === n ? ".main" : ""), { onclick: () => show(i), "aria-pressed": String(i === n) }, g.title)));
        items.replaceChildren(...d.groups[n].items.map((i) => h("div.item", {}, h("div", {}, h("b", {}, "\u201c" + i.say + "\u201d"), h("small", {}, i.what)),
          i.run ? h("button.small", { onclick: () => act("try", { say: i.say }), "aria-label": "Try: " + i.say }, "Try") : null)));
      };
      show(Math.min(helpTab, d.groups.length - 1));
      return h("div.help", {}, tabs, items);
    },

    robot(d) {
      const pick = (list, on, verb, label) => h("div.opts", { role: "group", "aria-label": label }, list.map((x) =>
        h("button.small" + (x.key === on ? ".main" : ""), { onclick: () => act(verb, { key: x.key }), "aria-pressed": String(x.key === on) }, x.name)));
      const slide = (i) => {
        const shown = h("output", {}, i.value + (i.unit ? " " + i.unit : "")), bar = h("input", { type: "range", min: i.min, max: i.max, step: i.step, value: i.value, "aria-label": i.label, id: "set-" + i.key });
        bar.value = i.value;
        bar.oninput = () => { shown.textContent = bar.value + (i.unit ? " " + i.unit : ""); };
        bar.onchange = () => act("set", { key: i.key, value: bar.value });
        return h("label", {}, h("span", {}, i.label), shown, bar);
      };
      return h("div.robot", {},
        h("section.set", {}, pick(d.modes, d.mode, "mode", "What to work out"), h("h2", {}, "Motor"), pick(d.motors, d.motor, "motor", "Motor"), h("div.slides", {}, d.inputs.map(slide))),
        h("section.got", {}, h("p.verdict." + d.grade, { role: "status" }, d.verdict),
          h("div.numbers", {}, d.results.map((r) => h("div", {}, h("small", {}, r.label), h("b", {}, r.value, h("i", {}, r.unit)), h("small", {}, r.note)))),
          h("p.quiet", {}, "Estimates from the motors' rated figures at 12 V, with 85% efficiency. Check with a real test before you build.")));
    },

    quiz(d) {
      if (d.state === "writing") return h("div.quiz", {}, h("section", {}, h("h2", {}, "Writing your quiz on " + d.title), loading()));
      if (d.state === "off") return h("div.quiz", {}, h("section", {}, none(d.note), entry("Quiz me on\u2026", "new")));
      if (d.state === "ask") return h("div.quiz", {}, h("section", {}, h("h2", {}, "What should I quiz you on?"), h("p.quiet", {}, "Type a topic, or drop a file on the bar and say \u201cquiz me on this\u201d."), entry("Gear ratios, photosynthesis, World War 1\u2026", "new")));
      if (d.state === "end") return h("div.quiz", {}, h("section.end", {}, h("b.score", {}, d.score + " / " + d.total),
        h("p", {}, d.score === d.total ? "All correct." : "Look again at these:"), h("ul", {}, d.missed.map((q) => h("li", {}, q))),
        h("div.row", {}, d.missed.length ? h("button.small.main", { onclick: () => act("missed") }, "Retry the ones I missed") : null, h("button.small", { onclick: () => act("again") }, "Start over")),
        entry("Another quiz on\u2026", "new")));
      const c = d.card, done = c.picked !== null && c.picked !== undefined;
      return h("div.quiz", {}, h("section", {}, h("div.row.top", {}, h("small", {}, "Question " + d.at + " of " + d.total), h("small", {}, d.score + " right")), h("h2", {}, c.q),
        h("div.choices", {}, c.choices.map((t, i) => h("button.choice" + (done && i === c.answer ? ".right" : done && i === c.picked ? ".wrong" : ""), { onclick: () => act("pick", { i }), "aria-disabled": String(done) },
          h("i", {}, "ABCD"[i]), h("span", {}, t), done && i === c.answer ? icon("tick") : done && i === c.picked ? icon("close") : null))),
        done ? h("div.why", { role: "status" }, h("p", {}, (c.picked === c.answer ? "Right. " : "Not quite. ") + c.why), h("button.small.main", { onclick: () => act("next") }, d.at === d.total ? "See my score" : "Next")) : null));
    },
  };
  const codes = (c) => c === 0 ? "Clear" : c === 1 ? "Mostly clear" : c === 2 ? "Partly cloudy" : c === 3 ? "Overcast" : c < 50 ? "Fog" : c < 60 ? "Drizzle" : c === 65 ? "Heavy rain" : c < 70 ? "Rain" : c === 75 ? "Heavy snow" : c < 80 ? "Snow" : c < 82 ? "Showers" : c < 90 ? "Heavy rain" : "Thunderstorm";

  /** A recap is written as large as its cards allow. */
  function fit() {
    const cards = $("content").querySelector(".cards");
    if (!cards) return;
    for (const size of [20, 14]) {
      cards.style.setProperty("--size", size + "px");
      if ([...cards.querySelectorAll("ul")].every((u) => u.scrollHeight <= u.clientHeight + 1) && cards.scrollHeight <= cards.clientHeight + 1) break;
    }
  }
  addEventListener("resize", fit);

  function draw(d, first) {
    const old = $("content"), typing = document.activeElement && document.activeElement.classList.contains("entry") ? document.activeElement : null;
    const seen = {};
    for (const el of old.querySelectorAll("ul, .checks, .table, .grid, .choose, .scroll")) seen[el.className + el.parentElement.className] = el.scrollTop;
    const fresh = PAGES[kind](d);
    old.replaceChildren(fresh);
    old.classList.toggle("fresh", first);
    for (const el of fresh.querySelectorAll("ul, .checks, .table, .grid, .choose, .scroll")) el.scrollTop = seen[el.className + el.parentElement.className] || 0;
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
    const story = ["morning", "compare", "print", "recap", "help", "robot", "quiz"].includes(kind);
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
