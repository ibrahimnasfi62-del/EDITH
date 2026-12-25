"""Print check for one part of a model: how thick it is everywhere, for the 3D view to colour thin walls and overhangs."""
import numpy as np

import vo_stress


def thickness(tri, normals=None, spots=5000):
    """Cut the surface into small pieces and measure, from the middle of each, straight in to the other side.
    Returns (pieces (n, 3, 3), their normals (n, 3, 3), thickness in mm (n,))."""
    tri = np.asarray(tri, float)
    area = vo_stress._area(tri).sum()
    if normals is None:
        c = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
        normals = np.repeat((c / np.maximum(np.linalg.norm(c, axis=1), 1e-20)[:, None])[:, None], 3, 1)
    pos, nor = vo_stress.refine(tri, np.asarray(normals, float), max(0.6, (area / spots) ** 0.5 * 2), 60000)
    a, e1, e2 = tri[:, 0], tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]
    face = np.cross(pos[:, 1] - pos[:, 0], pos[:, 2] - pos[:, 0])
    face /= np.maximum(np.linalg.norm(face, axis=1), 1e-20)[:, None]
    if np.einsum("ij,ij->", tri[:, 0], np.cross(tri[:, 1], tri[:, 2])) < 0:      # wound inside out
        face = -face
    mid = pos.mean(1)
    few = np.arange(0, len(mid), max(1, len(mid) * len(tri) // 60_000_000 + 1))  # a very fine model: measure every so many, and share
    deep = np.full(len(few), np.inf)
    for s in range(0, len(few), max(1, 4_000_000 // len(tri))):
        i = few[s:s + max(1, 4_000_000 // len(tri))]
        d = -face[i][:, None]                                                    # straight in
        o = mid[i][:, None] + d * 1e-3
        p = np.cross(d, e2[None])
        det = (p * e1[None]).sum(2)
        inv = 1 / np.where(np.abs(det) < 1e-12, np.inf, det)
        t = o - a[None]
        u = (t * p).sum(2) * inv
        q = np.cross(t, e1[None])
        v = (d * q).sum(2) * inv
        w = (e2[None] * q).sum(2) * inv
        hit = (np.abs(det) >= 1e-12) & (u >= -1e-6) & (v >= -1e-6) & (u + v <= 1 + 1e-6) & (w > 0)
        deep[s:s + len(i)] = np.where(hit, w, np.inf).min(1) + 1e-3
    step = len(few) and (few[1] - few[0] if len(few) > 1 else len(mid))
    return pos, nor, deep[np.minimum(np.arange(len(mid)) // step, len(deep) - 1)]
