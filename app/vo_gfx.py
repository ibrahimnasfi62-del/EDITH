"""GDI+ (flat API through ctypes) wrapper: anti-aliased shapes, gradients and text drawn into a
premultiplied 32-bit bitmap that backs a per-pixel-alpha layered window."""
import ctypes
from ctypes import wintypes as wt

gp = ctypes.WinDLL("gdiplus", use_last_error=True)

c_float, c_int, c_uint, c_void_p = ctypes.c_float, ctypes.c_int, ctypes.c_uint, ctypes.c_void_p
PixelFormat32bppPARGB = 0x000E200B

_token = ctypes.c_size_t(0)


NOTCH_JOIN = 12          # the size of the small curve that runs into the screen edge

class _StartupInput(ctypes.Structure):
    _fields_ = [("GdiplusVersion", wt.UINT), ("DebugEventCallback", c_void_p),
                ("SuppressBackgroundThread", wt.BOOL), ("SuppressExternalCodecs", wt.BOOL)]


class RectF(ctypes.Structure):
    _fields_ = [("x", c_float), ("y", c_float), ("w", c_float), ("h", c_float)]


class PointF(ctypes.Structure):
    _fields_ = [("x", c_float), ("y", c_float)]


class GUID(ctypes.Structure):
    _fields_ = [("a", wt.DWORD), ("b", wt.WORD), ("c", wt.WORD), ("d", ctypes.c_ubyte * 8)]


def _sig(name, argtypes):
    f = getattr(gp, name)
    f.argtypes = argtypes
    f.restype = c_int
    return f


P = ctypes.POINTER
_sig("GdiplusStartup", [P(ctypes.c_size_t), P(_StartupInput), c_void_p])
_sig("GdipCreateBitmapFromScan0", [c_int, c_int, c_int, c_int, c_void_p, P(c_void_p)])
_sig("GdipGetImageGraphicsContext", [c_void_p, P(c_void_p)])
_sig("GdipDeleteGraphics", [c_void_p])
_sig("GdipDisposeImage", [c_void_p])
_sig("GdipSetSmoothingMode", [c_void_p, c_int])
_sig("GdipSetTextRenderingHint", [c_void_p, c_int])
_sig("GdipSetPixelOffsetMode", [c_void_p, c_int])
_sig("GdipSetInterpolationMode", [c_void_p, c_int])
_sig("GdipGraphicsClear", [c_void_p, c_uint])
_sig("GdipResetWorldTransform", [c_void_p])
_sig("GdipScaleWorldTransform", [c_void_p, c_float, c_float, c_int])
_sig("GdipTranslateWorldTransform", [c_void_p, c_float, c_float, c_int])
_sig("GdipRotateWorldTransform", [c_void_p, c_float, c_int])
_sig("GdipSaveGraphics", [c_void_p, P(c_uint)])
_sig("GdipRestoreGraphics", [c_void_p, c_uint])
_sig("GdipFillPolygon", [c_void_p, c_void_p, P(PointF), c_int, c_int])
_sig("GdipCreatePath", [c_int, P(c_void_p)])
_sig("GdipDeletePath", [c_void_p])
_sig("GdipClonePath", [c_void_p, c_void_p])
_sig("GdipStartPathFigure", [c_void_p])
_sig("GdipClosePathFigure", [c_void_p])
_sig("GdipAddPathArc", [c_void_p, c_float, c_float, c_float, c_float, c_float, c_float])
_sig("GdipAddPathLine", [c_void_p, c_float, c_float, c_float, c_float])
_sig("GdipAddPathEllipse", [c_void_p, c_float, c_float, c_float, c_float])
_sig("GdipCreateSolidFill", [c_uint, P(c_void_p)])
_sig("GdipDeleteBrush", [c_void_p])
_sig("GdipSetSolidFillColor", [c_void_p, c_uint])
_sig("GdipFillPath", [c_void_p, c_void_p, c_void_p])
_sig("GdipFillEllipse", [c_void_p, c_void_p, c_float, c_float, c_float, c_float])
_sig("GdipFillRectangle", [c_void_p, c_void_p, c_float, c_float, c_float, c_float])
_sig("GdipCreatePen1", [c_uint, c_float, c_int, P(c_void_p)])
_sig("GdipDeletePen", [c_void_p])
_sig("GdipSetPenLineCap197819", [c_void_p, c_int, c_int, c_int])
_sig("GdipAddPathBezier", [c_void_p, c_float, c_float, c_float, c_float, c_float, c_float, c_float, c_float])
_sig("GdipCreatePen2", [c_void_p, c_float, c_int, P(c_void_p)])
_sig("GdipSetPenLineJoin", [c_void_p, c_int])
_sig("GdipDrawPath", [c_void_p, c_void_p, c_void_p])
_sig("GdipDrawEllipse", [c_void_p, c_void_p, c_float, c_float, c_float, c_float])
_sig("GdipDrawLine", [c_void_p, c_void_p, c_float, c_float, c_float, c_float])
_sig("GdipCreateLineBrush", [P(PointF), P(PointF), c_uint, c_uint, c_int, P(c_void_p)])
_sig("GdipCreatePathGradientFromPath", [c_void_p, P(c_void_p)])
_sig("GdipSetPathGradientCenterColor", [c_void_p, c_uint])
_sig("GdipSetPathGradientSurroundColorsWithCount", [c_void_p, P(c_uint), P(c_int)])
_sig("GdipSetPathGradientCenterPoint", [c_void_p, P(PointF)])
_sig("GdipSetPathGradientPresetBlend", [c_void_p, P(c_uint), P(c_float), c_int])
_sig("GdipSetClipPath", [c_void_p, c_void_p, c_int])
_sig("GdipResetClip", [c_void_p])
_sig("GdipCreateFontFamilyFromName", [wt.LPCWSTR, c_void_p, P(c_void_p)])
_sig("GdipDeleteFontFamily", [c_void_p])
_sig("GdipCreateFont", [c_void_p, c_float, c_int, c_int, P(c_void_p)])
_sig("GdipDeleteFont", [c_void_p])
_sig("GdipStringFormatGetGenericTypographic", [P(c_void_p)])
_sig("GdipCreateStringFormat", [c_int, wt.WORD, P(c_void_p)])
_sig("GdipDeleteStringFormat", [c_void_p])
_sig("GdipSetStringFormatFlags", [c_void_p, c_int])
_sig("GdipMeasureString", [c_void_p, wt.LPCWSTR, c_int, c_void_p, P(RectF), c_void_p, P(RectF),
                           P(c_int), P(c_int)])
_sig("GdipDrawString", [c_void_p, wt.LPCWSTR, c_int, c_void_p, P(RectF), c_void_p, c_void_p])
_sig("GdipSaveImageToFile", [c_void_p, wt.LPCWSTR, P(GUID), c_void_p])

_started = False


def start():
    global _started
    if _started:
        return
    inp = _StartupInput(1, None, False, False)
    gp.GdiplusStartup(ctypes.byref(_token), ctypes.byref(inp), None)
    _started = True


def argb(r, g, b, a=1.0):
    """(0-255 r,g,b; 0-1 alpha) -> 0xAARRGGBB (non-premultiplied, as GDI+ expects)."""
    A = max(0, min(255, int(round(a * 255))))
    return (A << 24) | (max(0, min(255, int(r))) << 16) | (max(0, min(255, int(g))) << 8) | \
        max(0, min(255, int(b)))


def mix(c1, c2, t):
    return tuple(c1[i] + (c2[i] - c1[i]) * t for i in range(3))


class Canvas:
    """A premultiplied bitmap + a Graphics context scaled so callers draw in logical units."""

    def __init__(self, width_px, height_px, scale, scan0=None, stride=None):
        start()
        self.w, self.h, self.scale = width_px, height_px, scale
        self.bitmap = c_void_p()
        self.g = c_void_p()
        self._own = None
        if scan0 is None:
            self._own = (ctypes.c_ubyte * (width_px * height_px * 4))()
            scan0 = ctypes.addressof(self._own)
        self.scan0 = scan0
        gp.GdipCreateBitmapFromScan0(width_px, height_px, width_px * 4, PixelFormat32bppPARGB,
                                     scan0, ctypes.byref(self.bitmap))
        gp.GdipGetImageGraphicsContext(self.bitmap, ctypes.byref(self.g))
        gp.GdipSetSmoothingMode(self.g, 4)
        gp.GdipSetTextRenderingHint(self.g, 4)
        gp.GdipSetPixelOffsetMode(self.g, 2)
        gp.GdipSetInterpolationMode(self.g, 7)
        gp.GdipScaleWorldTransform(self.g, scale, scale, 0)
        self._fonts = {}
        self._fmt = c_void_p()
        gp.GdipStringFormatGetGenericTypographic(ctypes.byref(self._fmt))
        gp.GdipSetStringFormatFlags(self._fmt, 0x1000 | 0x0800 | 0x2000)  # no wrap, keep spaces

    def close(self):
        for fam, font in self._fonts.values():
            gp.GdipDeleteFont(font)
            gp.GdipDeleteFontFamily(fam)
        self._fonts.clear()
        gp.GdipDeleteGraphics(self.g)
        gp.GdipDisposeImage(self.bitmap)

    def draw_backdrop(self, bd, x, y, w_log, h_log):
        """Blit the top-left part of a frosted backdrop (pixels) into this canvas rectangle (logical units), pixel for pixel."""
        F = ctypes.c_float
        f = gp.GdipDrawImageRectRect
        f.argtypes = [c_void_p, c_void_p] + [F] * 8 + [ctypes.c_int] + [c_void_p] * 3
        f.restype = ctypes.c_int
        sw = float(min(bd.w, w_log * self.scale))
        sh = float(min(bd.h, h_log * self.scale))
        if sw < 1 or sh < 1:
            return
        gp.GdipSetInterpolationMode(self.g, 5)                       # nearest: the backdrop already matches the screen pixels
        f(self.g, bd.bitmap, F(x), F(y), F(sw / self.scale), F(sh / self.scale), F(0), F(0), F(sw), F(sh), 2, None, None, None)
        gp.GdipSetInterpolationMode(self.g, 7)

    def draw_canvas(self, src, x=0.0, y=0.0):
        """Copy another canvas of the same scale onto this one, pixel for pixel, with its top-left at (x, y) logical units."""
        F = ctypes.c_float
        f = gp.GdipDrawImageRectRect
        f.argtypes = [c_void_p, c_void_p] + [F] * 8 + [ctypes.c_int] + [c_void_p] * 3
        f.restype = ctypes.c_int
        gp.GdipSetInterpolationMode(self.g, 5)
        f(self.g, src.bitmap, F(x), F(y), F(src.w / self.scale), F(src.h / self.scale), F(0), F(0), F(src.w), F(src.h), 2, None, None, None)
        gp.GdipSetInterpolationMode(self.g, 7)

    # -- state --
    def clear(self):
        gp.GdipGraphicsClear(self.g, 0)

    _base = None

    def set_base_clip(self, path):
        """A clip every later clip_path / clip_reset keeps (used while the bar grows or shrinks)."""
        self.clear_base_clip()
        c = c_void_p()
        gp.GdipClonePath(path, ctypes.byref(c))
        self._base = c
        gp.GdipSetClipPath(self.g, c, 0)

    def clear_base_clip(self):
        if self._base:
            gp.GdipDeletePath(self._base)
            self._base = None

    def clip_path(self, path):
        if self._base:
            gp.GdipSetClipPath(self.g, self._base, 0)
            gp.GdipSetClipPath(self.g, path, 1)      # intersect
        else:
            gp.GdipSetClipPath(self.g, path, 0)

    def clip_reset(self):
        if self._base:
            gp.GdipSetClipPath(self.g, self._base, 0)
        else:
            gp.GdipResetClip(self.g)

    # -- paths --
    def new_path(self):
        p = c_void_p()
        gp.GdipCreatePath(0, ctypes.byref(p))
        return p

    def del_path(self, p):
        gp.GdipDeletePath(p)

    def path_ellipse(self, x, y, w, h):
        p = self.new_path()
        gp.GdipAddPathEllipse(p, x, y, w, h)
        return p

    def path_round_rect(self, x, y, w, h, r):
        p = self.new_path()
        d = r * 2
        gp.GdipAddPathArc(p, x, y, d, d, 180, 90)
        gp.GdipAddPathArc(p, x + w - d, y, d, d, 270, 90)
        gp.GdipAddPathArc(p, x + w - d, y + h - d, d, d, 0, 90)
        gp.GdipAddPathArc(p, x, y + h - d, d, d, 90, 90)
        gp.GdipClosePathFigure(p)
        return p

    def path_notch(self, x0, y0, body_w, height, shoulder):
        """The bar's shape: part of the screen's top edge, like a phone's notch. A small curve on each side runs into the edge,
        straight sides, rounded bottom corners. `shoulder` is the space kept free on each side; the body starts that far in."""
        left, right = x0 + shoulder, x0 + shoulder + body_w
        f = min(NOTCH_JOIN, shoulder, height / 2.0)
        r = min(shoulder, 24, height - f, body_w / 2.0)
        p = self.new_path()
        gp.GdipStartPathFigure(p)
        gp.GdipAddPathLine(p, left - f, y0, right + f, y0)
        gp.GdipAddPathArc(p, right, y0, 2 * f, 2 * f, 270, -90)
        gp.GdipAddPathArc(p, right - 2 * r, y0 + height - 2 * r, 2 * r, 2 * r, 0, 90)
        gp.GdipAddPathArc(p, left, y0 + height - 2 * r, 2 * r, 2 * r, 90, 90)
        gp.GdipAddPathArc(p, left - 2 * f, y0, 2 * f, 2 * f, 0, -90)
        gp.GdipClosePathFigure(p)
        return p

    def path_side_notch(self, y_body, body_h, depth, shoulder):
        """The same shape on the LEFT screen edge."""
        f = min(NOTCH_JOIN, shoulder, depth / 2.0)
        r = min(shoulder, 24, depth - f, body_h / 2.0)
        p = self.new_path()
        gp.GdipStartPathFigure(p)
        gp.GdipAddPathLine(p, 0, y_body + body_h + f, 0, y_body - f)
        gp.GdipAddPathArc(p, 0, y_body - 2 * f, 2 * f, 2 * f, 180, -90)
        gp.GdipAddPathArc(p, depth - 2 * r, y_body, 2 * r, 2 * r, 270, 90)
        gp.GdipAddPathArc(p, depth - 2 * r, y_body + body_h - 2 * r, 2 * r, 2 * r, 0, 90)
        gp.GdipAddPathArc(p, 0, y_body + body_h, 2 * f, 2 * f, 270, -90)
        gp.GdipClosePathFigure(p)
        return p

    # -- brushes / fills --
    def fill_path(self, path, color):
        b = c_void_p()
        gp.GdipCreateSolidFill(color, ctypes.byref(b))
        gp.GdipFillPath(self.g, b, path)
        gp.GdipDeleteBrush(b)

    def fill_polygon(self, points, color):
        b = c_void_p()
        gp.GdipCreateSolidFill(color, ctypes.byref(b))
        gp.GdipFillPolygon(self.g, b, (PointF * len(points))(*[PointF(x, y) for x, y in points]), len(points), 0)
        gp.GdipDeleteBrush(b)

    def turn(self, angle, cx, cy):
        """Everything drawn until turn_back() is rotated by `angle` degrees round (cx, cy)."""
        self._turned = c_uint()
        gp.GdipSaveGraphics(self.g, ctypes.byref(self._turned))
        gp.GdipTranslateWorldTransform(self.g, cx, cy, 0)
        gp.GdipRotateWorldTransform(self.g, angle, 0)
        gp.GdipTranslateWorldTransform(self.g, -cx, -cy, 0)

    def turn_back(self):
        gp.GdipRestoreGraphics(self.g, self._turned)

    def fill_ellipse(self, x, y, w, h, color):
        b = c_void_p()
        gp.GdipCreateSolidFill(color, ctypes.byref(b))
        gp.GdipFillEllipse(self.g, b, x, y, w, h)
        gp.GdipDeleteBrush(b)

    def fill_rect(self, x, y, w, h, color):
        b = c_void_p()
        gp.GdipCreateSolidFill(color, ctypes.byref(b))
        gp.GdipFillRectangle(self.g, b, x, y, w, h)
        gp.GdipDeleteBrush(b)

    def fill_round_rect(self, x, y, w, h, r, color):
        p = self.path_round_rect(x, y, w, h, r)
        self.fill_path(p, color)
        self.del_path(p)

    def stroke_path(self, path, color, width, round_cap=False):
        pen = c_void_p()
        gp.GdipCreatePen1(color, width, 0, ctypes.byref(pen))
        if round_cap:
            gp.GdipSetPenLineCap197819(pen, 2, 2, 2)          # round line ends and dash ends
        gp.GdipSetPenLineJoin(pen, 2)                          # round corners: a sharp join throws long spikes where the curve meets the edge
        gp.GdipDrawPath(self.g, pen, path)
        gp.GdipDeletePen(pen)

    def stroke_round_rect(self, x, y, w, h, r, color, width=1.0):
        p = self.path_round_rect(x, y, w, h, r)
        self.stroke_path(p, color, width)
        self.del_path(p)

    def stroke_ellipse(self, x, y, w, h, color, width=1.0):
        pen = c_void_p()
        gp.GdipCreatePen1(color, width, 0, ctypes.byref(pen))
        gp.GdipDrawEllipse(self.g, pen, x, y, w, h)
        gp.GdipDeletePen(pen)

    def linear_fill_path(self, path, p1, p2, c1, c2, wrap=3):          # 3: mirrored, so the far edge doesn't snap back to the first colour
        pts = (PointF * 2)(PointF(*p1), PointF(*p2))
        b = c_void_p()
        gp.GdipCreateLineBrush(ctypes.byref(pts[0]), ctypes.byref(pts[1]), c1, c2, wrap,
                               ctypes.byref(b))
        gp.GdipFillPath(self.g, b, path)
        gp.GdipDeleteBrush(b)

    def linear_fill_multi(self, path, p1, p2, stops):
        """Gradient with several colour stops: stops = [(position 0..1, argb), ...]."""
        pts = (PointF * 2)(PointF(*p1), PointF(*p2))
        b = c_void_p()
        gp.GdipCreateLineBrush(ctypes.byref(pts[0]), ctypes.byref(pts[1]), stops[0][1], stops[-1][1], 3, ctypes.byref(b))
        n = len(stops)
        cols = (ctypes.c_uint32 * n)(*[c for _, c in stops])
        pos = (ctypes.c_float * n)(*[p for p, _ in stops])
        gp.GdipSetLinePresetBlend(b, cols, pos, n)
        gp.GdipFillPath(self.g, b, path)
        gp.GdipDeleteBrush(b)

    def radial_fill_ellipse(self, cx, cy, rx, ry, stops, center=None):
        """stops: list of (offset 0..1 from the edge to the centre, argb). Offset 0 = edge."""
        path = self.path_ellipse(cx - rx, cy - ry, rx * 2, ry * 2)
        b = c_void_p()
        gp.GdipCreatePathGradientFromPath(path, ctypes.byref(b))
        if center:
            gp.GdipSetPathGradientCenterPoint(b, ctypes.byref(PointF(*center)))
        n = len(stops)
        cols = (c_uint * n)(*[s[1] for s in stops])
        pos = (c_float * n)(*[s[0] for s in stops])
        gp.GdipSetPathGradientPresetBlend(b, cols, pos, n)
        gp.GdipFillPath(self.g, b, path)
        gp.GdipDeleteBrush(b)
        self.del_path(path)

    # -- text --
    def _font(self, family, size, bold):
        key = (family, size, bold)
        if key not in self._fonts:
            fam = c_void_p()
            if gp.GdipCreateFontFamilyFromName(family, None, ctypes.byref(fam)) != 0:
                gp.GdipCreateFontFamilyFromName("Arial", None, ctypes.byref(fam))
            font = c_void_p()
            gp.GdipCreateFont(fam, size, 1 if bold else 0, 2, ctypes.byref(font))
            self._fonts[key] = (fam, font)
        return self._fonts[key][1]

    def measure(self, text, size, family="Segoe UI", bold=False):
        font = self._font(family, size, bold)
        lay = RectF(0, 0, 4000, 200)
        out = RectF()
        gp.GdipMeasureString(self.g, text, -1, font, ctypes.byref(lay), self._fmt,
                             ctypes.byref(out), None, None)
        return out.w, out.h

    def text(self, x, y, text, size, color, family="Segoe UI", bold=False):
        font = self._font(family, size, bold)
        b = c_void_p()
        gp.GdipCreateSolidFill(color, ctypes.byref(b))
        lay = RectF(x, y, 4000, 200)
        gp.GdipDrawString(self.g, text, -1, font, ctypes.byref(lay), self._fmt, b)
        gp.GdipDeleteBrush(b)

    def text_width_spaced(self, text, size, spacing, family="Segoe UI", bold=False):
        w, _ = self.measure(text, size, family, bold)
        return w + spacing * len(text)

    def text_spaced(self, x, y, text, size, color, spacing, family="Segoe UI", bold=False):
        """CSS letter-spacing of ~0.2px is below what GDI+ can place; draw the string whole and
        return its right edge (width grows by the spacing the original adds)."""
        self.text(x, y, text, size, color, family, bold)
        w, _ = self.measure(text, size, family, bold)
        return x + w + spacing * len(text)

    def save_png(self, path):
        # PNG encoder CLSID {557CF406-1A04-11D3-9A73-0000F81EF32E}
        g = GUID(0x557CF406, 0x1A04, 0x11D3, (ctypes.c_ubyte * 8)(0x9A, 0x73, 0x00, 0x00, 0xF8, 0x1E, 0xF3, 0x2E))
        return gp.GdipSaveImageToFile(self.bitmap, path, ctypes.byref(g), None)
