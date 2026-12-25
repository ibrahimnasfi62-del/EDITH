// Builds the shape away from the page, so the window stays responsive while it works.
importScripts("geometry.js");

onmessage = async (e) => {
  try {
    const { buffer, kind } = e.data;
    if (kind === "stl" || kind === "obj") {
      const mesh = pack(kind === "stl" ? readSTL(buffer) : readOBJ(buffer), kind !== "obj");
      return postMessage({ mesh }, [mesh]);
    }
    importScripts("vendor/occt/occt-import-js.js");
    const occt = await occtimportjs({ locateFile: (n) => "vendor/occt/" + n });
    const bytes = new Uint8Array(e.data.buffer);
    // Big assemblies are built a little coarser, so they fit in memory and don't take as long.
    const how = bytes.length > 20e6 ? { linearDeflectionType: "bounding_box_ratio", linearDeflection: 0.004, angularDeflection: 0.8 } : null;
    const r = e.data.kind === "iges" ? occt.ReadIgesFile(bytes, how) : occt.ReadStepFile(bytes, how);
    if (!r.success) throw new Error("The file couldn't be read as " + e.data.kind.toUpperCase() + ".");
    const from = [];                                   // which assembly each mesh sits in
    const walk = (node, path, above) => {
      const here = path + "/" + (node.name || ""), kids = node.children || [];
      const alone = node.meshes.length === 1 && !kids.length;         // a node with one mesh is that part itself
      for (const i of node.meshes) from[i] = { group: alone ? above : here, name: node.name };
      kids.forEach((k, i) => walk(k, here + "#" + i, here));
    };
    walk(r.root, "", "");
    const plain = /^(solid|compound|shell|body|mesh|nauo\d*)?[\s_]*\d*$/i;
    const meshes = r.meshes.map((m, i) => ({
      name: plain.test(m.name || "") ? (from[i] || {}).name || m.name : m.name,
      group: (from[i] || {}).group,
      position: new Float32Array(m.attributes.position.array),
      normal: m.attributes.normal ? new Float32Array(m.attributes.normal.array) : null,
      index: new Uint32Array(m.index.array),
      color: m.color || null,
      faces: (m.brep_faces || []).filter((f) => f.color).map((f) => ({ first: f.first, last: f.last, color: f.color })),
    }));
    const mesh = pack(meshes.filter((m) => m.index.length), true);
    postMessage({ mesh }, [mesh]);
  } catch (err) {
    postMessage({ error: String(err.message || err) });
  }
};
