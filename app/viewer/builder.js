"use strict";
const [job, atOnce] = location.hash.slice(1).split("-").map(Number);
fetch("job/" + job).then((r) => r.json()).then((info) => buildPieces(info, atOnce || 2));
