"use strict";
// What your hands mean. No camera and no drawing in here: it gets the points the tracker found, and says how far to turn and zoom.
// The camera gives about 30 pictures a second and the screen shows far more, so between pictures the hand is carried on at the speed it had.
// The limits below were set on a recording of real turning, pinching and zooming.
const mul = (a, b) => [a[3] * b[0] + a[0] * b[3] + a[1] * b[2] - a[2] * b[1], a[3] * b[1] - a[0] * b[2] + a[1] * b[3] + a[2] * b[0],
  a[3] * b[2] + a[0] * b[1] - a[1] * b[0] + a[2] * b[3], a[3] * b[3] - a[0] * b[0] - a[1] * b[1] - a[2] * b[2]];
const unit = (v) => { const n = Math.hypot(...v) || 1; return v.map((x) => x / n); };
const about = (axis, angle) => [...axis.map((x) => x * Math.sin(angle / 2)), Math.cos(angle / 2)];
const undo = (q) => [-q[0], -q[1], -q[2], q[3]];
const turned = (q) => 2 * Math.atan2(Math.hypot(q[0], q[1], q[2]), Math.abs(q[3]));          // by what angle
function part(q, t) {                  // the same turn, t times as far
  const s = q[3] < 0 ? -1 : 1, n = Math.hypot(q[0], q[1], q[2]);
  return n < 1e-9 ? [0, 0, 0, 1] : about([q[0] * s / n, q[1] * s / n, q[2] * s / n], turned(q) * t);
}
const asTurn = (v) => { const n = Math.hypot(...v); return n < 1e-9 ? [0, 0, 0, 1] : about(v.map((x) => x / n), n); };
function asArrow(q) {                  // a turn as its axis, as long as its angle
  const s = q[3] < 0 ? -1 : 1, n = Math.hypot(q[0], q[1], q[2]);
  return n < 1e-9 ? [0, 0, 0] : [0, 1, 2].map((i) => q[i] * s / n * turned(q));
}

// Which way the palm faces, as you see it from your side of the camera: right and up are flipped, towards you is further from the camera.
function palm(w) {
  const at = (p) => [-p.x, -p.y, p.z], sub = (a, b) => a.map((v, k) => v - b[k]), dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
  const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
  const k = [5, 9, 13, 17].map((i) => at(w[i]));
  const y = unit(sub([0, 1, 2].map((i) => (k[0][i] + k[1][i] + k[2][i] + k[3][i]) / 4), at(w[0])));
  const side = sub(k[3], k[0]), x = unit(sub(side, y.map((v) => v * dot(side, y)))), z = cross(x, y);
  const t = x[0] + y[1] + z[2];                                           // the three directions, as a quaternion
  if (t > 0) return unit([y[2] - z[1], z[0] - x[2], x[1] - y[0], 1 + t]);
  if (x[0] > y[1] && x[0] > z[2]) return unit([1 + x[0] - y[1] - z[2], y[0] + x[1], z[0] + x[2], y[2] - z[1]]);
  if (y[1] > z[2]) return unit([y[0] + x[1], 1 + y[1] - x[0] - z[2], z[1] + y[2], z[0] - x[2]]);
  return unit([z[0] + x[2], z[1] + y[2], 1 + z[2] - x[0] - y[1], x[1] - y[0]]);
}

const far3 = (a, b) => Math.hypot(a.x - b.x, a.y - b.y, a.z - b.z);
const reach = (w, tip) => far3(w[tip], w[0]) / far3(w[tip - 2], w[0]);     // under 1: that finger is folded in

function handControl() {
  const GAIN = 1.5, LOST = 300, SETTLE = 150;                              // half as much again, so a wrist can turn it far enough; the rest in ms
  const me = { mode: "", holding: false, picked: [], aspect: 0.75, see, step, stop };
  let known = [];                                                         // the hands in view, followed from picture to picture
  let ready = 0, t0 = 0;
  let q = null, spin = [0, 0, 0], shown = null, odd = 0;                   // palm: measured, turning speed a second, what the model has followed
  let span = 0, pace = 0, spanShown = 0;                                  // zoom: the same three, for how far apart the hands are

  const flat = (a, b) => Math.hypot(a.x - b.x, (a.y - b.y) * me.aspect);
  function letGo() { me.holding = false; me.mode = ""; q = null; odd = 0; }

  // Touching fingertips, judged mostly by what the camera sees flat on: its guess at depth is far too rough for this.
  // A hand turned side-on can look the same, so the index finger must be bent and the depth not wildly off.
  function touching(p, w, was) {
    const gap = flat(p[4], p[8]) / Math.max(flat(p[0], p[9]), flat(p[5], p[17]) * 1.2), deep = far3(w[4], w[8]) / far3(w[0], w[9]);
    return was ? gap < 0.34 && deep < 1 : gap < 0.24 && deep < 0.78 && reach(w, 8) < 1.24;
  }
  const folded = (w) => reach(w, 8) < 0.92 && [12, 16, 20].filter((t) => reach(w, t) < 1.02).length >= 2;
  // A change only counts once it has been seen a few pictures in a row, so one misread picture does nothing.
  function settle(h, name, now, on, off) {
    if (now === h[name]) { h[name + "Count"] = 0; return; }
    h[name + "Count"] = (h[name + "Count"] || 0) + 1;
    if (h[name + "Count"] >= (now ? on : off)) { h[name] = now; h[name + "Count"] = 0; }
  }

  function follow(found, now) {
    const seen = found ? found.landmarks.map((p, i) => ({ p, w: found.worldLandmarks[i], side: found.handednesses[i][0] })) : [];
    const pairs = [];
    for (const h of known) for (const s of seen) pairs.push([flat(h.p[0], s.p[0]) + flat(h.p[9], s.p[9]), h, s]);
    pairs.sort((a, b) => a[0] - b[0]);
    const taken = new Set();
    for (const [far, h, s] of pairs) {
      if (far > 0.4 || taken.has(h) || taken.has(s)) continue;
      taken.add(h); taken.add(s);
      h.p = s.p; h.w = s.w; h.gap = now - h.t; h.t = now; h.count++;
      update(h, s.side);
    }
    known = known.filter((h) => now - h.t < LOST);
    for (const s of seen) if (!taken.has(s)) {
      const h = { p: s.p, w: s.w, t: now, gap: 0, count: 1, right: 0, pinch: false, fist: false };
      update(h, s.side);
      known.push(h);
    }
  }
  function update(h, side) {               // left or right can be misread while a hand is side-on, so it goes by what was seen most
    h.right = Math.max(-6, Math.min(6, h.right + (side.categoryName === "Right" ? 1 : -1) * (side.score > 0.6 ? 1 : 0.3)));
    h.maybe = touching(h.p, h.w, h.pinch);
    settle(h, "pinch", h.maybe, 2, 2);
    settle(h, "fist", folded(h.w), 2, 2);
  }

  // A new picture. The answer is what to tell you.
  function see(found, now) {
    follow(found, now);
    const here = known.filter((h) => h.t === now);
    const right = known.filter((h) => h.right > 1.5).sort((a, b) => b.count - a.count)[0];
    const pinching = known.filter((h) => h.pinch).sort((a, b) => b.count - a.count).slice(0, 2);
    if (pinching.length === 2) {
      ready = now + SETTLE;
      me.picked = pinching.map((h) => h.p);
      const [a, b] = pinching.map(({ p }) => ({ x: (p[4].x + p[8].x) / 2, y: (p[4].y + p[8].y) / 2 }));
      const next = Math.log(Math.max(0.05, flat(a, b)));                    // as a ratio, so zooming feels the same near and far
      if (me.mode !== "zoom") { letGo(); me.mode = "zoom"; me.holding = true; span = spanShown = next; pace = 0; t0 = now; }
      else if (pinching.every((h) => h.t === now)) {
        const dt = Math.max(0.01, Math.min(0.2, (now - t0) / 1000)), off = next - (span + pace * dt);
        const k = Math.min(0.85, 0.3 + Math.abs(pace) * 0.2 + Math.abs(off) * 2);
        span += pace * dt + off * k;
        pace += off * 0.5 * k * k / dt;
        t0 = now;
      }
      return "Zoom: hands apart is bigger, together is smaller";
    }
    if (me.mode === "zoom") letGo();
    if (!right) {
      me.picked = [];
      letGo();
      return here.length ? "Use your right hand to turn it" : "";
    }
    me.picked = [right.p];
    if (right.pinch) {                                                    // about to zoom: hold the model still until the fingers open
      letGo();
      me.mode = "pinch";
      ready = now + SETTLE;
      return "Stopped. Pinch with your other hand too to zoom";
    }
    if (pinching.length && pinching[0].count > 8) { letGo(); ready = now + SETTLE; return "Pinch with both hands to zoom"; }
    if (right.fist) {
      letGo();
      ready = now + SETTLE;                                               // opening the fist again shouldn't move anything
      return "Let go. Open your hand to turn it";
    }
    if (right.t !== now) return me.holding ? "Turning it. Make a fist to let go" : "";
    const faces = palm(right.w);
    if (now < ready || right.count < 3 || !q || right.gap > 220) {         // just arrived, or back after a gap: start from here, without a jump
      if (!q && right.count < 3) ready = Math.max(ready, now + 60);
      start(faces, now);
      me.holding = now >= ready;
      me.mode = me.holding ? "turn" : "";
      return "Got your hand";
    }
    me.holding = true;
    me.mode = "turn";
    if (right.maybe || right.fistCount) { spin = [0, 0, 0]; t0 = now; shown = q; return "Turning it. Make a fist to let go"; }     // fingers closing: wait for it
    const dt = Math.max(0.01, Math.min(0.2, (now - t0) / 1000));
    const guess = mul(asTurn(spin.map((v) => v * dt)), q), off = mul(faces, undo(guess)), angle = turned(off);
    if (angle > 0.9 && ++odd < 3) return "Turning it. Make a fist to let go";                    // a misread picture, not a real turn
    if (angle > 0.9) { start(faces, now); return "Turning it. Make a fist to let go"; }
    odd = 0;
    const k = Math.min(0.9, 0.3 + 0.2 * Math.hypot(...spin) + 0.4 * angle);                      // calm when still, quick when you move
    q = unit(mul(part(off, k), guess));
    spin = asArrow(off).map((v, i) => spin[i] + v * 0.6 * k * k / dt);
    t0 = now;
    return "Turning it. Make a fist to let go";
  }
  function start(faces, now) { q = shown = faces; spin = [0, 0, 0]; odd = 0; t0 = now; }

  // Every frame on the screen: how much to turn the model, and how much nearer or further it goes.
  function step(now, dt) {
    const on = Math.max(0, Math.min(0.1, (now - t0) / 1000)) * 0.6, k = 1 - Math.exp(-dt / 0.022);
    if (me.mode === "turn" && q) {
      const move = part(mul(mul(asTurn(spin.map((v) => v * on)), q), undo(shown)), k);
      shown = unit(mul(move, shown));
      return { turn: part(move, GAIN), zoom: 1 };
    }
    if (me.mode === "zoom") {
      const move = (span + pace * on - spanShown) * k;
      spanShown += move;
      return { turn: null, zoom: Math.exp(-0.9 * move) };
    }
    return { turn: null, zoom: 1 };
  }
  function stop() { known = []; me.picked = []; letGo(); }
  return me;
}
