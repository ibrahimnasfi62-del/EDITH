/* The control app: Home, History, Dictation, Memory & lists, Apps, Settings. Talks only to its own local server. */
(function () {
  "use strict";
  var TOKEN = (document.querySelector('meta[name="vn-token"]') || {}).content || "";
  var NS = "http://www.w3.org/2000/svg";

  // ---------------------------------------------------------------- icons
  var ICONS = {
    home: ["M15 18.9979V13.998C15 12.3412 13.6569 10.998 12 10.998C10.3431 10.998 9 12.3412 9 13.998V18.9979M15 18.9979C16.9767 18.9964 18.0128 18.9713 18.816 18.5621C19.5686 18.1786 20.1805 17.5666 20.564 16.814C21 15.9584 21 14.8382 21 12.5978V11.6613C21 10.0161 21 9.19354 20.7087 8.4521C20.4172 7.71066 19.8051 7.1524 18.581 6.0359L16.581 4.2118C14.3755 2.2 13.2727 1.19418 12 1.19418C10.7273 1.19418 9.6245 2.2 7.419 4.2118L5.419 6.0359C4.1949 7.1524 3.5828 7.71066 3.2913 8.4521C3 9.19354 3 10.0161 3 11.6613V12.5978C3 14.8382 3 15.9584 3.436 16.814C3.8195 17.5666 4.4314 18.1786 5.184 18.5621C5.9872 18.9713 7.0233 18.9964 9 18.9979M15 18.9979H9"],
    history: ["M3 5V9H7", "M3.51172 15C4.74723 18.4956 8.08094 21 11.9996 21C16.9702 21 20.9996 16.9706 20.9996 12C20.9996 7.02944 16.9702 3 11.9996 3C8.27045 3 5.07102 5.26806 3.70551 8.5", "M12 8V12L15 15"],
    mic: ["M12.0009 19C15.0764 19 17.7195 17.1489 18.8769 14.5M12.0009 19C8.92546 19 6.28233 17.1489 5.125 14.5M12.0009 19V21.25M12.0009 15.75C9.65372 15.75 7.75093 13.8472 7.75093 11.5V7C7.75093 4.65279 9.65372 2.75 12.0009 2.75C14.3481 2.75 16.2509 4.65279 16.2509 7V11.5C16.2509 13.8472 14.3481 15.75 12.0009 15.75Z"],
    sparkle: ["M19.25 13C14.1955 13.4375 11.4375 16.1955 11 21.25C10.544 16.1169 7.80041 13.5721 2.75 13C7.88024 12.4083 10.4083 9.88024 11 4.75C11.5721 9.80041 14.1169 12.544 19.25 13Z"],
    list: ["M9 6h12", "M9 12h12", "M9 18h12", "M4 6h.01", "M4 12h.01", "M4 18h.01"],
    blocks: ["M10 22V7a1 1 0 0 0-1-1H4a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-5a1 1 0 0 0-1-1H2", "M14 2h6a1 1 0 0 1 1 1v5a1 1 0 0 1-1 1h-6a1 1 0 0 1-1-1V3a1 1 0 0 1 1-1z"],
    settings: ["M4 7h10", "M18 7h2", "M16 9a2 2 0 1 0 0-4 2 2 0 0 0 0 4z", "M4 17h2", "M10 17h10", "M8 19a2 2 0 1 0 0-4 2 2 0 0 0 0 4z"],
    search: ["m21 21-4.34-4.34", "M11 19a8 8 0 1 0 0-16 8 8 0 0 0 0 16z"],
    copy: ["M8 8h11a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2V10a2 2 0 0 1 2-2z", "M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2"],
    trash: ["M3 6h18", "M19 6v14c0 1-1 2-2 2H7c-1 0-2-1-2-2V6", "M8 6V4c0-1 1-2 2-2h4c1 0 2 1 2 2v2", "M10 11v6", "M14 11v6"],
    check: ["M20 6 9 17l-5-5"],
    x: ["M18 6 6 18", "m6 6 12 12"],
    lock: ["M5 11h14a2 2 0 0 1 2 2v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-7a2 2 0 0 1 2-2z", "M7 11V7a5 5 0 0 1 10 0v4"]
  };
  function icon(name, size, sw) {
    var s = document.createElementNS(NS, "svg");
    s.setAttribute("viewBox", "0 0 24 24"); s.setAttribute("fill", "none");
    s.setAttribute("stroke", "currentColor"); s.setAttribute("stroke-width", String(sw || 2));
    s.setAttribute("stroke-linecap", "round"); s.setAttribute("stroke-linejoin", "round");
    s.setAttribute("width", String(size || 20)); s.setAttribute("height", String(size || 20));
    s.setAttribute("aria-hidden", "true"); s.setAttribute("class", "ico");
    (ICONS[name] || []).forEach(function (d) {
      var p = document.createElementNS(NS, "path"); p.setAttribute("d", d); s.appendChild(p);
    });
    return s;
  }

  // ---------------------------------------------------------------- helpers
  function h(tag, attrs) {
    var e = document.createElement(tag);
    if (attrs) Object.keys(attrs).forEach(function (k) {
      var v = attrs[k];
      if (v == null || v === false) return;
      if (k === "class") e.className = v;
      else if (k === "text") e.textContent = v;
      else if (k.slice(0, 2) === "on") e.addEventListener(k.slice(2), v);
      else e.setAttribute(k, v);
    });
    for (var i = 2; i < arguments.length; i++) add(e, arguments[i]);
    return e;
  }
  function add(e, c) {
    if (c == null || c === false) return;
    if (Array.isArray(c)) c.forEach(function (x) { add(e, x); });
    else e.appendChild(typeof c === "string" ? document.createTextNode(c) : c);
  }
  function api(path, opts) {
    opts = opts || {};
    opts.headers = Object.assign({ "X-VoiceNotch-Token": TOKEN, "Content-Type": "application/json" }, opts.headers || {});
    return fetch(path, opts).then(function (r) { if (!r.ok) throw new Error(String(r.status)); return r.json(); });
  }
  function post(path, body) { return api(path, { method: "POST", body: JSON.stringify(body) }); }
  function toast(msg) {
    var t = document.getElementById("toast"); t.textContent = msg; t.classList.add("show");
    clearTimeout(toast._t); toast._t = setTimeout(function () { t.classList.remove("show"); }, 1800);
  }
  function orb(size) { var o = h("span", { class: "orb" }); o.style.width = o.style.height = size + "px"; return o; }
  function keyChips(labels) {
    var w = h("span", { class: "keys" });
    (labels || []).forEach(function (l, i) {
      if (i) w.appendChild(h("span", { class: "plus", text: "+" }));
      w.appendChild(h("kbd", { class: "key", text: l }));
    });
    return w;
  }
  function when(iso) {
    var d = new Date(iso), now = new Date(), s = Math.floor((now - d) / 1000);
    var m = Math.floor(s / 60), hr = Math.floor(m / 60), dy = Math.floor(hr / 24);
    if (s < 10) return "just now";
    if (s < 60) return s + "s ago";
    if (m < 60) return m + "m ago";
    if (hr < 24) return hr + "h ago";
    if (dy === 1) return "yesterday";
    if (dy < 7) return dy + "d ago";
    return d.toLocaleString("en-US", { month: "short", day: "numeric", hour: "numeric", minute: "2-digit", hour12: true });
  }
  function greeting() {
    var hr = new Date().getHours();
    return hr < 5 ? "Good evening" : hr < 12 ? "Good morning" : hr < 18 ? "Good afternoon" : "Good evening";
  }
  function title(text, sub) {
    return h("div", { class: "page-head" }, h("h1", { class: "title", text: text }), sub ? h("p", { text: sub }) : null);
  }
  function panel(name, sub) {
    var card = h("section", { class: "card p5 block" }, h("h3", { text: name }), sub ? h("p", { class: "muted", text: sub }) : null);
    for (var i = 2; i < arguments.length; i++) add(card, arguments[i]);
    return card;
  }
  function row(name, desc, control) {
    return h("div", { class: "set-row" }, h("div", null, h("div", { class: "t", text: name }), desc ? h("div", { class: "d", text: desc }) : null), control);
  }
  function toggle(on, label, onclick) {
    return h("button", { class: "switch" + (on ? " on" : ""), role: "switch", "aria-label": label, "aria-checked": on ? "true" : "false", onclick: onclick });
  }
  function choice(label, value, options, onpick) {
    return h("div", { class: "seg2", role: "radiogroup", "aria-label": label }, options.map(function (o) {
      return h("button", { class: value === o[0] ? "on" : "", role: "radio", "aria-checked": value === o[0] ? "true" : "false", onclick: function () { onpick(o[0]); } }, o[1]);
    }));
  }

  // ---------------------------------------------------------------- state
  var S = {
    page: "home", entries: [], sig: "", loaded: false, settings: { dictationEnabled: true, theme: "auto", speechLanguage: "en", speechModel: "small" },
    engine: { brain: "claude", brainChoice: "auto", search: "basic", speechModels: ["small"] }, ready: false, languages: [], navSeq: null, stamp: "",
    q: "", kind: "all", expanded: {}, confirmId: null, confirmTimer: null, copied: {}
  };
  var PAGES = ["home", "history", "dictation", "memory", "apps", "settings"];
  function pageName(p) { p = p === "agent" ? "memory" : p === "insights" ? "home" : p; return PAGES.indexOf(p) >= 0 ? p : "home"; }

  // ---------------------------------------------------------------- theme
  var mq = window.matchMedia ? window.matchMedia("(prefers-color-scheme: dark)") : null;
  function applyTheme() {
    var t = S.settings.theme, dark = t === "dark" || (t === "auto" && mq && mq.matches);
    document.documentElement.classList.toggle("dark", !!dark);
    document.documentElement.classList.toggle("light", !dark);
  }
  if (mq && mq.addEventListener) mq.addEventListener("change", applyTheme);

  // ---------------------------------------------------------------- shell
  var NAV = [["home", "Home", "home"], ["history", "History", "history"], ["dictation", "Dictation", "mic"], ["memory", "Memory & lists", "list"], ["apps", "Apps", "blocks"]];
  function navButton(n) {
    return h("button", { class: "nav-item", "data-page": n[0], onclick: function () { go(n[0]); } }, icon(n[2], 20), h("span", { text: n[1] }));
  }
  function buildShell() {
    var brandOrb = document.querySelector(".brand-orb");
    if (brandOrb) brandOrb.className = "brand-orb orb";
    var nav = document.getElementById("nav"); nav.textContent = "";
    NAV.forEach(function (n) { nav.appendChild(navButton(n)); });
    var bottom = document.getElementById("nav-bottom"); bottom.textContent = "";
    bottom.appendChild(navButton(["settings", "Settings", "settings"]));
  }
  function go(page) { var p = String(page).split("/"); S.page = pageName(p[0]); S.openApp = p[1] || null; location.hash = "#/" + S.page + (p[1] ? "/" + p[1] : ""); render(); }
  function render(keepScroll) {
    [].forEach.call(document.querySelectorAll(".nav-item"), function (b) {
      var on = b.getAttribute("data-page") === S.page;
      b.classList.toggle("active", on);
      if (on) b.setAttribute("aria-current", "page"); else b.removeAttribute("aria-current");
    });
    var root = document.getElementById("page"), main = document.getElementById("main"), at = main.scrollTop; root.textContent = "";
    ({ home: pageHome, history: pageHistory, dictation: pageDictation, memory: pageMemory, apps: pageApps, settings: pageSettings }[S.page])(root);
    main.scrollTop = keepScroll ? at : 0;
  }

  // ---------------------------------------------------------------- settings shared by Home and Settings
  function save(patch) {
    Object.assign(S.settings, patch);
    if (patch.brain) S.engine.brainChoice = patch.brain;
    applyTheme(); render(true);
    post("/api/settings", patch).then(function () { toast("Saved"); return pull(); })
      .then(function () { render(true); }).catch(function () { toast("Could not save"); });
  }
  function lang() { return S.languages.filter(function (l) { return l.code === S.settings.speechLanguage; })[0]; }
  function languageSelect() {
    var sel = h("select", { class: "field", "aria-label": "Speaking language", onchange: function (e) { save({ speechLanguage: e.target.value }); } });
    S.languages.forEach(function (l) {
      var o = h("option", { value: l.code, text: l.own && l.own !== l.name ? l.name + " (" + l.own + ")" : l.name });
      if (l.code === S.settings.speechLanguage) o.selected = true;
      sel.appendChild(o);
    });
    return sel;
  }
  function languageNote() {
    var l = lang(); if (!l) return "";
    if (l.code === "en") return "The language you talk to EDITH in.";
    if (l.code === "auto") return "EDITH works out the language each time. Short sentences can be guessed wrong, so pick one if you mostly use one.";
    return "Answers come back in " + l.name + (l.voice ? " and are read aloud." : ". There is no " + l.name + " voice, so they appear as text only.");
  }

  // ---------------------------------------------------------------- home
  var TRY = ["What's the weather?", "Set a timer for 10 minutes", "Remind me to call Sam at 5 pm", "Add order servos to my to-do list",
    "What colours is a 4.7k resistor?", "What tap drill for M8?", "Convert 10 kg cm to newton meters", "What time is it in Tokyo?",
    "Take a note: print the bracket", "Fix the grammar of what I copied", "Explain this (with text highlighted)", "That didn't work"];
  var SEARCH_NAMES = { tavily: "Tavily", serper: "Serper (Google)", brave: "Brave", basic: "Basic (no search key)", none: "Off (local only)" };
  function pageHome(root) {
    root.appendChild(h("div", { class: "greet" }, orb(30), h("h1", { text: greeting() })));
    root.appendChild(h("div", { class: "grid2" },
      h("div", { class: "card p4 mode-card" }, h("h4", null, icon("sparkle", 20), "Ask"),
        h("div", { class: "hold" }, "Hold", keyChips(["alt", "control"]), "and speak"),
        h("p", { class: "desc", text: "The answer appears on the bar." })),
      h("div", { class: "card p4 mode-card" }, h("h4", null, icon("mic", 20), "Dictate"),
        h("div", { class: "hold" }, "Hold", keyChips(["control", "shift"]), "in a text box"),
        h("p", { class: "desc" }, h("span", { class: "status-dot" + (S.settings.dictationEnabled ? "" : " off") }),
          S.settings.dictationEnabled ? "What you say is typed for you." : "Dictation is switched off."))));
    var stats = h("div");
    root.appendChild(stats);
    api("/api/insights").then(function (s) {
      if (!s.words && !s.asked) return;
      var hour = s.peakHour === null ? "-" : new Date(2000, 0, 1, s.peakHour).toLocaleTimeString([], { hour: "numeric" });
      var num = function (v, label) { return h("div", { class: "stat" }, h("b", { text: String(v) }), h("span", { text: label })); };
      stats.appendChild(panel("Your numbers", "Counted from the history saved on this PC.",
        h("div", { class: "stats" }, num(s.words, "words dictated"), num(s.wpm || "-", "words a minute"), num(s.minutesSaved, "minutes saved"),
          num(s.asked, "questions asked"), num(s.streak, "days in a row"), num(hour, "busiest hour")),
        s.apps.map(function (a) { return line(a[0], a[1] + " words"); })));
    }).catch(function () {});
    var engine = S.engine;
    var card = panel("Right now", null,
      row("Speaking language", languageNote(), languageSelect()),
      row("Answers come from", null, h("span", { class: "value", text: engine.brain === "claude" ? "Claude" : "The AI on this PC" })),
      row("Web search", null, h("span", { class: "value", text: SEARCH_NAMES[engine.search] || engine.search })),
      row("Speech recognition", null, h("span", { class: "value" }, h("span", { class: "status-dot" + (S.ready ? "" : " off") }),
        S.ready ? (S.device === "cuda" ? "Ready, on the graphics card" : "Ready, on the processor") : "Starting")));
    root.appendChild(card);
    root.appendChild(panel("Try saying", null, h("div", { class: "chips" }, TRY.map(function (t) { return h("span", { class: "chip", text: "\u201c" + t + "\u201d" }); }))));
  }

  // ---------------------------------------------------------------- history
  var H = {};
  function parts(e) {                          // an answered question is stored as "question  ->  answer"
    var t = e.text || "", i = t.indexOf("  ->  ");
    return i < 0 ? { q: "", a: t } : { q: t.slice(0, i), a: t.slice(i + 6) };
  }
  function filtered() {
    var q = S.q.trim().toLowerCase();
    return S.entries.filter(function (e) {
      var asked = !!parts(e).q;
      if (S.kind !== "all" && asked !== (S.kind === "asked")) return false;
      return !q || (e.text || "").toLowerCase().indexOf(q) >= 0 || (e.app || "").toLowerCase().indexOf(q) >= 0;
    });
  }
  function pageHistory(root) {
    root.appendChild(title("History", "What you asked and dictated."));
    root.appendChild(problemsPanel());
    var local = S.engine.brain !== "claude";
    root.appendChild(h("div", { class: "note" }, icon("lock", 16),
      h("span", { text: "This list is saved on this PC. " + (local ? "Your questions are answered here too." : "Questions you ask are also sent to Claude so it can answer them.") })));
    H.input = h("input", { type: "text", placeholder: "Search", value: S.q, "aria-label": "Search history", oninput: function (e) { S.q = e.target.value; renderEntries(); } });
    H.kind = h("div");
    H.list = h("div", { class: "entries" });
    root.appendChild(h("div", { class: "toolbar" }, h("div", { class: "search" }, icon("search", 16), H.input), H.kind));
    root.appendChild(H.list);
    renderKind(); renderEntries();
  }
  function renderKind() {
    H.kind.textContent = "";
    H.kind.appendChild(choice("Show", S.kind, [["all", "All"], ["asked", "Questions"], ["dictated", "Dictations"]], function (k) { S.kind = k; renderKind(); renderEntries(); }));
  }
  function renderEntries() {
    if (!H.list || S.page !== "history") return;
    var list = filtered();
    H.list.textContent = "";
    if (!list.length) {
      H.list.appendChild(h("div", { class: "empty", text: !S.loaded ? "Loading..." : S.entries.length ? "Nothing matches." : "Nothing yet. Hold Alt + Control and ask something." }));
      return;
    }
    list.forEach(function (e) {
      var p = parts(e);
      var body = h("p", { class: S.expanded[e.id] ? "" : "clamp", dir: "auto", text: p.a });
      var more = h("button", { class: "more hidden", onclick: function () { S.expanded[e.id] = !S.expanded[e.id]; renderEntries(); } }, S.expanded[e.id] ? "Show less" : "Show more");
      var armed = S.confirmId === e.id;
      H.list.appendChild(h("article", { class: "card entry", "data-id": e.id },
        h("div", { class: "entry-head" },
          h("span", { class: "entry-kind" }, icon(p.q ? "sparkle" : "mic", 14), p.q ? "Question" : "Dictated" + (e.app && e.app !== "Unknown app" ? " in " + e.app : "")),
          h("div", { class: "entry-tools" },
            h("span", { class: "time", title: new Date(e.time).toLocaleString(), text: when(e.time) }),
            h("button", { class: "btn icon", title: "Copy", "aria-label": "Copy", onclick: function () { doCopy(e); } }, icon(S.copied[e.id] ? "check" : "copy", 14)),
            h("button", { class: "btn icon" + (armed ? " danger-armed" : ""), title: armed ? "Click again to delete" : "Delete", "aria-label": armed ? "Click again to delete" : "Delete", onclick: function () { doDelete(e); } }, icon(armed ? "check" : "trash", 14)))),
        p.q ? h("h4", { dir: "auto", text: p.q }) : null, body, more));
      requestAnimationFrame(function () {
        if (S.expanded[e.id] || body.scrollHeight > body.clientHeight + 1) more.classList.remove("hidden");
      });
    });
  }
  function doCopy(e) {
    var p = parts(e), text = p.q ? p.q + "\n\n" + p.a : p.a;
    var done = function () { S.copied[e.id] = true; renderEntries(); setTimeout(function () { delete S.copied[e.id]; renderEntries(); }, 1600); };
    navigator.clipboard.writeText(text).then(done, function () { toast("Copy failed"); });
  }
  function doDelete(e) {
    if (S.confirmId !== e.id) {
      S.confirmId = e.id; clearTimeout(S.confirmTimer);
      S.confirmTimer = setTimeout(function () { S.confirmId = null; renderEntries(); }, 3000);
      renderEntries(); return;
    }
    S.confirmId = null;
    api("/api/history/" + encodeURIComponent(e.id), { method: "DELETE" }).then(function () {
      S.entries = S.entries.filter(function (x) { return x.id !== e.id; }); S.sig = sig(S.entries);
      renderEntries(); toast("Deleted");
    }).catch(function () { toast("Could not delete"); });
  }

  // ---------------------------------------------------------------- dictation, and memory & lists
  function addRow(placeholders, onAdd) {
    var inputs = placeholders.map(function (p) { return h("input", { class: "conn-in", placeholder: p, "aria-label": p, autocomplete: "off", spellcheck: "false", dir: "auto" }); });
    var send = function () { var v = inputs.map(function (i) { return i.value.trim(); }); if (v.every(Boolean)) onAdd(v); };
    inputs.forEach(function (i) { i.addEventListener("keydown", function (e) { if (e.key === "Enter") send(); }); });
    return h("div", { class: "add-row" }, inputs, h("button", { class: "btn primary", onclick: send }, "Add"));
  }
  function line(text, extra, onRemove, label) {
    return h("div", { class: "row-line" }, h("span", { class: "b", dir: "auto", text: text }),
      h("span", { class: "end" }, extra ? h("span", { class: "a", text: extra }) : null,
        onRemove ? h("button", { class: "x", "aria-label": label || "Remove", title: label || "Remove", onclick: onRemove }, "\u00d7") : null));
  }
  function empty(text) { return h("p", { class: "muted none", text: text }); }
  function loadInto(root, paths, draw) {
    var holder = h("div");
    root.appendChild(holder);
    var main = document.getElementById("main");
    function load() {
      return Promise.all(paths.map(function (p) { return api(p); })).then(function (data) {
        var at = main.scrollTop; holder.textContent = ""; draw.apply(null, [holder, load].concat(data)); main.scrollTop = at;
      }).catch(function () { holder.textContent = ""; holder.appendChild(empty("Could not load.")); });
    }
    load();
  }
  function without(list, i) { var d = list.slice(); d.splice(i, 1); return d; }

  function pageDictation(root) {
    root.appendChild(title("Dictation", "Hold Control + Shift in any text box and what you say is typed there."));
    loadInto(root, ["/api/profile"], function (box, load, P) {
      var saveP = function (patch) { post("/api/profile", patch).then(load); };
      var on = S.settings.dictationEnabled, clean = P.polish !== "none";
      box.appendChild(panel("Typing", null,
        row("Dictation", "Off means Control + Shift does nothing.", toggle(on, "Dictation", function () { save({ dictationEnabled: !on }); }))));
      box.appendChild(panel("Polishing", "How much EDITH cleans up what you dictate.",
        row("Level", P.polish === "polished" ? "Also removes false starts and fixes grammar. Takes a few seconds longer, and uses the AI that answers you." : null,
          choice("Polishing", P.polish, [["none", "None"], ["light", "Light"], ["polished", "Polished"]], function (v) { saveP({ polish: v }); }))));
      var styles = P.styles || {};
      box.appendChild(panel("Writing style", clean ? "Chosen by where you are dictating." : "Polishing is set to None, so styles aren't applied.",
        [["email", "Email"], ["work", "Work chat"], ["personal", "Personal chat"], ["other", "Everything else"]].map(function (p) {
          return row(p[1], null, choice(p[1], styles[p[0]] || "normal", [["normal", "Normal"], ["formal", "Formal"], ["casual", "Casual"], ["very casual", "Very casual"], ["excited", "Excited"]],
            function (v) { var next = Object.assign({}, styles); next[p[0]] = v; saveP({ styles: next }); }));
        })));
      box.appendChild(panel("Words to get right", "Names and terms EDITH should listen for and spell correctly.",
        P.dictionary.length ? h("div", { class: "tag-list" }, P.dictionary.map(function (e, i) {
          return h("span", { class: "chip", dir: "auto" }, e.word, h("button", { class: "x", "aria-label": "Remove " + e.word, onclick: function () { saveP({ dictionary: without(P.dictionary, i) }); } }, "\u00d7"));
        })) : empty("No words yet."),
        addRow(["A word, e.g. Kirigami"], function (v) { saveP({ dictionary: P.dictionary.concat([{ word: v[0], hint: "" }]) }); })));
      box.appendChild(panel("Shortcuts for text", "Say the short form and the long text is typed instead.",
        P.replacements.length ? P.replacements.map(function (r, i) { return line(r.from, r.to, function () { saveP({ replacements: without(P.replacements, i) }); }); }) : empty("None yet."),
        addRow(["Say, e.g. my email", "Type this"], function (v) { saveP({ replacements: P.replacements.concat([{ from: v[0], to: v[1] }]) }); })));
    });
  }

  function routinesPanel(RT, load) {
    var name = h("input", { class: "conn-in", placeholder: "Name, e.g. robotics work", "aria-label": "Routine name", autocomplete: "off", dir: "auto" });
    var items = h("textarea", { class: "conn-in area", rows: "4", placeholder: "One per line: an app name, a folder or file path, a website, or to-do list", "aria-label": "What to open", spellcheck: "false" });
    var pick = h("select", { class: "field", "aria-label": "Add an installed app", onchange: function () {
      if (!pick.value) return;
      items.value = (items.value.trim() ? items.value.trim() + "\n" : "") + pick.value; pick.value = ""; pick.blur(); } },
      h("option", { value: "", text: "Add an installed app..." }), (RT.apps || []).map(function (a) { return h("option", { value: a, text: a }); }));
    var send = function () {
      var list = items.value.split("\n").map(function (v) { return v.trim(); }).filter(Boolean);
      if (!name.value.trim() || !list.length) { toast("Give it a name and at least one thing to open"); return; }
      post("/api/routines", { name: name.value, items: list }).then(function (r) {
        toast(r.missing.length ? "Saved. Not found: " + r.missing.join(", ") : "Saved"); return load();
      });
    };
    return panel("Routines", "One sentence opens everything for a job. Say \u201cstart my\u201d and then its name.",
      (RT.routines || []).map(function (r) {
        return h("div", { class: "row-line" },
          h("span", { class: "routine" }, h("b", { dir: "auto", text: r.name }), h("span", { text: r.items.join(", ") }),
            r.missing.length ? h("span", { class: "bad", text: "Not found: " + r.missing.join(", ") }) : null),
          h("span", { class: "end" },
            h("button", { class: "btn", onclick: function () { name.value = r.name; items.value = r.items.join("\n"); items.focus(); } }, "Edit"),
            h("button", { class: "x", "aria-label": "Remove " + r.name, title: "Remove", onclick: function () { post("/api/routines", { remove: r.name }).then(load); } }, "\u00d7")));
      }),
      h("div", { class: "form" }, name, items, h("div", { class: "form-actions" }, pick, h("button", { class: "btn primary", onclick: send }, "Save routine"))));
  }

  function problemsPanel() {
    var box = h("div");
    function load() {
      api("/api/problems").then(function (r) {
        box.textContent = "";
        var list = r.problems || [];
        if (!list.length) return;
        var text = list.map(function (p) { return p.time + " | asked: " + p.question + " | got: " + p.answer + (p.note ? " | note: " + p.note : ""); }).join("\n");
        box.appendChild(panel("Didn't work (" + list.length + ")", "Say \u201cthat didn't work\u201d or press Wrong? on an answer. Copy the list when you want these fixed.",
          list.slice(0, 20).map(function (p) {
            return h("div", { class: "row-line" },
              h("span", { class: "routine" }, h("b", { dir: "auto", text: p.question || p.note }), h("span", { dir: "auto", text: p.question && p.note ? p.note : p.answer })),
              h("span", { class: "end" }, h("span", { class: "a", text: p.time }),
                h("button", { class: "x", "aria-label": "Remove", title: "Remove", onclick: function () { post("/api/problems", { remove: p.id }).then(load); } }, "\u00d7")));
          }),
          h("button", { class: "btn", onclick: function () { navigator.clipboard.writeText(text).then(function () { toast("Copied"); }, function () { toast("Copy failed"); }); } }, icon("copy", 14), "Copy the list")));
      }).catch(function () {});
    }
    load();
    return box;
  }

  function pageMemory(root) {
    root.appendChild(title("Memory & lists", "What EDITH is keeping for you."));
    loadInto(root, ["/api/profile", "/api/reminders", "/api/routines"], function (box, load, P, R, RT) {
      var saveP = function (patch) { post("/api/profile", patch).then(load); };
      var todo = R.todo || [], reminders = R.reminders || [], notes = R.notes || [];
      box.appendChild(routinesPanel(RT, load));
      box.appendChild(panel("To-do", null,
        todo.length ? todo.map(function (t) {
          return h("button", { class: "todo", onclick: function () { post("/api/todo", { id: t.id, done: true }).then(function () { toast("Done: " + t.text); return load(); }); } },
            h("span", { class: "circle" }), h("span", { dir: "auto", text: t.text }));
        }) : empty("Nothing to do."),
        addRow(["Add something to do"], function (v) { post("/api/todo", { add: v[0] }).then(load); })));
      box.appendChild(panel("Reminders", null, reminders.length ? reminders.map(function (r) {
        return line(r.text + (r.paused ? " (paused)" : ""), r.label, function () { api("/api/reminders/" + r.id, { method: "DELETE" }).then(load); }, "Cancel reminder");
      }) : empty("No reminders. Say \u201cremind me to call Sam at 5 pm\u201d.")));
      box.appendChild(panel("Notes", null, notes.length ? notes.slice(0, 8).map(function (n) {
        return line(n.replace(/^\[[^\]]*\]\s*/, ""), (n.match(/^\[([^\]]*)\]/) || [])[1]);
      }) : empty("No notes. Say \u201ctake a note: ...\u201d.")));
      box.appendChild(panel("Things to remember about you", "Used in answers when they are relevant.",
        P.memories.length ? P.memories.map(function (m, i) { return line(m, null, function () { saveP({ memories: without(P.memories, i) }); }); }) : empty("Nothing yet. Say \u201cremember that ...\u201d."),
        addRow(["Add something to remember"], function (v) { saveP({ memories: P.memories.concat([v[0]]) }); })));
      var name = h("input", { class: "conn-in narrow", value: P.name || "", placeholder: "Your name", "aria-label": "Your name", dir: "auto" });
      name.addEventListener("change", function () { post("/api/profile", { name: name.value }).then(function () { toast("Saved"); }); });
      box.appendChild(panel("Your name", null, name));
    });
  }

  // ---------------------------------------------------------------- apps: connect your own accounts (credentials are stored encrypted on this PC)
  function pageApps(root) {
    root.appendChild(title("Apps", "Connect an account, then ask EDITH about it. Sign-in details stay on this PC, encrypted for your Windows account."));
    var apps = [];
    var paste = h("input", { class: "conn-in", type: "password", placeholder: "Paste here", autocomplete: "off", spellcheck: "false", "aria-label": "Paste a link, code or email address" });
    var said = h("div", { class: "conn-msg", role: "status" });
    function connectPasted() {
      var text = paste.value;
      if (!text.trim()) return;
      said.className = "conn-msg"; said.textContent = "Looking...";
      post("/api/connections/identify", { text: text }).then(function (r) {
        var a = apps.filter(function (x) { return x.id === r.app; })[0];
        if (!a) { said.className = "conn-msg bad"; said.textContent = r.message; return; }
        paste.value = ""; said.textContent = "";
        if (!r.ready || a.connected) { openConnect(a, draw, r.fields, r.message); return; }      // never replaces a working one unasked
        said.textContent = "That's " + a.name + ". Checking it...";
        post("/api/connections/" + a.id, { fields: r.fields }).then(function (c) {
          if (c.ok) { said.textContent = ""; toast(a.name + " connected"); draw(c.status); }
          else { said.textContent = ""; openConnect(a, draw, r.fields, c.message, true); }
        }).catch(function () { said.className = "conn-msg bad"; said.textContent = "Something went wrong."; });
      }).catch(function () { said.className = "conn-msg bad"; said.textContent = "Something went wrong."; });
    }
    paste.addEventListener("paste", function () { setTimeout(connectPasted, 0); });
    paste.addEventListener("keydown", function (e) { if (e.key === "Enter") connectPasted(); });
    root.appendChild(h("div", { class: "card p4 paste-box" },
      h("b", { text: "Got a link or a code?" }),
      h("span", { text: "Paste it and EDITH works out which app it is: a calendar address, a Discord webhook, a Slack or GitHub token, or your email address." }),
      h("div", { class: "paste-row" }, paste, h("button", { class: "btn primary", onclick: connectPasted }, "Connect")), said));
    var mine = h("div");
    root.appendChild(mine);
    var holder = h("div");
    root.appendChild(holder);
    var claude = { on: false, possible: false }, last = null;
    function drawMine() {
      mine.textContent = "";
      if (!claude.possible && !claude.on) return;            // only with a Claude subscription sign-in
      mine.appendChild(h("div", { class: "card p4 mine-box" },
        h("div", { class: "who" },
          h("b", { text: "Read Gmail and Drive with your Claude account" }),
          h("span", { text: claude.possible
            ? "No passwords to set up. It can search and read, never send, change or delete. What it reads goes to Anthropic when you ask."
            : "On, but it needs Claude on your subscription. Turn that on in Settings." })),
        toggle(claude.on, "Read Gmail and Drive with your Claude account", function () {
          post("/api/claude-apps", { on: !claude.on }).then(function (c) { claude = c; drawMine(); if (last) draw(last); });
        })));
    }
    api("/api/claude-apps").then(function (c) { claude = c; drawMine(); if (last) draw(last); }).catch(function () {});
    function draw(st) {
      apps = st.apps;
      last = st;
      holder.textContent = "";
      holder.appendChild(h("div", { class: "apps-grid" }, st.apps.map(function (a) {
        var ico = h("span", { class: "ai", text: a.name.charAt(0) }); ico.style.background = a.color;
        return h("div", { class: "card app-tile" + (a.connected ? " on" : "") }, ico,
          h("div", { class: "who" }, h("b", { text: a.name }), h("span", { text: a.connected ? (a.values.address || a.values.site || "Connected")
            : claude.on && claude.possible && (a.id === "gmail" || a.id === "gdrive") ? "Reading through Claude" : a.kind })),
          h("button", { class: "btn" + (a.connected ? "" : " primary"), onclick: function () { openConnect(a, draw); } }, a.connected ? "Manage" : "Connect"));
      })));
      var tips = [];
      st.apps.filter(function (a) { return a.connected; }).forEach(function (a) { tips = tips.concat(a.try); });
      if (tips.length) holder.appendChild(panel("Try saying", null, h("div", { class: "chips" }, tips.map(function (t) { return h("span", { class: "chip", text: "\u201c" + t + "\u201d" }); }))));
      var wanted = S.openApp; S.openApp = null;
      var target = st.apps.filter(function (a) { return a.id === wanted; })[0];
      if (target) openConnect(target, draw);
    }
    api("/api/connections").then(draw).catch(function () { holder.appendChild(empty("Could not load apps.")); });
  }

  function openConnect(a, redraw, preset, note, bad) {
    var old = document.getElementById("connect-overlay"); if (old) old.remove();
    var inputs = {};
    var msg = h("div", { class: "conn-msg" + (bad ? " bad" : ""), role: "status", text: note || "" });
    var body = h("div", { class: "modal", role: "dialog", "aria-label": a.name, style: "width:min(520px,calc(100vw - 48px))" });
    var ov = h("div", { class: "overlay", id: "connect-overlay", onclick: function (e) { if (e.target === ov) ov.remove(); } }, body);
    body.appendChild(h("div", { class: "modal-head" }, h("h2", { text: (a.connected ? "Manage " : "Connect ") + a.name }),
      h("button", { class: "btn icon", "aria-label": "Close", onclick: function () { ov.remove(); } }, icon("x", 14))));
    if (a.connected) body.appendChild(h("div", { class: "conn-ok", text: "Connected" + (a.verified ? " - " + a.verified : "") }));
    body.appendChild(h("ol", { class: "conn-how" }, a.how.map(function (step, i) {
      return h("li", null, h("div", { class: "step" }, h("span", { text: step.text }),
        step.link ? h("button", { class: "btn open", "aria-label": "Open the page for step " + (i + 1), onclick: function () { post("/api/connections/" + a.id + "/open", { step: i }); } }, "Open") : null));
    })));
    var extra = h("details", { class: "conn-more" }, h("summary", { text: "More options" }));
    function filled() {                                          // everything it can't do without is there
      return a.fields.every(function (f) { return f.optional || inputs[f.key].value.trim() || (a.connected && f.secret); });
    }
    a.fields.forEach(function (f) {
      var inp = h("input", { class: "conn-in", type: f.secret ? "password" : "text", placeholder: a.connected && f.secret ? "Saved - leave blank to keep" : f.placeholder, autocomplete: "off", spellcheck: "false" });
      if (preset && preset[f.key]) inp.value = preset[f.key];
      else if (!f.secret && a.values[f.key]) inp.value = a.values[f.key];
      inp.addEventListener("keydown", function (e) { if (e.key === "Enter" && filled()) save(); });
      inp.addEventListener("paste", function () {                // the last thing pasted: connect without another click
        if (a.id !== "gdrive") setTimeout(function () { if (inp.value.trim() && filled()) save(); }, 0);
      });
      inputs[f.key] = inp;
      (f.optional ? extra : body).appendChild(h("label", { class: "conn-f" }, h("span", { text: f.label }), inp));
    });
    if (a.id === "gdrive") {                                     // Google's own file instead of copying two codes
      var file = h("input", { class: "conn-file", type: "file", accept: ".json,application/json" });
      file.addEventListener("change", function () {
        var one = file.files[0];
        if (!one || one.size > 20000) { msg.className = "conn-msg bad"; msg.textContent = "Choose the small JSON file Google gave you."; return; }
        one.text().then(function (text) { return post("/api/connections/identify", { text: text }); }).then(function (r) {
          if (r.app !== "gdrive") { msg.className = "conn-msg bad"; msg.textContent = r.message; return; }
          Object.keys(r.fields).forEach(function (k) { inputs[k].value = r.fields[k]; });
          msg.className = "conn-msg"; msg.textContent = "Got it. Press Connect.";
        });
      });
      body.appendChild(h("label", { class: "conn-f" }, h("span", { text: "Or choose the file Google gave you" }), file));
    }
    if (extra.children.length > 1) body.appendChild(extra);
    body.appendChild(msg);
    if (a.start) body.insertBefore(h("button", { class: "btn", onclick: function () {
      msg.className = "conn-msg"; msg.textContent = "Opening your browser...";
      post("/api/connections/" + a.id + "/start", { site: inputs.site.value }).then(function (r) {
        msg.className = r.ok ? "conn-msg" : "conn-msg bad"; msg.textContent = r.message;
      }).catch(function () { msg.className = "conn-msg bad"; msg.textContent = "Something went wrong."; });
    } }, a.start), inputs.code.parentNode);
    var saveBtn = h("button", { class: "btn primary", onclick: function () { save(); } }, a.connected ? "Save & test" : "Connect");
    function save() {
      if (saveBtn.disabled) return;
      var fields = {}; Object.keys(inputs).forEach(function (k) { fields[k] = inputs[k].value; });
      msg.className = "conn-msg"; msg.textContent = "Checking the connection..."; saveBtn.disabled = true;
      post("/api/connections/" + a.id, { fields: fields }).then(function (r) {
        saveBtn.disabled = false;
        if (r.ok) { toast(a.name + " connected"); ov.remove(); redraw(r.status); }
        else { msg.className = "conn-msg bad"; msg.textContent = r.message; }
      }).catch(function () { saveBtn.disabled = false; msg.className = "conn-msg bad"; msg.textContent = "Something went wrong."; });
    }
    var actions = h("div", { class: "conn-actions" });
    if (a.connected) actions.appendChild(h("button", { class: "btn danger", onclick: function () {
      api("/api/connections/" + a.id, { method: "DELETE" }).then(function (r) { toast(a.name + " disconnected"); ov.remove(); redraw(r.status); });
    } }, "Disconnect"));
    actions.appendChild(h("span", { style: "flex:1" })); actions.appendChild(saveBtn);
    body.appendChild(actions);
    document.body.appendChild(ov);
    var empty1 = a.fields.filter(function (f) { return !f.optional && !inputs[f.key].value; })[0];
    if (empty1) inputs[empty1.key].focus(); else saveBtn.focus();
  }
  document.addEventListener("keydown", function (e) { if (e.key === "Escape") { var o = document.getElementById("connect-overlay"); if (o) o.remove(); } });

  // ---------------------------------------------------------------- settings
  function pageSettings(root) {
    var st = S.settings, engine = S.engine, models = engine.speechModels || [];
    root.appendChild(title("Settings"));
    var voiced = !lang() || lang().voice;
    root.appendChild(panel("Language and voice", null,
      row("Speaking language", languageNote(), languageSelect()),
      st.speechLanguage !== "en" ? h("p", { class: "hint", text: "The to-do list, resistor and screw size shortcuts only understand English." }) : null,
      models.length > 1 ? row("Speech recognition", "Accurate is much better with other languages and accents. Fast answers sooner.",
        choice("Speech recognition", st.speechModel, [["small", "Fast"], ["medium", "Accurate"]], function (v) { save({ speechModel: v }); })) : null,
      engine.graphics ? row("Use the graphics card", "Hears you much faster. Uses more battery when unplugged.",
        toggle(st.speechDevice !== "cpu", "Use the graphics card", function () { save({ speechDevice: st.speechDevice === "cpu" ? "auto" : "cpu" }); })) : null,
      engine.wake ? row("Hey Edith", "Say \u201cHey Edith\u201d instead of holding keys. The microphone stays on while this is on; nothing leaves this PC until you call her.",
        toggle(!!st.wakeWord, "Hey Edith", function () { save({ wakeWord: !st.wakeWord }); })) : null,
      row("Read answers aloud", voiced ? "EDITH speaks its answers." : "Not available in " + lang().name + ".",
        toggle(st.agentVoice !== false && voiced, "Read answers aloud", function () { save({ agentVoice: st.agentVoice === false }); }))));
    root.appendChild(panel("AI and privacy", null,
      row("Answers come from", st.localOnly ? "Local only is on, so the AI on this PC answers." : "Claude is smarter. The AI on this PC keeps your words here.",
        choice("AI", st.localOnly ? "local" : engine.brainChoice, [["auto", "Claude"], ["local", "This PC"]], function (v) { save({ brain: v, localOnly: v === "auto" ? false : st.localOnly }); })),
      row("Local only", "No Claude and no web search. Weather, maps and stocks still look things up when you ask.",
        toggle(!!st.localOnly, "Local only", function () { save({ localOnly: !st.localOnly }); }))));
    root.appendChild(panel("Keys", null,
      row("Ask", "Hold to speak. Tap to type. Double tap for hands free.", keyChips(["alt", "control"])),
      row("Dictate", "Hold to type with your voice.", keyChips(["control", "shift"])),
      row("Dictate hands free", "Esc cancels.", keyChips(["control", "shift", "space"])),
      row("Type the last dictation again", null, keyChips(["alt", "shift", "z"]))));
    root.appendChild(panel("Appearance", null,
      row("Theme", "How this window looks.", choice("Theme", st.theme, [["light", "Light"], ["dark", "Dark"], ["auto", "Auto"]], function (v) { save({ theme: v }); }))));
    root.appendChild(h("div", { class: "credit" }, "Weather icons: ",
      h("a", { href: "https://www.figma.com/community/file/1019532784274182249", target: "_blank", rel: "noopener noreferrer", text: "Weather Icons Pack v1.1" }),
      " by Taha Lahouti, ", h("a", { href: "https://creativecommons.org/licenses/by/4.0/", target: "_blank", rel: "noopener noreferrer", text: "CC BY 4.0" })));
  }

  // ---------------------------------------------------------------- data loop
  function sig(list) { return list.map(function (e) { return e.id + e.time; }).join("|"); }
  function pull() {
    return Promise.all([api("/api/history"), api("/api/status")]).then(function (r) {
      var list = r[0].entries || [], st = r[1];
      var changed = sig(list) !== S.sig || !S.loaded;
      S.entries = list; S.sig = sig(list); S.loaded = true;
      if (st.settings) S.settings = st.settings;
      if (st.engine) S.engine = st.engine;
      S.ready = !!st.ready;
      S.device = st.device || "cpu";
      var stamp = JSON.stringify([S.settings, S.engine, S.ready, S.device]), moved = stamp !== S.stamp;      // something changed outside this window (spoken "local only on", say)
      S.stamp = stamp;
      applyTheme();
      if (st.nav) {
        if (S.navSeq === null) S.navSeq = st.nav.seq;
        else if (st.nav.seq !== S.navSeq) { S.navSeq = st.nav.seq; go(st.nav.page); return; }
      }
      var busy = document.activeElement && document.activeElement.tagName === "SELECT";
      if (S.page === "history") { if (changed) renderEntries(); else refreshTimes(); }
      else if ((S.page === "home" || S.page === "settings") && moved && !busy) render(true);
    }).catch(function (e) {                                     // closing, or restarted: a window left open needs the new run's key
      if (e && e.message === "403") location.reload();
    });
  }
  function refreshTimes() {
    [].forEach.call(document.querySelectorAll(".entry"), function (c) {
      var e = S.entries.filter(function (x) { return x.id === c.getAttribute("data-id"); })[0];
      if (e) c.querySelector(".time").textContent = when(e.time);
    });
  }
  function hashParts() { return (location.hash || "").replace(/^#\/?/, "").split("/"); }
  function fromHash() { return pageName(hashParts()[0]); }

  buildShell();
  S.page = fromHash();
  S.openApp = hashParts()[1] || null;                          // "connect Gmail" opens that box straight away
  render();
  api("/api/languages").then(function (r) { S.languages = r.languages; }).catch(function () {})
    .then(pull).then(function () { render(); });
  window.addEventListener("hashchange", function () { var p = fromHash(); if (p !== S.page) { S.page = p; render(); } });
  setInterval(pull, 1500);
})();
