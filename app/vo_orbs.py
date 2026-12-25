"""Alternative orb designs (variant 1-4). Each draws a circle of diameter `size` centred on (cx, cy); t is time in seconds, active = listening/thinking."""
import math

import vo_gfx as gfx

A = gfx.argb


def _clip(cv, cx, cy, r):
    p = cv.path_ellipse(cx - r, cy - r, 2 * r, 2 * r)
    cv.clip_path(p)
    return p


def _blob(cv, x, y, rx, ry, rgb, a):
    cv.radial_fill_ellipse(x, y, rx, ry, [(0.0, A(rgb[0], rgb[1], rgb[2], 0.0)), (0.6, A(rgb[0], rgb[1], rgb[2], a * 0.5)), (1.0, A(rgb[0], rgb[1], rgb[2], a))])


def aurora(cv, cx, cy, size, t, active):
    """Dark sphere with slow drifting teal / violet / pink light."""
    r = size / 2.0
    p = _clip(cv, cx, cy, r)
    cv.fill_ellipse(cx - r, cy - r, 2 * r, 2 * r, A(14, 16, 40, 1.0))
    s = 1.0 if active else 0.25
    for i, (rgb, a) in enumerate((((40, 220, 200), 0.95), ((150, 90, 255), 0.95), ((255, 90, 170), 0.85))):
        ang = t * 0.9 * s + i * 2.1
        _blob(cv, cx + math.cos(ang) * r * 0.45, cy + math.sin(ang * 1.3) * r * 0.4, r * 0.85, r * 0.7, rgb, a)
    cv.radial_fill_ellipse(cx - 0.2 * r, cy - 0.5 * r, 0.65 * r, 0.35 * r, [(0.0, A(255, 255, 255, 0.0)), (1.0, A(255, 255, 255, 0.35))])
    cv.clip_reset()
    cv.del_path(p)
    cv.stroke_ellipse(cx - r + .3, cy - r + .3, 2 * r - .6, 2 * r - .6, A(255, 255, 255, 0.25), 0.6)


def bead(cv, cx, cy, size, t, active):
    """Clear glass bead: pale blue body, bright specular highlight and a soft bottom glow."""
    r = size / 2.0 * (1.0 + (0.03 * math.sin(t * 5) if active else 0))
    p = _clip(cv, cx, cy, r)
    cv.linear_fill_path(cv.path_ellipse(cx - r, cy - r, 2 * r, 2 * r), (cx, cy - r), (cx, cy + r), A(235, 245, 255, 1.0), A(120, 170, 235, 1.0))
    cv.radial_fill_ellipse(cx, cy + 0.75 * r, 0.9 * r, 0.5 * r, [(0.0, A(255, 255, 255, 0.0)), (1.0, A(255, 255, 255, 0.55))])
    cv.radial_fill_ellipse(cx - 0.25 * r, cy - 0.45 * r, 0.55 * r, 0.32 * r, [(0.0, A(255, 255, 255, 0.0)), (0.6, A(255, 255, 255, 0.6)), (1.0, A(255, 255, 255, 0.95))])
    cv.clip_reset()
    cv.del_path(p)
    cv.stroke_ellipse(cx - r + .3, cy - r + .3, 2 * r - .6, 2 * r - .6, A(255, 255, 255, 0.7), 0.7)


def ring(cv, cx, cy, size, t, active):
    """Minimal: a thin white ring with a centre dot that breathes (a second ring ripples out while active)."""
    r = size / 2.0
    k = 0.5 + 0.5 * math.sin(t * 3.2) if active else 0.5
    cv.stroke_ellipse(cx - r + 1, cy - r + 1, 2 * r - 2, 2 * r - 2, A(255, 255, 255, 0.9), 1.6)
    d = r * (0.34 + 0.18 * k)
    cv.fill_ellipse(cx - d, cy - d, 2 * d, 2 * d, A(255, 255, 255, 1.0))
    if active:
        q = (t * 1.1) % 1.0
        rr = r * (0.5 + 0.9 * q)
        cv.stroke_ellipse(cx - rr, cy - rr, 2 * rr, 2 * rr, A(255, 255, 255, 0.5 * (1 - q)), 1.2)


def ember(cv, cx, cy, size, t, active):
    """Warm gradient planet: amber to magenta with a soft highlight and a slow shimmer."""
    r = size / 2.0
    p = _clip(cv, cx, cy, r)
    cv.linear_fill_path(cv.path_ellipse(cx - r, cy - r, 2 * r, 2 * r), (cx - r, cy - r), (cx + r, cy + r), A(255, 190, 60, 1.0), A(220, 40, 150, 1.0))
    sh = math.sin(t * (2.2 if active else 0.6))
    _blob(cv, cx + sh * r * 0.35, cy + 0.2 * r, r * 0.7, r * 0.55, (255, 120, 60), 0.6)
    cv.radial_fill_ellipse(cx - 0.3 * r, cy - 0.5 * r, 0.6 * r, 0.35 * r, [(0.0, A(255, 255, 255, 0.0)), (1.0, A(255, 255, 255, 0.5))])
    cv.clip_reset()
    cv.del_path(p)
    cv.stroke_ellipse(cx - r + .3, cy - r + .3, 2 * r - .6, 2 * r - .6, A(255, 255, 255, 0.3), 0.6)


VARIANTS = {1: aurora, 2: bead, 3: ring, 4: ember}


def draw(cv, cx, cy, size, t, active, variant):
    VARIANTS[variant](cv, cx, cy, size, t, active)
