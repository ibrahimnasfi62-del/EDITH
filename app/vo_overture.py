"""Extra buildings for the 3D map, for places where OpenStreetMap has few: Overture Maps (free, no key), which adds buildings
traced from satellite pictures. Read straight out of one big PMTiles file: only the small pieces around the place are downloaded.
Credit shown on the card: (c) OpenStreetMap contributors, Overture Maps Foundation."""
import gzip
import json
import os
import struct
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(HERE, "tiles")
CATALOG = "https://stac.overturemaps.org/catalog.json"
FILE = "https://tiles.overturemaps.org/%s/buildings.pmtiles"
UA = {"User-Agent": "EDITH/1.0 (local desktop app)"}
_MEM = {}       # release, header and directories, kept while the app runs


def _get(url, start=None, length=None):
    headers = dict(UA)
    if start is not None:
        headers["Range"] = "bytes=%d-%d" % (start, start + length - 1)
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=8) as r:
        if start is not None and r.status != 206:
            raise OSError("the server ignored the range")        # never pull the whole file
        return r.read()


def _release():
    """The newest release (old ones are removed after a while), looked up once a day."""
    have = _MEM.get("release")
    if not have or time.time() - have[1] > 86400:
        have = _MEM["release"] = (json.loads(_get(CATALOG))["latest"], time.time())
    return have[0]


def _varints(data):
    n = shift = 0
    for byte in data:
        n |= (byte & 0x7f) << shift
        if byte & 0x80:
            shift += 7
        else:
            yield n
            n = shift = 0


def directory(raw):
    """A PMTiles directory -> [(tile id, run length, length, offset)]."""
    it = _varints(gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw)
    n = next(it)
    ids, last = [], 0
    for _ in range(n):
        last += next(it)
        ids.append(last)
    runs = [next(it) for _ in range(n)]
    lengths = [next(it) for _ in range(n)]
    offsets = []
    for i in range(n):
        value = next(it)
        offsets.append(offsets[i - 1] + lengths[i - 1] if value == 0 and i else value - 1)
    return list(zip(ids, runs, lengths, offsets))


def tile_id(z, x, y):
    """Where a tile sits along the Hilbert curve PMTiles sorts by."""
    d, s = ((1 << (2 * z)) - 1) // 3, (1 << z) >> 1
    while s:
        rx, ry = 1 if x & s else 0, 1 if y & s else 0
        d += s * s * ((3 * rx) ^ ry)
        x, y = x & (s - 1), y & (s - 1)
        if not ry:
            if rx:
                x, y = s - 1 - x, s - 1 - y
            x, y = y, x
        s >>= 1
    return d


def tile(z, x, y):
    """One building tile as vector-tile bytes (b"" if there is nothing there). Saved on disk."""
    path = os.path.join(CACHE, "b%d_%d_%d.pbf" % (z, x, y))
    if os.path.isfile(path):
        with open(path, "rb") as f:
            return f.read()
    url = FILE % _release()
    if _MEM.get("url") != url:
        head = _get(url, 0, 127)
        if head[:7] != b"PMTiles":
            raise OSError("not a PMTiles file")
        root_at, root_len, _, _, leaf_at, _, data_at, _ = struct.unpack("<8Q", head[8:72])
        _MEM.update(url=url, leaf_at=leaf_at, data_at=data_at, root=directory(_get(url, root_at, root_len)), leaves={})
    want, entries, data = tile_id(z, x, y), _MEM["root"], b""
    for _ in range(4):                                             # root, then at most a few levels of leaf directories
        lo, hi = 0, len(entries)
        while lo < hi:
            mid = (lo + hi) // 2
            lo, hi = (mid + 1, hi) if entries[mid][0] <= want else (lo, mid)
        if not lo:
            break
        first, run, length, offset = entries[lo - 1]
        if run == 0:
            if offset not in _MEM["leaves"]:
                _MEM["leaves"][offset] = directory(_get(url, _MEM["leaf_at"] + offset, length))
            entries = _MEM["leaves"][offset]
            continue
        if want - first < run:
            data = _get(url, _MEM["data_at"] + offset, length)
        break
    os.makedirs(CACHE, exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)
    return data
