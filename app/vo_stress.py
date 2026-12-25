"""How a part bears a load: where the stress is and how it bends, for the 3D view. Runs as its own program (python vo_stress.py job.npz answer.npz),
so the bar never stutters while it works.

The part is filled with small cubes (cubes on the surface count for as much as is inside the part), and the cubes are solved as an elastic solid held
at some faces and pushed at others. Everything is worked out for 1 N on a material of 1 MPa stiffness: stress grows with the force, and bending with
force / stiffness, so the page can change both without asking again."""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if os.path.join(HERE, "libs") not in sys.path:
    sys.path.insert(0, os.path.join(HERE, "libs"))
import numpy as np  # noqa: E402

LAYERS = 0.55                                                # how strong the join between two printed layers is, next to the plastic itself
NU = 0.34                                                    # between metals (0.29-0.33) and plastics (0.35-0.39): it hardly changes the stress
CUBES = 32000                                                # about how many cubes a part is filled with
CORNERS = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 0], [0, 0, 1], [1, 0, 1], [0, 1, 1], [1, 1, 1]])


# ---------------------------------------------------------------- one cube
def _elastic():
    d = np.zeros((6, 6))
    d[:3, :3] = NU
    d[[0, 1, 2], [0, 1, 2]] = 1 - NU
    d[[3, 4, 5], [3, 4, 5]] = (1 - 2 * NU) / 2
    return d / ((1 + NU) * (1 - 2 * NU))


def _strain(grad):
    """How the strain follows from movement, for shape functions with these slopes (n, 3)."""
    b = np.zeros((6, 3 * len(grad)))
    for i, (x, y, z) in enumerate(grad):
        b[:, 3 * i:3 * i + 3] = [[x, 0, 0], [0, y, 0], [0, 0, z], [y, x, 0], [0, z, y], [z, 0, x]]
    return b


def _cube(side):
    """(stiffness of a cube, strain in its middle). It is nearly a cube: the sides are cut so that a whole number fits the part each way. Three extra bending shapes are added and eliminated: plain cubes are far too stiff in bending."""
    s = CORNERS * 2 - 1
    d, k = _elastic(), np.zeros((33, 33))
    for g in s / np.sqrt(3):
        t = 1 + s * g
        grad = np.stack([s[:, 0] * t[:, 1] * t[:, 2], s[:, 1] * t[:, 0] * t[:, 2], s[:, 2] * t[:, 0] * t[:, 1]], 1) / 4 / side       # /8, times 2 / side
        b = np.hstack([_strain(grad), _strain(np.diag(-4 * g / side))])
        k += b.T @ d @ b * side.prod() / 8
    whole = k[:24, :24] - k[:24, 24:] @ np.linalg.solve(k[24:, 24:], k[24:, :24])
    return (whole + whole.T) / 2, _strain(s / 4 / side)


# ---------------------------------------------------------------- filling the part with cubes
def _columns(tri, h, n, axis):
    """How full each cube is, from lines through the part along one direction."""
    u, v = (axis + 1) % 3, (axis + 2) % 3
    fine = 2                                                 # lines per cube, each way
    a, b, c = tri[:, 0], tri[:, 1], tri[:, 2]
    step, nu, nv = h[[u, v]] / fine, n[u] * fine, n[v] * fine
    shift = (0.5 + 1.37e-4, 0.5 - 2.11e-4)                   # never exactly on an edge
    area = (b[:, u] - a[:, u]) * (c[:, v] - a[:, v]) - (b[:, v] - a[:, v]) * (c[:, u] - a[:, u])
    lo = np.stack([np.ceil(tri[:, :, k].min(1) / t - s) for k, s, t in zip((u, v), shift, step)], 1).astype(int).clip(0)
    hi = np.stack([np.floor(tri[:, :, k].max(1) / t - s) for k, s, t in zip((u, v), shift, step)], 1).astype(int)
    hi = np.minimum(hi, [nu - 1, nv - 1])
    span = (hi - lo + 1).clip(0)
    count = span[:, 0] * span[:, 1]
    count[np.abs(area) < 1e-12] = 0
    cols, at, way = [], [], []
    use = np.flatnonzero(count)
    cuts = np.searchsorted(np.cumsum(count[use]), np.arange(4_000_000, count[use].sum() + 4_000_000, 4_000_000))
    for part in np.split(use, np.unique(cuts[cuts < len(use)])):                    # a few million places at a time
        who = np.repeat(part, count[part])
        i = np.arange(len(who)) - np.repeat(np.cumsum(count[part]) - count[part], count[part])
        iu, iv = lo[who, 0] + i % span[who, 0], lo[who, 1] + i // span[who, 0]
        x, y = (iu + shift[0]) * step[0], (iv + shift[1]) * step[1]
        wb = ((x - a[who, u]) * (c[who, v] - a[who, v]) - (y - a[who, v]) * (c[who, u] - a[who, u])) / area[who]
        wc = ((b[who, u] - a[who, u]) * (y - a[who, v]) - (b[who, v] - a[who, v]) * (x - a[who, u])) / area[who]
        ok = (wb >= 0) & (wc >= 0) & (wb + wc <= 1)
        who, wb, wc = who[ok], wb[ok], wc[ok]
        cols.append(iu[ok] * nv + iv[ok])
        at.append(a[who, axis] * (1 - wb - wc) + b[who, axis] * wb + c[who, axis] * wc)
        way.append(np.where(area[who] > 0, 1, -1))
    fill = np.zeros((n[u], n[v], n[axis]))
    if not cols:
        return np.moveaxis(fill, (0, 1, 2), (u, v, axis))
    cols, at, way = map(np.concatenate, (cols, at, way))
    order = np.lexsort((at, cols))
    cols, at, way = cols[order], at[order], way[order]
    start = np.r_[True, cols[1:] != cols[:-1]]
    first = np.flatnonzero(start)
    total = np.cumsum(way)
    total -= np.repeat((total - way)[first], np.diff(np.r_[first, len(cols)]))
    inside = np.r_[(total[:-1] != 0) & ~start[1:], False]    # between this crossing and the next one is solid
    z0, z1, col = at[inside] / h[axis], at[np.flatnonzero(inside) + 1] / h[axis], cols[inside]
    top = np.zeros((nu * nv, n[axis] + 1))                   # length of solid below each height, as sums
    for z, sign in ((z0, 1.0), (z1, -1.0)):
        z = z.clip(0, n[axis] - 1e-9)
        cell = z.astype(int)
        np.add.at(top, (col, cell), sign * (cell + 1 - z))
        np.add.at(top, (col, cell + 1), sign * (z - cell))
    fill = np.cumsum(top, 1)[:, :-1].reshape(n[u], fine, n[v], fine, n[axis]).mean((1, 3))
    return np.moveaxis(fill, (0, 1, 2), (u, v, axis)).clip(0, 1)


def fill_cubes(tri, h, n):
    """Three looks, along x, y and z, and the middle answer: a small hole in the surface spoils one of them only."""
    return np.median([_columns(tri, h, n, k) for k in range(3)], 0)


def _volume(tri):
    return abs(np.einsum("ij,ij->", tri[:, 0], np.cross(tri[:, 1], tri[:, 2]))) / 6


def _area(tri):
    return np.linalg.norm(np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]), axis=1) / 2


def _joined(cells, n):
    """A number for each cube: the same for cubes that touch face to face, however far along."""
    where = np.full(np.array(n) + 1, -1)
    where[tuple(cells.T)] = np.arange(len(cells))
    pairs = []
    for k in range(3):
        nxt = cells.copy()
        nxt[:, k] += 1
        j = where[tuple(nxt.T)]
        pairs.append(np.stack([np.flatnonzero(j >= 0), j[j >= 0]], 1))
    a, b = np.concatenate(pairs).T
    label = np.arange(len(cells))
    while True:
        low = np.minimum(label[a], label[b])
        new = label.copy()
        np.minimum.at(new, label[a], low)
        np.minimum.at(new, label[b], low)
        while (new[new] != new).any():
            new = new[new]
        new = new[label]
        if (new == label).all():
            return label
        label = new


# ---------------------------------------------------------------- solving
class _Level:
    """The cubes at one size. The next level has cubes twice as big, which settle the large movements quickly (multigrid)."""

    def __init__(self, cells, fill, n, k, fixed_at):
        self.cells, self.fill, self.n, self.k = cells, fill, np.array(n), k
        size = self.n + 1
        flat = lambda p: (p[..., 0] * size[1] + p[..., 1]) * size[2] + p[..., 2]
        self.flat = flat
        corners = flat(cells[:, None] + CORNERS)
        self.ids, inv = np.unique(corners, return_inverse=True)
        self.con = inv.reshape(corners.shape)
        self.pos = np.stack([self.ids // (size[1] * size[2]), self.ids // size[2] % size[1], self.ids % size[2]], 1)
        self.dof = (self.con[:, :, None] * 3 + np.arange(3)).reshape(len(cells), 24)
        self.all = self.dof.ravel()
        self.free = np.ones(len(self.ids), bool)
        self.free[fixed_at(self)] = False
        w = np.bincount(self.con.ravel(), np.repeat(fill, 8), len(self.ids))
        self.jac = np.where(self.free, 1 / w, 0)[:, None] / np.diag(k)[:3]
        self.coarse = None
        x = np.random.default_rng(1).standard_normal((len(self.ids), 3)) * self.free[:, None]
        for _ in range(10):                                  # the stiffest way it can move, for smooth()
            x = self.jac * self.times(x / np.linalg.norm(x))
        self.stiff = np.linalg.norm(x) * 1.15

    def smooth(self, u, r, turns=3):
        """Settle the small wobbles between neighbouring corners (Chebyshev steps, aimed at the stiff end)."""
        top, low = self.stiff, self.stiff / 8
        mid, half = (top + low) / 2, (top - low) / 2
        left = r if u is None else r - self.times(u)
        rho, d = half / mid, self.jac * left / mid
        u = d.copy() if u is None else u + d
        for _ in range(turns - 1):
            left = left - self.times(d)
            new = 1 / (2 * mid / half - rho)
            d = new * rho * d + (2 * new / half) * self.jac * left
            rho = new
            u += d
        return u

    def times(self, u):
        f = (u.ravel()[self.dof] @ self.k) * self.fill[:, None]
        return np.bincount(self.all, f.ravel(), u.size).reshape(-1, 3) * self.free[:, None]

    def deepen(self):
        if self.free.sum() * 3 < 1500 or min(self.n) < 2 and max(self.n) < 4:
            a = np.zeros((len(self.ids) * 3,) * 2)
            np.add.at(a, (self.dof[:, :, None], self.dof[:, None, :]), self.k * self.fill[:, None, None])
            self.keep = np.flatnonzero(np.repeat(self.free, 3))
            a = a[np.ix_(self.keep, self.keep)]
            self.direct = np.linalg.inv(a + np.eye(len(a)) * np.trace(a) / max(1, len(a)) * 1e-9)
            return self
        half = self.cells // 2
        n = (self.n + 1) // 2
        key = (half[:, 0] * n[1] + half[:, 1]) * n[2] + half[:, 2]
        ids, inv = np.unique(key, return_inverse=True)
        cells = np.stack([ids // (n[1] * n[2]), ids // n[2] % n[1], ids % n[2]], 1)
        held = self.pos[~self.free]
        held = np.unique(held // 2, axis=0)

        def fixed_at(level):
            return np.flatnonzero(np.isin(level.ids, level.flat(held)))
        self.coarse = c = _Level(cells, np.bincount(inv, self.fill) / 8, n, self.k * 2, fixed_at)
        low, odd = self.pos // 2, self.pos % 2                # each corner lies on, or halfway between, corners of the big cubes
        w, at = [], []
        for d in CORNERS:
            w.append(np.where(odd == 1, 0.5, 1.0 - d).prod(1))
            at.append(c.flat(low + d))
        w, at = np.array(w).T, np.array(at).T
        found = np.searchsorted(c.ids, at).clip(0, len(c.ids) - 1)
        self.weight, self.up = w * (c.ids[found] == at), found
        c.deepen()
        return self

    def solve(self, r):
        """Roughly solve for r: a good direction to move in."""
        if self.coarse is None:
            u = np.zeros(r.size)
            u[self.keep] = self.direct @ r.ravel()[self.keep]
            return u.reshape(-1, 3)
        u = self.smooth(None, r)
        left = r - self.times(u)
        down = np.stack([np.bincount(self.up.ravel(), (self.weight * left[:, k:k + 1]).ravel(), len(self.coarse.ids)) for k in range(3)], 1)
        u += (self.coarse.solve(down * self.coarse.free[:, None])[self.up] * self.weight[:, :, None]).sum(1) * self.free[:, None]
        return self.smooth(u, r)


def _settle(level, f, close=2e-4, most=250):
    u, r = np.zeros_like(f), f * level.free[:, None]
    goal, z = np.linalg.norm(r) * close, level.solve(r)
    p, rz = z.copy(), (r * z).sum()
    for turn in range(most):
        q = level.times(p)
        a = rz / (p * q).sum()
        u += a * p
        before, r = r, r - a * q
        if np.linalg.norm(r) < goal:
            return u, turn + 1
        z = level.solve(r)
        rz, old = (r * z).sum(), rz
        p = z + p * ((r - before) * z).sum() / old
    raise ValueError("The part is too thin or too loosely joined for me to work this out.")


# ---------------------------------------------------------------- the surface that is shown
def refine(p, extra, longest, most=250000):
    """Cut triangles until no edge is longer than this. Both sides of an edge cut it in the same place, so no gaps open. extra: values that go with the corners."""
    both = np.concatenate([p, extra], 2)
    for _ in range(12):
        side = np.linalg.norm(both[:, [1, 2, 0], :3] - both[:, :, :3], axis=2)
        long = side > longest
        if not long.any() or len(both) * 2 > most:
            break
        turn = np.where(long.sum(1) == 1, long.argmax(1), np.where(long.sum(1) == 2, ((~long).argmax(1) + 1) % 3, 0))      # the cut edges come first
        idx = (turn[:, None] + np.arange(3)) % 3
        t, n = np.take_along_axis(both, idx[:, :, None], 1), long.sum(1)
        a, b, c = t[:, 0], t[:, 1], t[:, 2]
        ab, bc, ca = (a + b) / 2, (b + c) / 2, (c + a) / 2
        put = lambda mask, *names: [np.stack([x[mask] for x in one], 1) for one in names]
        out = put(n == 0, (a, b, c)) + put(n == 1, (a, ab, c), (ab, b, c))
        out += put(n == 2, (ab, b, bc), (a, ab, bc), (a, bc, c)) + put(n == 3, (a, ab, ca), (ab, b, bc), (ca, bc, c), (ab, bc, ca))
        both = np.concatenate(out)
    return both[:, :, :3], both[:, :, 3:]


def _at_surface(points, level, stress, h):
    """The stress on the surface, from the cubes around each point: a flat trend is fitted through them, as bending stress is highest right at the skin."""
    size = level.n + 6
    where = np.full(size, -1)
    good = getattr(level, "shape", level.fill) > 0.45       # by how full the cube is, not how stiff
    where[tuple((level.cells[good] + 3).T)] = np.flatnonzero(good)
    around = np.stack(np.meshgrid(*[np.arange(-1, 3)] * 3, indexing="ij"), -1).reshape(-1, 3)
    out = np.zeros((len(points), 6))
    for s in range(0, len(points), 20000):
        p = points[s:s + 20000] / h
        base = np.floor(p - 0.5).astype(int)
        cell = base[:, None] + around
        who = where[tuple((cell + 3).clip(0, size - 1).transpose(2, 0, 1))]
        away = cell + 0.5 - p[:, None]
        w = np.exp(-(away ** 2).sum(2) / 1.6) * (who >= 0)
        one = np.concatenate([np.ones((*w.shape, 1)), away], 2)
        m = np.einsum("ik,ika,ikb->iab", w, one, one)
        m[:, [1, 2, 3], [1, 2, 3]] += 0.02 * w.sum(1)[:, None] + 1e-9
        m[:, 0, 0] += 1e-9
        rhs = np.einsum("ik,ika,ikc->iac", w, one, stress[who])
        out[s:s + 20000] = np.linalg.solve(m, rhs)[:, 0]
    return out


def _mises(s):
    x, y, z, xy, yz, zx = s.T
    return np.sqrt(np.maximum(0, ((x - y) ** 2 + (y - z) ** 2 + (z - x) ** 2) / 2 + 3 * (xy ** 2 + yz ** 2 + zx ** 2)))


def _dots(tri, step):
    """Points spread evenly over these triangles, with the area each stands for."""
    p, _ = refine(tri, np.zeros((len(tri), 3, 0)), step, 400000)
    return p.mean(1), _area(p)


def walls_share(tri, h, n, fill, wall):
    """How much of each cube's material is wall: within `wall` mm of the outside. The rest is infill."""
    out = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    if np.einsum("ij,ij->", tri[:, 0], out) < 0:             # wound inside out
        out = -out
    step = min(h.min() * 0.6, wall)
    both = np.repeat((out / np.maximum(np.linalg.norm(out, axis=1), 1e-20)[:, None])[:, None], 3, 1)
    p, away = refine(tri, both, step, 400000)
    at, away, area = p.mean(1), away.mean(1), _area(p)
    deep = max(2, int(np.ceil(wall / step)))
    shell = np.zeros(int(n.prod()))
    for k in range(deep):                                    # walk inwards from the surface, leaving the wall's volume behind
        cell = np.floor((at - away * (wall * (k + 0.5) / deep)) / h).astype(int).clip(0, n - 1)
        shell += np.bincount(np.ravel_multi_index(cell.T, n), area * wall / deep, len(shell))
    return np.clip(shell.reshape(n) / np.maximum(fill * h.prod(), 1e-12), 0, 1)


def test(tri, held, pushed, way, cubes=CUBES, normals=None, infill=100, wall=0.8):
    """tri (n, 3, 3) in mm, held and pushed: numbers of triangles, way: the direction of the force. Everything returned is for 1 N and 1 MPa:
    pos, nor, move (n, 3, 3), stress (n, 3), peak: the highest stress that isn't just a sharp corner, where: that place.
    A print with less than 100% infill is solid only for `wall` mm in from the outside."""
    tri = np.asarray(tri, float)
    way = np.asarray(way, float) / np.linalg.norm(way)
    low = tri.min((0, 1))
    tri = tri - low
    box, volume = tri.max((0, 1)), _volume(tri)
    if min(box) <= 0 or volume < 1e-6 * box.prod():
        raise ValueError("This part is only a surface, not a solid, so I can't test it.")
    size = max((volume / cubes) ** (1 / 3), box.max() / 400)
    n = np.round(box / size).astype(int).clip(3)
    h = box / n
    size = h.prod() ** (1 / 3)
    stiff, bend = _cube(h)
    fill = fill_cubes(tri, h, n)
    if fill.sum() * h.prod() < 0.5 * volume:
        raise ValueError("This part isn't a closed solid, so I can't test it.")
    cells = np.argwhere(fill > 0.08)
    joined = _joined(cells, n)

    def nearest(points):
        """For each point on the surface, the cube behind it."""
        grid = np.full(n + 4, -1)
        grid[tuple((cells + 2).T)] = np.arange(len(cells))
        base = np.floor(points / h).astype(int).clip(0, n - 1)
        around = np.stack(np.meshgrid(*[np.arange(-1, 2)] * 3, indexing="ij"), -1).reshape(-1, 3)
        near = base[:, None] + around
        who = grid[tuple((near + 2).transpose(2, 0, 1))]
        far = np.linalg.norm(near + 0.5 - points[:, None] / h, axis=2) + np.where(who < 0, 99, 0)
        best = far.argmin(1)
        return np.take_along_axis(who, best[:, None], 1)[:, 0]
    hp, _ = _dots(tri[held], h.min() * 0.6)
    pp, pa = _dots(tri[pushed], h.min() * 0.6)
    hc, pc = nearest(hp), nearest(pp)
    hp, hc, pp, pa, pc = hp[hc >= 0], hc[hc >= 0], pp[pc >= 0], pa[pc >= 0], pc[pc >= 0]
    if not len(hp) or not len(pp):
        raise ValueError("That face is too thin for me to test. Pick a bigger one.")
    keep = np.isin(joined, np.unique(joined[hc]))
    if not keep[pc].all():
        raise ValueError("The face you push isn't connected to the face that is held.")
    new = np.cumsum(keep) - 1
    cells, hc, pc = cells[keep], new[hc], new[pc]

    def corner(level, points, cube):                         # the corner of its cube closest to each point
        far = np.linalg.norm((level.cells[cube][:, None] + CORNERS) * h - points[:, None], axis=2)
        return level.con[cube, far.argmin(1)]
    firm = fill                                              # how stiff each cube is: walls are solid, infill much less so
    if infill < 100:
        part = walls_share(tri, h, n, fill, wall)
        firm = fill * (part + (1 - part) * max(0.02, (max(infill, 0) / 100) ** 1.5))
    level = _Level(cells, firm[tuple(cells.T)], n, stiff, lambda lv: np.unique(corner(lv, hp, hc))).deepen()
    level.shape = fill[tuple(cells.T)]
    f = np.zeros((len(level.ids), 3))
    inside = (pp / h - level.cells[pc]).clip(0, 1)
    w = np.where(CORNERS[None] == 1, inside[:, None], 1 - inside[:, None]).prod(2) * (pa / pa.sum())[:, None]
    f += np.bincount(level.con[pc].ravel(), w.ravel(), len(f))[:, None] * way
    loose = np.asarray(level.free, float).reshape(len(f), -1)
    if (np.abs(f) * loose).sum() < 0.02 * np.abs(f).sum():          # nearly all of it lands on corners that can't move
        raise ValueError("You're pushing on a face that is held. Pick another one.")
    u, turns = _settle(level, f)
    stress = (u.ravel()[level.dof] @ (_elastic() @ bend).T)

    if normals is None:
        c = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
        normals = np.repeat((c / np.maximum(np.linalg.norm(c, axis=1), 1e-20)[:, None])[:, None], 3, 1)
    pos, nor = refine(tri, np.asarray(normals, float), size * 1.6)
    flat = pos.reshape(-1, 3)
    points, back = np.unique(np.round(flat / (size * 1e-3)).astype(np.int64), axis=0, return_inverse=True)
    points, back = points * size * 1e-3, back.ravel()
    tensor = _at_surface(points, level, stress, h)
    s = _mises(tensor)
    cube = nearest_kept(points, level, n, h)
    inside = (points / h - level.cells[cube]).clip(-0.5, 1.5)
    w = np.where(CORNERS[None] == 1, inside[:, None], 1 - inside[:, None]).prod(2)
    move = (u[level.con[cube]] * w[:, :, None]).sum(1)
    # the peak: a held or pushed edge, or a sharp inner corner, has endless stress on paper, so the very last bit of surface isn't believed
    area = np.bincount(back, np.repeat(_area(pos), 3) / 3, len(points))
    skip = min(4 * size ** 2, 0.004 * area.sum())
    touched = np.zeros(level.n + 5, bool)                    # what is within two cubes of a held or pushed face
    spots = np.floor(np.concatenate([hp, pp]) / h).astype(int).clip(0, level.n - 1) + 2
    for d in np.stack(np.meshgrid(*[np.arange(-1, 2)] * 3, indexing="ij"), -1).reshape(-1, 3):
        touched[tuple((spots + d).T)] = True
    sharp = touched[tuple((np.floor(points / h).astype(int).clip(0, level.n - 1) + 2).T)]
    away = area.copy()
    if area[~sharp].sum() > 0.2 * area.sum():
        away[sharp] = 0

    def highest(v):
        """The highest of v over the surface that is believable, and where."""
        order = np.argsort(-v)
        order = order[away[order] > 0]
        top = order[min(np.searchsorted(np.cumsum(away[order]), skip), len(order) - 1)]
        every = np.argsort(-v)                               # but if it is far higher by the hold, as with a push right beside it, it can't be ignored
        near = every[min(np.searchsorted(np.cumsum(area[every]), skip), len(every) - 1)]
        return (float(v[near]) / 1.5, points[near]) if v[near] / 1.5 > v[top] else (float(v[top]), points[top])
    peak, spot = highest(s)
    layers = []                                              # the same, if it were printed with its layers stacked along x, y or z
    for k, shear in enumerate(((3, 5), (3, 4), (4, 5))):
        apart = np.sqrt(np.maximum(tensor[:, k], 0) ** 2 + (tensor[:, list(shear)] ** 2).sum(1))     # what pulls one layer off the next
        layers.append(highest(np.maximum(s, apart / LAYERS))[0])
    return {"pos": pos + low, "nor": nor, "move": move[back].reshape(pos.shape), "stress": s[back].reshape(pos.shape[:2]), "peak": peak, "layers": np.array(layers),
            "where": spot + low, "most": float(np.quantile(np.linalg.norm(move, axis=1), 0.995)), "h": float(size), "cubes": len(cells), "turns": turns, "volume": volume}


WALLS, INFILLS, LINE = (2, 3, 4, 6), (10, 15, 25, 40, 60, 100), 0.42          # LINE: one wall of a 0.4 mm nozzle


def plastic(tri, walls, infill, cubes=24000):
    """How much material a print of this takes, in mm3."""
    tri = np.asarray(tri, float)
    tri = tri - tri.min((0, 1))
    box = tri.max((0, 1))
    size = max((_volume(tri) / cubes) ** (1 / 3), box.max() / 400)
    n = np.round(box / size).astype(int).clip(3)
    h = box / n
    fill = fill_cubes(tri, h, n)
    part = walls_share(tri, h, n, fill, walls * LINE)
    return float((fill * (part + (1 - part) * infill / 100)).sum() * h.prod())


def lightest(tri, held, pushed, way, most, ups, normals=None, cubes=12000):
    """The settings using the least material that are strong enough (the peak for 1 N stays at or under `most`), and which way up to print it.
    ups: the directions that could point up on the printer, the one you'd rather have first. Anything with fewer walls and less infill than
    one that failed isn't tried."""
    ups = np.asarray(ups, float)

    def measure(walls, infill):
        return test(tri, held, pushed, way, cubes, normals, infill, walls * LINE)["layers"]
    full = measure(2, 100)
    each = (ups ** 2) @ full                                  # the peak for each way up: printed layers are weakest pulled apart
    up = int(np.flatnonzero(each <= each.min() * 1.05)[0])
    at = lambda layers: float(ups[up] ** 2 @ layers)
    out = {"solid": plastic(tri, 2, 100), "up": up, "walls": 2, "infill": 100, "layers": full.tolist(), "enough": at(full) <= most}
    out["volume"] = out["solid"]
    if not out["enough"]:
        return out
    failed = []
    for volume, walls, infill in sorted(((plastic(tri, w, i), w, i) for w in WALLS for i in INFILLS if i < 100)):
        if volume >= out["solid"] or any(walls <= w and infill <= i for w, i in failed):
            continue
        layers = measure(walls, infill)
        if at(layers) <= most:
            return dict(out, walls=walls, infill=infill, volume=volume, layers=layers.tolist())
        failed.append((walls, infill))
    return out


def nearest_kept(points, level, n, h):
    """The cube at each point of the surface, or the closest one still there."""
    grid = np.full(np.array(n) + 6, -1)
    grid[tuple((level.cells + 3).T)] = np.arange(len(level.cells))
    around = np.stack(np.meshgrid(*[np.arange(-2, 3)] * 3, indexing="ij"), -1).reshape(-1, 3)
    own = np.floor(points / h).astype(int).clip(0, n - 1)
    out = grid[tuple((own + 3).T)]
    lost = np.flatnonzero(out < 0)
    for some in np.array_split(lost, len(lost) // 20000 + 1):
        p, near = points[some] / h, own[some][:, None] + around
        who = grid[tuple((near + 3).transpose(2, 0, 1))]
        far = np.maximum(np.abs(near + 0.5 - p[:, None]) - 0.5, 0).sum(2) + np.where(who < 0, 99, 0)
        out[some] = np.take_along_axis(who, far.argmin(1)[:, None], 1)[:, 0]
    return out.clip(0)


def main(job, answer):
    d = np.load(job)
    try:
        normals = d["normals"] if "normals" in d.files else None
        if "most" in d.files:                                # "make it hold this": look for the lightest settings
            out = {"found": json.dumps(lightest(d["tri"], d["held"], d["pushed"], d["way"], float(d["most"]), d["ups"], normals))}
        else:
            out = test(d["tri"], d["held"], d["pushed"], d["way"], normals=normals, infill=float(d["infill"]), wall=float(d["wall"]))
            out = {k: (v.astype(np.float32) if isinstance(v, np.ndarray) else v) for k, v in out.items()}
    except ValueError as exc:
        out = {"error": str(exc)}
    except MemoryError:
        out = {"error": "This part is too big for me to test right now."}
    np.savez(answer + ".new.npz", **out)
    os.replace(answer + ".new.npz", answer)


if __name__ == "__main__":
    main(*sys.argv[1:3])
