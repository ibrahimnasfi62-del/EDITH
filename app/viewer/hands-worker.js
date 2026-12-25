"use strict";
// Finds the hands in each camera picture. It runs beside the page, so looking for hands never holds up the 3D view.
let tracker = null;
async function make() {
  const vision = await import("./vendor/mediapipe/vision_bundle.mjs");
  const files = await vision.FilesetResolver.forVisionTasks("vendor/mediapipe");
  const settings = (delegate) => ({ baseOptions: { modelAssetPath: "vendor/mediapipe/hand_landmarker.task", delegate }, runningMode: "VIDEO", numHands: 2 });
  try { tracker = await vision.HandLandmarker.createFromOptions(files, settings("GPU")); }
  catch (err) { tracker = await vision.HandLandmarker.createFromOptions(files, settings("CPU")); }         // slower, but it works
}
const ready = make().then(() => postMessage({ ready: true }), (err) => postMessage({ error: String(err && err.message || err) }));
onmessage = async ({ data }) => {
  await ready;
  if (!tracker) { data.picture.close(); return; }
  let found = null;
  try {
    const f = tracker.detectForVideo(data.picture, data.t);
    found = { landmarks: f.landmarks, worldLandmarks: f.worldLandmarks, handednesses: f.handednesses };
  } catch (err) { postMessage({ error: String(err && err.message || err) }); }
  data.picture.close();
  postMessage({ found, t: data.t });
};
