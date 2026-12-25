"use strict";
/* The one clock for everything EDITH says on a big screen. The voice reports which letter it is at (vo_board.py: mark = [letters before this piece, letters in it, seconds it takes, seconds since it began]);
   each word appears at the moment it is said, never before. */
function spokenLine(el) {
  let words = [], mark = null, from = 0, all = true;
  return {
    /** A new message from EDITH. Call it at once: the time it carries is about now. */
    hear(b) {
      all = !b || b.state !== "playing";
      if (b && b.mark) { mark = b.mark; from = performance.now() - mark[3] * 1000; } else mark = null;
    },
    set(text) {
      let at = 0;
      words = (text || "").split(" ").filter(Boolean).map((t) => { const s = document.createElement("span"); s.textContent = t + " "; const w = { s, at }; at += t.length + 1; return w; });
      el.replaceChildren(...words.map((w) => w.s));
    },
    /** The same clock for words that are already on the page, such as a line on a card. */
    on(spans) {
      let at = 0;
      words = spans.map((s) => { const w = { s, at }; at += s.textContent.length; return w; });
    },
    frame(now) {
      const at = all ? Infinity : mark ? mark[0] + mark[1] * Math.min(1, Math.max(0, (now - from) / 1000 / Math.max(.3, mark[2]))) : -1;
      for (const w of words) w.s.classList.toggle("lit", at === Infinity || (mark && now >= from && w.at <= at));
    },
  };
}
