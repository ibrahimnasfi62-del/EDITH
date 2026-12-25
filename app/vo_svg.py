"""Draw simple SVG icon paths (M L H V C Z, absolute) with the GDI+ canvas. The icons are our own."""
import re

import vo_gfx as gfx

# our own pencil: the outline, then two holes (the body and the gap under the rubber)
PENCIL = ("M13 2C13.6 1.4 14.4 1.4 15 2L18 5C18.6 5.6 18.6 6.4 18 7L7 18L2 18L2 13Z"
          "M11.5 6.3L4 13.8L4 16L6.2 16L13.7 8.5Z"
          "M14 3.8L12.9 4.9L15.1 7.1L16.2 6Z")
PENCIL_BOX = (0, 0, 20, 20)              # x, y, w, h of the icon in its own drawing

_TOK = re.compile(r"([MLHVCZ])|(-?\d*\.?\d+(?:e-?\d+)?)")


def draw(cv, d, box, x, y, size, color):
    """Fill the path `d` (source coordinates) so its box lands at (x, y) with the given size (logical units)."""
    bx, by, bw, bh = box
    k = size / float(max(bw, bh))
    toks = [(m.group(1), m.group(2)) for m in _TOK.finditer(d)]
    p = cv.new_path()
    cur = (0.0, 0.0)
    i = 0
    cmd = None
    nums = []

    def pt(a, b):
        return (x + (a - bx) * k, y + (b - by) * k)

    def flush():
        nonlocal cur
        if cmd is None:
            return
        if cmd == "M":
            gfx.gp.GdipStartPathFigure(p)
            cur = pt(nums[0], nums[1])
        elif cmd == "L":
            n = pt(nums[0], nums[1])
            gfx.gp.GdipAddPathLine(p, cur[0], cur[1], n[0], n[1])
            cur = n
        elif cmd == "H":
            n = (x + (nums[0] - bx) * k, cur[1])
            gfx.gp.GdipAddPathLine(p, cur[0], cur[1], n[0], n[1])
            cur = n
        elif cmd == "V":
            n = (cur[0], y + (nums[0] - by) * k)
            gfx.gp.GdipAddPathLine(p, cur[0], cur[1], n[0], n[1])
            cur = n
        elif cmd == "C":
            a, b, c2 = pt(nums[0], nums[1]), pt(nums[2], nums[3]), pt(nums[4], nums[5])
            gfx.gp.GdipAddPathBezier(p, cur[0], cur[1], a[0], a[1], b[0], b[1], c2[0], c2[1])
            cur = c2
        elif cmd == "Z":
            gfx.gp.GdipClosePathFigure(p)

    need = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "Z": 0}
    for c, n in toks:
        if c:
            if cmd == "Z" or (cmd and not nums and need[cmd] == 0):
                pass
            cmd, nums = c, []
            if c == "Z":
                flush()
        else:
            nums.append(float(n))
            if len(nums) == need[cmd]:
                flush()
                if cmd == "M":
                    cmd = "L"                      # extra pairs after a move are lines
                nums = []
    cv.fill_path(p, color)
    cv.del_path(p)
