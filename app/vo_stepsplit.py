"""Cuts a big STEP assembly into smaller STEP files. Each one keeps the whole assembly structure (names, positions, colours) but
only some of the solids, so the 3D view can read them one by one and put every part back in its place."""
import os
import re

import numpy as np

_BODY = re.compile(rb"=\s*(?:MANIFOLD_SOLID_BREP|BREP_WITH_VOIDS|FACETED_BREP|SHELL_BASED_SURFACE_MODEL)\s*\(")
_TOPOLOGY = re.compile(rb"=\s*(?:MANIFOLD_SOLID_BREP|BREP_WITH_VOIDS|FACETED_BREP|SHELL_BASED_SURFACE_MODEL|ADVANCED_FACE|FACE_SURFACE|CLOSED_SHELL|"
                       rb"ORIENTED_CLOSED_SHELL|OPEN_SHELL|EDGE_CURVE|ORIENTED_EDGE|EDGE_LOOP|VERTEX_LOOP|VERTEX_POINT|FACE_BOUND|FACE_OUTER_BOUND)\s*\(")
_LIST = re.compile(rb"=\s*\w*REPRESENTATION\s*\(")           # these hold a list of items, so single items can be taken out


class _Step:
    def __init__(self, data):
        self.data = data = re.sub(rb"/\*.*?\*/", b"", data, flags=re.S)
        b = np.frombuffer(data, np.uint8)
        quoted = np.bitwise_xor.accumulate((b == 39).view(np.uint8)).astype(bool)
        self.ends = np.flatnonzero((b == 59) & ~quoted) + 1                 # every statement ends with ; outside quotes
        self.starts = np.concatenate(([0], self.ends[:-1]))
        marks = np.flatnonzero((b == 35) & ~quoted)
        del quoted
        ids = np.zeros(len(marks), np.int64)
        live, pos = np.arange(len(marks)), marks + 1
        while len(live):                                                     # the number after each #, digit by digit
            ok = pos < len(b)
            live, pos = live[ok], pos[ok]
            d = b[pos].astype(np.int64) - 48
            ok = (d >= 0) & (d <= 9)
            live, pos, d = live[ok], pos[ok], d[ok]
            ids[live] = ids[live] * 10 + d
            pos = pos + 1
        where = np.searchsorted(self.ends, marks, side="right")
        ok = where < len(self.ends)
        where, ids = where[ok], ids[ok]
        first = np.ones(len(where), bool)
        first[1:] = where[1:] != where[:-1]                                  # the first # of a statement is its own number
        self.n = len(self.ends)
        self.entity = np.zeros(self.n, bool)
        self.entity[where[first]] = True
        order = np.argsort(ids[first], kind="stable")
        known, at = ids[first][order], where[first][order]
        src, want = where[~first], ids[~first]
        k = np.minimum(np.searchsorted(known, want), len(known) - 1)
        ok = known[k] == want
        self.src, self.dst = src[ok], at[k[ok]]                             # statement src uses statement dst
        self.first_ref = np.searchsorted(self.src, np.arange(self.n + 1))
        self.number = np.zeros(self.n, np.int64)
        self.number[where[first]] = ids[first]

    def which(self, pattern):
        """Which statements are of this kind."""
        out = np.zeros(self.n, bool)
        at = np.fromiter((m.start() for m in pattern.finditer(self.data)), np.int64)
        out[np.searchsorted(self.ends, at, side="right")] = True
        return out

    def reach(self, start, seen):
        """Marks everything the statements in start use, directly or not. Returns the newly marked ones."""
        start = np.unique(start)
        start = start[~seen[start]]
        seen[start] = True
        found = [start]
        while len(start):
            a, n = self.first_ref[start], self.first_ref[start + 1] - self.first_ref[start]
            total = int(n.sum())
            if not total:
                break
            step = np.arange(total) + np.repeat(a - np.concatenate(([0], np.cumsum(n)[:-1])), n)
            start = np.unique(self.dst[step])
            start = start[~seen[start]]
            seen[start] = True
            found.append(start)
        return np.concatenate(found)


def split(path, folder, target=9_000_000):
    """Writes the pieces into folder and returns their paths, or [path] when the file can't be divided."""
    with open(path, "rb") as f:
        s = _Step(f.read())
    is_body = s.which(_BODY)
    bodies = np.flatnonzero(is_body)
    if len(bodies) < 2:
        return [path]
    length = s.ends - s.starts
    shape = np.zeros(s.n, bool)                                              # everything that belongs to some solid
    weight = [int(length[s.reach(np.array([b]), shape)].sum()) for b in bodies]
    groups, size = [], []
    for i in np.argsort(weight)[::-1]:                                       # biggest first, each into the first group with room
        g = next((g for g, w in enumerate(size) if w + weight[i] <= target), None)
        if g is None:
            groups.append([])
            size.append(0)
            g = len(groups) - 1
        groups[g].append(bodies[i])
        size[g] += weight[i]
    if len(groups) < 2:
        return [path]

    topology, lists = s.which(_TOPOLOGY), s.which(_LIST)
    frame = np.flatnonzero(s.entity & ~shape)                                # structure, colours, names, units
    out = []
    for n, group in enumerate(groups):
        keep = np.zeros(s.n, bool)
        s.reach(np.array(group), keep)
        dropped = topology & ~keep
        framed = np.zeros(s.n, bool)
        framed[frame] = True
        while True:                                                          # what points only at a missing solid goes too
            bad = dropped[s.dst] & framed[s.src] & ~lists[s.src]
            gone = np.unique(s.src[bad])
            gone = gone[framed[gone]]
            if not len(gone):
                break
            framed[gone] = False
            dropped[gone] = True
        blocked = dropped.copy()
        s.reach(np.flatnonzero(framed), blocked)                             # points and directions the structure shares with solids
        keep |= (blocked & ~dropped) | framed
        keep |= ~s.entity                                                    # header and section lines
        fix = {}
        hit = dropped[s.dst] & keep[s.src] & lists[s.src]
        for a, b in zip(s.src[hit].tolist(), s.dst[hit].tolist()):
            fix.setdefault(a, set()).add(int(s.number[b]))
        edge = np.flatnonzero(np.diff(np.concatenate(([0], keep.view(np.int8), [0]))))
        name = os.path.join(folder, "part%03d.step" % n)
        with open(name, "wb") as f:
            for a, b in zip(edge[::2].tolist(), edge[1::2].tolist()):        # runs of kept statements
                at = a
                for i in sorted(k for k in fix if a <= k < b) if fix else ():
                    f.write(s.data[s.starts[at]:s.starts[i]])
                    f.write(_without(s.data[s.starts[i]:s.ends[i]], fix[i]))
                    at = i + 1
                if at < b:
                    f.write(s.data[s.starts[at]:s.ends[b - 1]])
            f.write(b"\n")
        out.append(name)
    return out


def _without(statement, numbers):
    head, eq, body = statement.partition(b"=")
    body = re.sub(rb"#(\d+)\s*(,?)", lambda m: b"" if int(m.group(1)) in numbers else m.group(0), body)
    return head + eq + re.sub(rb",\s*\)", b")", body)
