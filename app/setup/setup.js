"use strict";
const $ = id => document.getElementById(id), KEY = location.hash.slice(1), pick = { name: "", language: "en", brain: "claude" };
history.replaceState(null, "", "/");
const ask = (path, body) => fetch(path, { method: body ? "POST" : "GET", headers: { "X-Key": KEY }, body: body && JSON.stringify(body) })
  .then(r => { if (!r.ok) throw new Error(r.status); return r.json(); });
let step = "name", langs = [], last = null;

function go(to) {
  step = to;
  document.querySelectorAll(".step").forEach(s => { s.hidden = s.id !== "s-" + to; });
  const first = to === "name" ? $("name") : document.querySelector("#s-" + to + " h1");
  first.focus();
  if (to === "language") document.querySelector(".list :checked")?.parentNode.scrollIntoView({ block: "center" });
  if (last) show(last);
}

document.querySelectorAll("[data-back]").forEach(b => { b.onclick = () => go(b.dataset.back); });
$("s-name").onsubmit = e => {
  e.preventDefault();
  pick.name = $("name").value.trim();
  ask("/api/begin", {}).catch(lost);
  go("language");
};

// ---- language
function list() {
  const want = $("find").value.trim().toLowerCase(), box = $("list");
  box.replaceChildren(...langs.filter(l => (l.name + " " + l.own).toLowerCase().includes(want)).map(l => {
    const row = document.createElement("label"), dot = document.createElement("input"), own = document.createElement("span");
    dot.type = "radio"; dot.name = "language"; dot.value = l.code; dot.checked = l.code === pick.language;
    dot.onchange = () => { pick.language = l.code; spoken(); };
    row.append(dot, l.name);
    if (l.own && l.own !== l.name) { own.textContent = l.own; own.lang = l.code; row.append(own); }
    return row;
  }));
  if (!box.children.length) { const p = document.createElement("p"); p.className = "soft"; p.style.padding = "0 16px"; p.textContent = "No language with that name."; box.append(p); }
}
function spoken() {
  const l = langs.find(x => x.code === pick.language);
  $("spoken").textContent = !l ? "" : l.code === "auto" ? "EDITH works out the language each time you speak."
    : l.voice ? "EDITH understands it, and answers out loud." : "EDITH understands it, and answers in writing.";
}
$("find").oninput = list;
$("s-language").onsubmit = e => { e.preventDefault(); go("claude"); };
ask("/api/languages").then(all => {
  langs = all;
  const mine = (navigator.language || "en").slice(0, 2);
  if (langs.some(l => l.code === mine)) pick.language = mine;
  list(); spoken();
}).catch(lost);

// ---- Claude
$("get").onclick = () => { $("get").disabled = true; ask("/api/claude/install", {}).catch(lost); };
$("in").onclick = () => { $("in").disabled = true; ask("/api/claude/signin", {}).catch(lost); };
$("next").onclick = () => go("ready");

// ---- Claude or the free AI
$("oget").onclick = () => { $("oget").disabled = true; ask("/api/free/install", {}).catch(lost); };
$("omodel").onclick = () => { $("omodel").disabled = true; ask("/api/free/model", {}).catch(lost); };
document.querySelectorAll("input[name=brain]").forEach(r => { r.onchange = () => {
  pick.brain = r.value;
  if (r.value === "free") ask("/api/free/want", {}).catch(lost);
  $("with-claude").hidden = r.value !== "claude"; $("with-free").hidden = r.value !== "free";
  if (last) show(last);
}; });

function free(f, done) {
  $("f-get").classList.toggle("ok", f.ollama); $("f-model").classList.toggle("ok", f.ready);
  $("oget").disabled = !!f.doing; $("omodel").disabled = !f.ollama || !!f.doing;
  if (f.size) $("fsize").textContent = "About " + f.size + ", once only.";
  const status = f.error ? f.error : f.doing === "installing" ? "Installing in its own window. Say yes if it asks."
    : f.doing === "downloading" ? "Downloading the AI: " + f.percent + "%" : f.ready ? "Ready. The AI runs here; maps, weather and searches still go online." : "";
  $("hint").textContent = status;
  $("next").textContent = "Continue"; $("next").className = f.ready ? "main" : "quiet";
  $("start").disabled = $("start").textContent === "Starting" ? true : !(done && f.ready);
  $("later").textContent = f.ready ? (done ? "" : "You can start as soon as my voice is here.")
    : f.doing === "downloading" ? "Downloading the AI: " + f.percent + "%" : "The free AI isn’t set up yet. Go back to finish it.";
}

// ---- finish
$("start").onclick = () => {
  $("start").disabled = true; $("start").textContent = "Starting";
  ask("/api/finish", { ...pick, startWithWindows: $("boot").checked }).then(() => { $("say").textContent = "Look up."; })
    .catch(() => { $("start").disabled = false; $("start").textContent = "Start EDITH"; $("later").textContent = "EDITH could not start. Try once more."; });
};

const SAYS = { files: "Making myself at home", parts: "Getting my parts", voice: "Finding my voice" };
function show(s) {
  last = s;
  const j = s.job, bad = j.phase === "stopped", done = j.phase === "done", hi = pick.name ? "Hello, " + pick.name + "." : "Hello.";
  $("say").textContent = bad ? j.error : done ? (step === "ready" ? "I’m ready." : hi) : j.phase === "waiting" ? "Hello." : SAYS[j.phase] + "  " + j.percent + "%";
  $("track").hidden = j.phase === "waiting" || done;
  $("track").classList.toggle("bad", bad);
  $("track").setAttribute("aria-valuenow", j.percent);
  $("fill").style.transform = "scaleX(" + j.percent / 100 + ")";
  let again = $("again");
  if (bad && !again) { again = document.createElement("button"); again.id = "again"; again.textContent = "Try again"; again.onclick = () => ask("/api/begin", {}).catch(lost); $("bar").append(again); }
  if (!bad && again) again.remove();

  const has = s.claude === "out" || s.claude === "in" || s.claude === "unknown", inn = s.claude === "in";
  $("c-get").classList.toggle("ok", has); $("c-in").classList.toggle("ok", inn);
  $("get").disabled = !!s.doing || s.claude === "checking"; $("in").disabled = !has || !!s.doing;
  $("next").textContent = inn ? "Continue" : "Do this later"; $("next").className = inn ? "main" : "quiet";
  $("hint").textContent = inn ? "Connected." : s.claude === "checking" ? "Checking this PC." : s.doing === "installing" ? "Installing in its own window. Say yes if it asks."
    : s.doing === "signing" ? "Finish signing in in your browser. I’ll notice when you’re done."
    : s.claude === "unknown" ? "Couldn’t check whether you’re signed in. Press Sign in to be sure." : "";

  $("ready").textContent = done ? "You’re all set" : "Almost ready";
  if ($("start").textContent !== "Starting") $("start").disabled = !done;
  $("later").textContent = inn ? (done ? "" : "You can start as soon as my voice is here.") : "Claude isn’t connected yet. Open EDITH’s setup again, or run claude and sign in, when you want answers.";
  if (pick.brain === "free") free(s.free, done);
}
function lost() { $("say").textContent = "Setup closed. Open Install EDITH again to carry on."; }
(function tick() { ask("/api/state").then(show).catch(lost).finally(() => setTimeout(tick, 700)); })();
$("name").focus();
