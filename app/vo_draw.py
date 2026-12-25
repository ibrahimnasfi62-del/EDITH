"""Point and ask: while you hold the agent keys and move the mouse, a blue comet trail follows the cursor (copied from the original's
drawing overlay: hue 214, soft 20 px glow at 14 % plus an 8 px core at 55 %, round caps, quadratic smoothing, a 360 ms fade).
Drawing happens while you hold Ctrl+Alt and press the scroll wheel in and move (the trigger asked for here; the original arms by
movement alone). When you let go of the wheel, the area you drew around is cropped from a screenshot taken the moment drawing began (padded 140 px, at least 60 px),
the blue ink is burned into it, and the picture is saved for the vision model."""
import ctypes
import math
import os
import time

import vo_gfx as gfx
import vo_win as w

HERE = os.path.dirname(os.path.abspath(__file__))
SHOT_PATH = os.path.join(HERE, "data", "point_and_ask.png")
TRAIL_LIFE = 0.36                 # POINTING_TRAIL_LIFE_MS
ARM_TRAVEL = 12                   # DRAWING_ARM_TRAVEL_PX
ARM_DELIBERATE = 32               # DRAWING_ARM_DELIBERATE_TRAVEL_PX
ARM_DEBOUNCE = 0.7                # DRAWING_ARM_DEBOUNCE_MS
REGION_PAD = 140                  # GESTURE_REGION_PAD_PX
MIN_CROP = 60                     # GESTURE_MIN_CROP_PX
HUE_RGB = (51, 139, 255)          # hsl(214, 100%, 60%)
WS_EX_TRANSPARENT = 0x00000020


def _blue(a):
    return gfx.argb(HUE_RGB[0], HUE_RGB[1], HUE_RGB[2], max(0.0, min(1.0, a)))


class DrawWindow:
    CLASS = "VoiceNotchPointDraw"
    TIMER_ID = 4

    def __init__(self, ctl):
        self.ctl = ctl
        self.hwnd = None
        self.scale = w.system_scale()
        self._wndproc = w.WNDPROC(self._proc)
        self.armed = False
        self._wheel_down = False
        self._was_active = False
        self.origin = None
        self.started = 0.0
        self.trail = []                 # (x, y, t) recent points for the fading comet
        self.stroke = []                # every point of the drawing, for the crop
        self.frame = None               # PIL image of the screen at the moment drawing began
        self._shown = False
        self._fade_from = None
        self._prev = None
        self._dc = self._bmp = self._old = self._cv = None
        self._bits = ctypes.c_void_p()

    # ---------- window ----------
    def create(self):
        hinst = w.kernel32.GetModuleHandleW(None)
        wc = w.WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(w.WNDCLASSEXW)
        wc.lpfnWndProc = self._wndproc
        wc.hInstance = hinst
        wc.lpszClassName = self.CLASS
        w.user32.RegisterClassExW(ctypes.byref(wc))
        ex = w.WS_EX_LAYERED | w.WS_EX_TOPMOST | w.WS_EX_TOOLWINDOW | w.WS_EX_NOACTIVATE | WS_EX_TRANSPARENT
        self.sw, self.sh = w.user32.GetSystemMetrics(0), w.user32.GetSystemMetrics(1)
        self.hwnd = w.user32.CreateWindowExW(ex, self.CLASS, "EDITH point and ask", w.WS_POPUP, 0, 0, self.sw, self.sh,
                                             None, None, hinst, None)
        w.user32.SetTimer(self.hwnd, self.TIMER_ID, 16, None)
        self._install_hook()

    def _install_hook(self):
        """Swallow the wheel click while Ctrl+Alt is held for point-and-ask, so the app underneath doesn't get a middle-click."""
        LRESULT = ctypes.c_ssize_t
        self._HOOK = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, ctypes.c_size_t, ctypes.c_ssize_t)

        def proc(code, wp, lp):
            try:
                if code >= 0 and wp in (0x207, 0x208):
                    self._wheel_down = (wp == 0x207)               # swallowed clicks never reach the key-state table, so remember it here
                    if self._active() and w.key_down(0x11) and w.key_down(0x12):
                        return 1
            except Exception:
                pass
            return w.user32.CallNextHookEx(None, code, wp, lp)
        self._hook_proc = self._HOOK(proc)
        w.user32.CallNextHookEx.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_size_t, ctypes.c_ssize_t]
        w.user32.CallNextHookEx.restype = ctypes.c_ssize_t
        w.user32.SetWindowsHookExW.argtypes = [ctypes.c_int, self._HOOK, ctypes.c_void_p, ctypes.c_uint]
        w.user32.SetWindowsHookExW.restype = ctypes.c_void_p
        self._hook = w.user32.SetWindowsHookExW(14, self._hook_proc, w.kernel32.GetModuleHandleW(None), 0)
        if not self._hook:
            self.ctl.log("point and ask: could not install the click guard")

    def _make_surface(self):
        if self._cv is not None:
            return
        screen = w.user32.GetDC(None)
        self._dc = w.gdi32.CreateCompatibleDC(screen)
        bi = w.BITMAPINFO()
        bi.bmiHeader.biSize = ctypes.sizeof(w.BITMAPINFOHEADER)
        bi.bmiHeader.biWidth = self.sw
        bi.bmiHeader.biHeight = -self.sh
        bi.bmiHeader.biPlanes = 1
        bi.bmiHeader.biBitCount = 32
        bi.bmiHeader.biCompression = w.BI_RGB
        self._bmp = w.gdi32.CreateDIBSection(screen, ctypes.byref(bi), w.DIB_RGB_COLORS, ctypes.byref(self._bits), None, 0)
        w.user32.ReleaseDC(None, screen)
        self._old = w.gdi32.SelectObject(self._dc, self._bmp)
        self._cv = gfx.Canvas(self.sw, self.sh, 1.0, scan0=self._bits.value)

    def _cursor(self):
        pt = w.POINT()
        w.user32.GetCursorPos(ctypes.byref(pt))
        return pt.x, pt.y

    def _active(self):
        c = self.ctl
        return c.listen_kind == "agent" and c.mode == "listening"

    # ---------- per frame ----------
    def _wheel(self):
        if getattr(self, "_hook", None):
            return self._wheel_down                                     # fed by the click guard
        return bool(w.user32.GetAsyncKeyState(0x04) & 0x8000)          # VK_MBUTTON: the scroll wheel pressed in

    def tick(self):
        now = time.monotonic()
        act = self._active()
        if act and not self._was_active:
            self.ctl.shot = None                           # a fresh hold: forget the last picture
        draw = act and self._wheel()
        if draw and not self.armed:
            self._start(now)
        elif self.armed and not draw:
            self._release(now)
        elif self.armed:
            self._sample(now)
        self._was_active = act
        if self.armed:
            self._paint(now)
        elif self._fade_from is not None:
            self._paint_fade(now)

    def _start(self, now):
        """Ctrl+Alt held and the wheel went down: grab the clean screen first, then start the blue line at the cursor."""
        try:
            from PIL import ImageGrab
            self.frame = ImageGrab.grab()
        except Exception as exc:
            self.frame = None
            self.ctl.log("point and ask: screen capture failed: %r" % (exc,))
        self.armed = True
        self._fade_from = None
        x, y = self._cursor()
        self.stroke = [(x, y, now)]
        self.trail = [(x, y, now)]
        self._make_surface()
        self.ctl.log("point and ask: drawing started")

    def _sample(self, now):
        x, y = self._cursor()
        last = self.stroke[-1] if self.stroke else None
        if last and math.hypot(x - last[0], y - last[1]) > 140 * self.scale:      # G_STROKE_MAX_GAP: a jump, not a stroke; start again
            self.stroke, self.trail = [], []
            last = None
        if not last or (x, y) != last[:2]:
            self.stroke.append((x, y, now))
            self.trail.append((x, y, now))

    # ---------- painting ----------
    def _smooth_path(self, cv, pts):
        p = cv.new_path()
        gfx.gp.GdipStartPathFigure(p)
        if len(pts) == 2:
            gfx.gp.GdipAddPathLine(p, pts[0][0], pts[0][1], pts[1][0], pts[1][1])
            return p
        cx, cy = pts[0][0], pts[0][1]
        for i in range(1, len(pts) - 1):
            mx, my = (pts[i][0] + pts[i + 1][0]) / 2.0, (pts[i][1] + pts[i + 1][1]) / 2.0
            # quadratic through control point pts[i] expressed as a cubic Bezier
            c1x, c1y = cx + 2.0 / 3.0 * (pts[i][0] - cx), cy + 2.0 / 3.0 * (pts[i][1] - cy)
            c2x, c2y = mx + 2.0 / 3.0 * (pts[i][0] - mx), my + 2.0 / 3.0 * (pts[i][1] - my)
            gfx.gp.GdipAddPathBezier(p, cx, cy, c1x, c1y, c2x, c2y, mx, my)
            cx, cy = mx, my
        gfx.gp.GdipAddPathLine(p, cx, cy, pts[-1][0], pts[-1][1])
        return p

    def _stroke_gradient(self, cv, path, tail, head, a_tail, a_head, width):
        pts = (gfx.PointF * 2)(gfx.PointF(*tail), gfx.PointF(*head))
        b = ctypes.c_void_p()
        gfx.gp.GdipCreateLineBrush(ctypes.byref(pts[0]), ctypes.byref(pts[1]), _blue(a_tail), _blue(a_head), 0, ctypes.byref(b))
        pen = ctypes.c_void_p()
        gfx.gp.GdipCreatePen2(b, ctypes.c_float(width), 2, ctypes.byref(pen))
        gfx.gp.GdipSetPenLineCap197819(pen, 2, 2, 2)
        gfx.gp.GdipSetPenLineJoin(pen, 2)
        gfx.gp.GdipDrawPath(cv.g, pen, path)
        gfx.gp.GdipDeletePen(pen)
        gfx.gp.GdipDeleteBrush(b)

    def _draw_trail(self, now, fade=1.0):
        cv = self._cv
        cv.clear()
        self.trail = [p for p in self.trail if now - p[2] <= TRAIL_LIFE]
        pts = self.trail
        if len(pts) == 1:                                  # the very first point of a hold: a small clean dot (r 7 at 55 %), as in the original
            k = max(0.0, 1 - (now - pts[0][2]) / TRAIL_LIFE) * fade
            r = 7 * self.scale
            cv.fill_ellipse(pts[0][0] - r, pts[0][1] - r, 2 * r, 2 * r, _blue(0.55 * k))
            pad = int(14 * self.scale)
            return (max(0, int(pts[0][0]) - pad), max(0, int(pts[0][1]) - pad), min(self.sw, int(pts[0][0]) + pad), min(self.sh, int(pts[0][1]) + pad))
        if len(pts) < 2:
            return None
        sc = self.scale
        sc = self.scale
        # exactly the original: ONE smooth path, stroked once with a constant-hue gradient whose alpha runs from the old tail to the
        # new head (one stop per point), first as a wide faint glow and then as the crisp core, both with round caps and joins
        n = len(pts)
        path = self._smooth_path(cv, pts)
        tail, head = (pts[0][0], pts[0][1]), (pts[-1][0], pts[-1][1])
        if math.hypot(head[0] - tail[0], head[1] - tail[1]) < 1.0:
            head = (tail[0] + 1.0, tail[1])
        idx = sorted(set([0, n - 1] + list(range(0, n, max(1, n // 40)))))
        # GDI+ tiles a line gradient outside its two end points, which made the round caps vanish; the canvas version clamps instead.
        # So the gradient line is stretched past both ends by the cap size and the end colours are held there.
        L = math.hypot(head[0] - tail[0], head[1] - tail[1])
        ux, uy = (head[0] - tail[0]) / L, (head[1] - tail[1]) / L
        ext = 14.0 * sc
        gt = (tail[0] - ux * ext, tail[1] - uy * ext)
        gh = (head[0] + ux * ext, head[1] + uy * ext)
        for width, peak in ((20 * sc, 0.14), (8 * sc, 0.55)):
            pts2 = (gfx.PointF * 2)(gfx.PointF(*gt), gfx.PointF(*gh))
            br = ctypes.c_void_p()
            gfx.gp.GdipCreateLineBrush(ctypes.byref(pts2[0]), ctypes.byref(pts2[1]), _blue(0), _blue(0), 0, ctypes.byref(br))
            col = lambda i: _blue(peak * max(0.0, 1 - (now - pts[i][2]) / TRAIL_LIFE) * fade)
            colors = [col(0)] + [col(i) for i in idx] + [col(n - 1)]
            poss = [0.0] + [(ext + i / float(n - 1) * L) / (L + 2 * ext) for i in idx] + [1.0]
            cols = (ctypes.c_uint32 * len(colors))(*colors)
            pos = (ctypes.c_float * len(poss))(*poss)
            gfx.gp.GdipSetLinePresetBlend(br, cols, pos, len(poss))
            pen = ctypes.c_void_p()
            gfx.gp.GdipCreatePen2(br, ctypes.c_float(width), 2, ctypes.byref(pen))
            gfx.gp.GdipSetPenLineCap197819(pen, 2, 2, 2)
            gfx.gp.GdipSetPenLineJoin(pen, 2)
            gfx.gp.GdipDrawPath(cv.g, pen, path)
            gfx.gp.GdipDeletePen(pen)
            gfx.gp.GdipDeleteBrush(br)
        cv.del_path(path)
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        pad = int(14 * sc) + 10
        return (max(0, int(min(xs)) - pad), max(0, int(min(ys)) - pad),
                min(self.sw, int(max(xs)) + pad), min(self.sh, int(max(ys)) + pad))

    def _paint(self, now):
        box = self._draw_trail(now)
        self._present(box)

    def _paint_fade(self, now):
        f = 1.0 - (now - self._fade_from) / 0.25
        if f <= 0:
            self._fade_from = None
            self.trail = []
            self._hide()
            return
        self._present(self._draw_trail(now - 0.0, f) or None)

    def _present(self, box):
        if box is None:
            if self._shown and self._prev is not None:
                self._cv.clear()
                box = self._prev                          # push one empty frame so no stale ink stays on screen
                self._prev = None
            else:
                return
        else:
            if self._prev:
                box = (min(box[0], self._prev[0]), min(box[1], self._prev[1]), max(box[2], self._prev[2]), max(box[3], self._prev[3]))
            self._prev = box
        x0, y0, x1, y1 = box
        if x1 <= x0 or y1 <= y0:
            return
        if not self._shown:
            w.user32.ShowWindow(self.hwnd, w.SW_SHOWNOACTIVATE)
            self._shown = True
        pos = w.POINT(x0, y0)
        size = w.SIZE(x1 - x0, y1 - y0)
        src = w.POINT(x0, y0)
        bf = w.BLENDFUNCTION(w.AC_SRC_OVER, 0, 255, w.AC_SRC_ALPHA)
        w.user32.UpdateLayeredWindow(self.hwnd, None, ctypes.byref(pos), ctypes.byref(size), self._dc, ctypes.byref(src), 0,
                                     ctypes.byref(bf), w.ULW_ALPHA)
        w.user32.SetWindowPos(self.hwnd, w.HWND_TOPMOST, 0, 0, 0, 0, w.SWP_NOMOVE | w.SWP_NOSIZE | w.SWP_NOACTIVATE)

    def _hide(self):
        if self._shown:
            w.user32.ShowWindow(self.hwnd, 0)
            self._shown = False
        self._prev = None

    # ---------- finish ----------
    def _release(self, now):
        if not self.armed:
            return
        self.armed = False
        self._fade_from = now
        try:
            self.ctl.shot = self._crop_and_save()
            if self.ctl.shot:
                self.ctl.log("point and ask: saved %s" % self.ctl.shot)
        except Exception as exc:
            self.ctl.shot = None
            self.ctl.log("point and ask: crop failed: %r" % (exc,))

    def _crop_and_save(self):
        if self.frame is None or len(self.stroke) < 2:
            return None
        from PIL import Image, ImageDraw, ImageFilter
        xs, ys = [p[0] for p in self.stroke], [p[1] for p in self.stroke]
        sc = self.scale
        left, right, top, bottom = min(xs), max(xs), min(ys), max(ys)
        pad = max(REGION_PAD * sc, (right - left) * 0.4)
        l, t = max(0, int(left - pad)), max(0, int(top - pad))
        r, b = min(self.frame.width, int(right + pad)), min(self.frame.height, int(bottom + pad))
        mn = MIN_CROP * sc
        if r - l < mn:
            cx = (l + r) / 2.0
            l, r = max(0, int(cx - mn / 2)), min(self.frame.width, int(cx + mn / 2))
        if b - t < mn:
            cy = (t + b) / 2.0
            t, b = max(0, int(cy - mn / 2)), min(self.frame.height, int(cy + mn / 2))
        img = self.frame.convert("RGBA").crop((l, t, r, b))
        pts = [((x - l), (y - t)) for x, y, _ in self.stroke]
        glow = Image.new("RGBA", img.size, (0, 0, 0, 0))
        ImageDraw.Draw(glow).line(pts, fill=HUE_RGB + (int(255 * 0.14 * 2.2),), width=int(20 * sc), joint="curve")
        core = Image.new("RGBA", img.size, (0, 0, 0, 0))
        ImageDraw.Draw(core).line(pts, fill=HUE_RGB + (int(255 * 0.55),), width=int(8 * sc), joint="curve")
        img = Image.alpha_composite(Image.alpha_composite(img, glow.filter(ImageFilter.GaussianBlur(3 * sc))), core)
        scale_down = 1280.0 / max(img.size)
        if scale_down < 1:                                # keep the picture small enough for a small vision model
            img = img.resize((int(img.width * scale_down), int(img.height * scale_down)), Image.LANCZOS)
        os.makedirs(os.path.dirname(SHOT_PATH), exist_ok=True)
        img.convert("RGB").save(SHOT_PATH)
        return SHOT_PATH

    def _proc(self, hwnd, msg, wp, lp):
        try:
            if msg == w.WM_TIMER and wp == self.TIMER_ID:
                self.tick()
                return 0
            if msg == w.WM_MOUSEACTIVATE:
                return w.MA_NOACTIVATE
        except Exception as exc:
            try:
                self.ctl.log("point and ask error: %r" % (exc,))
            except Exception:
                pass
        return w.user32.DefWindowProcW(hwnd, msg, wp, lp)

    def destroy(self):
        if getattr(self, "_hook", None):
            w.user32.UnhookWindowsHookEx(self._hook)
            self._hook = None
        if self.hwnd:
            w.user32.DestroyWindow(self.hwnd)
            self.hwnd = None
