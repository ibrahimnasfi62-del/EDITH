"use strict";
// Builds the pieces of a model that aren't done yet, a few at a time, and hands each one to EDITH. Used by the hidden page,
// and by the window itself if that page couldn't run.
async function buildPieces(info, atOnce) {
  const todo = [];
  for (let i = 0; i < info.pieces; i++) if (!info.built.includes(i) && !info.failed.includes(i)) todo.push(i);
  const work = async () => {
    while (todo.length) {
      const i = todo.shift();
      let out = new ArrayBuffer(0);
      try {
        const buf = await (await fetch(`model/${info.id}/${i}`)).arrayBuffer();
        out = await new Promise((done, fail) => {
          const w = new Worker("step-worker.js");
          w.onmessage = (e) => { w.terminate(); e.data.error ? fail(new Error(e.data.error)) : done(e.data.mesh); };
          w.onerror = (e) => { w.terminate(); fail(new Error(e.message || "stopped")); };
          w.postMessage({ buffer: buf, kind: info.kind }, [buf]);
        });
      } catch (err) { console.error("piece", i, err); }
      await fetch(`mesh/${info.id}/${i}`, { method: "POST", body: out });
    }
  };
  await Promise.all(Array.from({ length: atOnce }, work));
}
