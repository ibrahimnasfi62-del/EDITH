"""The bar stretched out over most of the screen, with the 3D view inside it.

The black shape is ours; it grows from wherever the bar is and folds back into it. While it moves it is a plain black window cut to
shape, which Windows can redraw 165 times a second; a picture with soft edges this size takes three times too long, so that one only
takes over once the shape is still. That picture has a rounded hole in it, and the 3D page is an Edge window lying behind the hole,
its title bar and borders hidden by the black round it. The page fades itself in and out from black, so the seams never show. It runs on its own thread: the bar stays free to be used.
"""
import ctypes
import math
import os
import threading
import time
from ctypes import wintypes as wt

import vo_bar
import vo_gfx as gfx
import vo_win as w

SHARE = 0.85                                                 # of the screen, each way
CORNER = 31.0                                                # the same as the open bar
EDGE = 10.0                                                  # black all round the page: just enough to stay inside the round corners
PAD = 18.0                                                   # room below for the soft shadow
OPEN_S, OPEN_BEZ = 0.46, (0.2, 0.8, 0.2, 1.0)
CLOSE_S, CLOSE_BEZ = 0.34, (0.45, 0.0, 0.2, 1.0)
FADE_S = 0.15                                                # the page going black before the shape folds up (matches viewer.css)
KEEP_S = 600                                                 # the page stays ready this long, so opening again is instant
_SNIP = {"snippingtool.exe", "screenclippinghost.exe", "screensketch.exe", "shellexperiencehost.exe"}     # taking a picture of it doesn't close it

_u = ctypes.WinDLL("user32", use_last_error=True)            # our own copy, so these signatures don't touch the bar's
_u.WindowFromPoint.argtypes, _u.WindowFromPoint.restype = [w.POINT], wt.HWND
_u.GetAncestor.argtypes, _u.GetAncestor.restype = [wt.HWND, wt.UINT], wt.HWND
_u.SetWindowRgn.argtypes = [wt.HWND, wt.HANDLE, wt.BOOL]
_u.GetWindowRect.argtypes = [wt.HWND, ctypes.POINTER(wt.RECT)]
_u.GetWindow.argtypes, _u.GetWindow.restype = [wt.HWND, wt.UINT], wt.HWND
_u.IsWindow.argtypes = _u.IsWindowVisible.argtypes = [wt.HWND]
_u.GetForegroundWindow.restype = wt.HWND
_u.SetWindowPos.argtypes = [wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.UINT]
_u.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
_EACH = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
_u.EnumWindows.argtypes = [_EACH, wt.LPARAM]
_u.EnumChildWindows.argtypes = [wt.HWND, _EACH, wt.LPARAM]
_g = ctypes.WinDLL("gdi32")
_g.CreatePolygonRgn.restype = _g.GetStockObject.restype = wt.HANDLE


class _Update(ctypes.Structure):
    _fields_ = [("size", wt.DWORD), ("dst", wt.HDC), ("pos", ctypes.POINTER(w.POINT)), ("area", ctypes.POINTER(w.SIZE)), ("src", wt.HDC),
                ("at", ctypes.POINTER(w.POINT)), ("key", wt.DWORD), ("blend", ctypes.POINTER(w.BLENDFUNCTION)), ("flags", wt.DWORD),
                ("dirty", ctypes.POINTER(wt.RECT))]


_u.UpdateLayeredWindowIndirect.argtypes = [wt.HWND, ctypes.POINTER(_Update)]


def _pid(hwnd):
    n = wt.DWORD(0)
    _u.GetWindowThreadProcessId(hwnd, ctypes.byref(n))
    return n.value


def _rect(hwnd):
    r = wt.RECT()
    _u.GetWindowRect(hwnd, ctypes.byref(r))
    return r.left, r.top, r.right, r.bottom


def _mix(a, b, k):
    return tuple(x + (y - x) * k for x, y in zip(a, b))


class Stage:
    CLASS = "EdithStage"

    def __init__(self, launch, tell, log=lambda t: None, bar=None):
        """launch(x, y, wide, high) starts the page's window and returns its process; tell(open) shows or hides what is in the page."""
        self.launch, self.tell, self.log, self.bar = launch, tell, log, bar
        self.wanted = self.warm = False                      # wanted: open or opening. warm: have the page ready, but hidden
        self.moving, self.shape = False, None
        self.hwnd = self.solid = self.page = self.proc = None
        self.frames = []                                     # milliseconds each frame of the last movement took
        self._wake = threading.Event()
        self._inside, self._quit = False, False
        self._thread = None

    # -- from other threads ---------------------------------------------------------
    def open(self):
        self.wanted = True
        self._go()

    def close(self):
        self.wanted = False
        self._wake.set()

    def ready(self):
        """Start the page hidden, so it is there by the time it's asked for."""
        self.warm = True
        self._go()

    def quit(self):
        self._quit = True
        self._wake.set()

    def _go(self):
        if not self._thread:
            self._thread = threading.Thread(target=self._run, name="stage", daemon=True)
            self._thread.start()
        self._wake.set()

    # -- its own thread -------------------------------------------------------------
    def _run(self):
        try:
            self._make()
            while not self._quit:
                self._pump()
                if self.wanted and not self._up:
                    self._grow()
                elif not self.wanted and self._up:
                    self._fold()
                elif self._up:
                    self._watch()
                    time.sleep(0.012)
                else:
                    self._idle()
        except Exception as exc:
            self.log("3D stage stopped: %r" % (exc,))
        self._end_page()

    _up = False

    def _make(self):
        gfx.start()
        self.scale = w.system_scale()
        sw, sh = w.user32.GetSystemMetrics(0), w.user32.GetSystemMetrics(1)
        self.full = (sw * SHARE / self.scale, sh * SHARE / self.scale, CORNER)
        self.pw = int(math.ceil((self.full[0] + 2 * CORNER + 2 * PAD) * self.scale))
        self.ph = int(math.ceil((self.full[1] + PAD) * self.scale))
        self.x = (sw - self.pw) // 2
        self._proc = w.WNDPROC(lambda h, m, a, b: w.MA_NOACTIVATE if m == w.WM_MOUSEACTIVATE else w.user32.DefWindowProcW(h, m, a, b))
        wc = w.WNDCLASSEXW()
        wc.cbSize, wc.lpfnWndProc, wc.lpszClassName = ctypes.sizeof(w.WNDCLASSEXW), self._proc, self.CLASS
        wc.hInstance = w.kernel32.GetModuleHandleW(None)
        w.user32.RegisterClassExW(ctypes.byref(wc))
        self.hwnd = w.user32.CreateWindowExW(w.WS_EX_LAYERED | w.WS_EX_TOPMOST | w.WS_EX_TOOLWINDOW | w.WS_EX_NOACTIVATE, self.CLASS, "EDITH 3D",
                                             w.WS_POPUP, 0, 0, 10, 10, None, None, wc.hInstance, None)
        wc.lpszClassName, wc.hbrBackground = self.CLASS + "Solid", _g.GetStockObject(4)         # black
        w.user32.RegisterClassExW(ctypes.byref(wc))
        self.solid = w.user32.CreateWindowExW(w.WS_EX_TOPMOST | w.WS_EX_TOOLWINDOW | w.WS_EX_NOACTIVATE, wc.lpszClassName, "EDITH 3D",
                                              w.WS_POPUP, self.x, 0, self.pw, self.ph, None, None, wc.hInstance, None)
        screen = w.user32.GetDC(None)
        self._dc = w.gdi32.CreateCompatibleDC(screen)
        bi = w.BITMAPINFO()
        h = bi.bmiHeader
        h.biSize, h.biWidth, h.biHeight, h.biPlanes, h.biBitCount = ctypes.sizeof(w.BITMAPINFOHEADER), self.pw, -self.ph, 1, 32
        self._bits = ctypes.c_void_p()
        self._bmp = w.gdi32.CreateDIBSection(screen, ctypes.byref(bi), 0, ctypes.byref(self._bits), None, 0)
        w.user32.ReleaseDC(None, screen)
        w.gdi32.SelectObject(self._dc, self._bmp)
        self.cv = gfx.Canvas(self.pw, self.ph, self.scale, scan0=self._bits.value)

    def _pump(self):
        msg = w.MSG()
        while w.user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
            w.user32.DispatchMessageW(ctypes.byref(msg))

    def _outline(self):
        """Cut the plain black window to the bar's shape at its size right now."""
        bw, bh, r = self.shape
        r = min(r, bh / 2.0)
        mid, half, pts = self.pw / 2.0, bw / 2.0 * self.scale, []
        r, bh = r * self.scale, bh * self.scale
        turns = [math.pi / 2 * i / 14 for i in range(15)]
        pts += [(half + r - r * math.sin(t), r - r * math.cos(t)) for t in turns]                # from the screen edge into the right side
        pts += [(half - r + r * math.cos(t), bh - r + r * math.sin(t)) for t in turns]           # the round corner at the bottom
        pts = [(mid + x, y) for x, y in pts] + [(mid - x, y) for x, y in reversed(pts)]
        flat = (w.POINT * len(pts))(*[w.POINT(int(round(x)), int(round(y))) for x, y in pts])
        _u.SetWindowRgn(self.solid, _g.CreatePolygonRgn(flat, len(pts), 2), True)

    def _draw(self, dots=None, hole=False):
        """The still picture: soft edges and a shadow, with a hole for the page or the hopping dots while that isn't there yet."""
        cv, (bw, bh, r) = self.cv, self.full
        middle = self.pw / self.scale / 2.0
        if dots is None:
            cv.clear()
            soft = cv.path_notch(middle - bw / 2.0 - r, 3, bw, bh, r)
            vo_bar.draw_shadow(cv, soft)
            cv.del_path(soft)
            body = cv.path_notch(middle - bw / 2.0 - r, 0, bw, bh, r)
            if hole:
                inner = cv.path_round_rect(middle - bw / 2.0 + EDGE, EDGE, bw - 2 * EDGE, bh - 2 * EDGE, CORNER - EDGE)
                gfx.gp.GdipAddPathPath(body, inner, 0)       # a shape inside a shape is left out
                cv.del_path(inner)
            cv.fill_path(body, gfx.argb(0, 0, 0, 1.0))
            cv.del_path(body)
            dirty = wt.RECT(0, 0, self.pw, self.ph)
        else:
            cv.fill_rect(middle - 40, bh / 2.0 - 20, 80, 40, gfx.argb(0, 0, 0, 1.0))
            vo_bar.draw_left_indicator(cv, middle, bh / 2.0, "loading", {}, dots)
            dirty = wt.RECT(*[int(v * self.scale) for v in (middle - 40, bh / 2.0 - 20, middle + 40, bh / 2.0 + 20)])
        info = _Update(ctypes.sizeof(_Update), None, ctypes.pointer(w.POINT(self.x, 0)), ctypes.pointer(w.SIZE(self.pw, self.ph)), self._dc,
                       ctypes.pointer(w.POINT(0, 0)), 0, ctypes.pointer(w.BLENDFUNCTION(w.AC_SRC_OVER, 0, 255, w.AC_SRC_ALPHA)), w.ULW_ALPHA,
                       ctypes.pointer(dirty))
        _u.UpdateLayeredWindowIndirect(self.hwnd, ctypes.byref(info))

    def _move(self, to, seconds, bez, each=None):
        """Glide from the shape on screen now to another. Stops half way if what is wanted changes, and the next move starts from there."""
        if w.reduce_motion():
            seconds = 0.12
        a, wanted, self.moving, self.frames = self.shape, self.wanted, True, []
        flush = ctypes.windll.dwmapi.DwmFlush
        t0 = last = time.perf_counter()
        while self.wanted == wanted and not self._quit:
            p = min(1.0, (time.perf_counter() - t0) / seconds)
            k = vo_bar._bezier(*bez, p)
            self.shape = _mix(a, to, k)
            self._outline()
            if each:
                each(k)
            self._pump()
            if p >= 1.0:
                break
            flush()                                          # the screen's next refresh
            now = time.perf_counter()
            self.frames.append((now - last) * 1000)
            if now - last < 0.002:
                time.sleep(0.005)
            last = now
        self.moving = False

    def _bar_shape(self):
        cur = getattr(self.bar, "_cur", None)
        return tuple(float(v) for v in cur) if cur else (150.0, 5.0, 4.0)

    def _grow(self):
        self._up = True
        if self.shape is None:
            self.shape = self._bar_shape()
            self._before = _u.GetForegroundWindow()
        self._outline()
        _u.SetWindowPos(self.solid, w.HWND_TOPMOST, 0, 0, 0, 0, 0x1 | 0x2 | 0x10 | 0x40)
        self._move(self.full, OPEN_S, OPEN_BEZ, lambda k: k > 0.995 and not self._inside and self._show_page())
        if self.wanted and not self._inside:
            self._draw()
            self._swap()
        self._note("opened")
        self._loading = time.perf_counter()
        self._pressed, self._was_front = True, False

    def _swap(self):
        """From the plain shape to the soft-edged picture, without the change showing."""
        _u.SetWindowPos(self.hwnd, self.solid, 0, 0, 0, 0, 0x1 | 0x2 | 0x10 | 0x40)
        ctypes.windll.dwmapi.DwmFlush()
        w.user32.ShowWindow(self.solid, 0)

    def _fold(self):
        if self._inside and self._checked:
            self.tell(False)
            time.sleep(FADE_S)
            if self.wanted:                                  # changed your mind: it never left
                self.tell(True)
                return
        front = self._mine(_u.GetForegroundWindow())
        self._outline()
        _u.SetWindowPos(self.solid, w.HWND_TOPMOST, 0, 0, 0, 0, 0x1 | 0x2 | 0x10 | 0x40)
        self._pump()                                         # it paints itself black
        ctypes.windll.dwmapi.DwmFlush()
        w.user32.ShowWindow(self.hwnd, 0)
        self._hide_page()
        if front and self._before and _u.IsWindow(self._before):
            w.user32.SetForegroundWindow(self._before)
        self._move((150.0, 5.0, 4.0), CLOSE_S, CLOSE_BEZ)
        self._up = False
        if self.wanted:
            return
        self._note("closed")
        w.user32.ShowWindow(self.solid, 0)
        self.shape, self._rested = None, time.monotonic()

    def _note(self, what):
        f = sorted(self.frames) or [0]
        self.trace = list(self.frames)
        self.log("3D stage %s: %d frames, usual %.1f ms, slowest %.1f ms" % (what, len(f), f[len(f) // 2], f[-1]))

    _rested, _loading, _checked, _rim = 0.0, 0.0, False, (0, 0, 0, 0)

    def _idle(self):
        if self.warm and not self._page():
            self.warm = False
            self._start_page()
            self._rested = time.monotonic()
        if self.page and _u.IsWindow(self.page) and _u.IsWindowVisible(self.page):
            w.user32.ShowWindow(self.page, 0)
        if self.page and time.monotonic() - self._rested > KEEP_S:
            self._end_page()
        if self.proc and not self.page:
            front = _u.GetForegroundWindow()
            if front and _pid(front) == self.proc.pid and self._front and _u.IsWindow(self._front):
                w.user32.SetForegroundWindow(self._front)    # starting up out of sight mustn't take your typing
        self._wake.wait(0.015 if self.proc and not self.page else 0.4)
        self._wake.clear()
        if self.proc and not self.page:
            self._page()

    # -- the page's window ----------------------------------------------------------
    def _start_page(self):
        self._end_page()
        x0, y0, x1, y1 = self._hole()
        self._front = _u.GetForegroundWindow()
        self.proc, self._launched = self.launch(x0 if self._up else -32000, y0, x1 - x0, y1 - y0), time.monotonic()

    def _end_page(self):
        p, self.proc, self.page, self._inside = self.proc, None, None, False
        if p:
            try:
                p.kill()
            except OSError:
                pass

    def _page(self):
        """The page's window once it exists, else None."""
        if self.page and _u.IsWindow(self.page):
            return self.page
        self.page = None
        if not self.proc or self.proc.poll() is not None:
            self.proc = None
            return None
        found, pid = [], self.proc.pid

        def one(hwnd, _):
            if _pid(hwnd) == pid and w.window_class(hwnd) == "Chrome_WidgetWin_1" and w.window_title(hwnd).startswith("3D View"):
                view = self._view(hwnd)                      # only there while the window is showing, so its place in it is remembered
                if view:
                    a, b = _rect(hwnd), _rect(view)
                    self._rim = (b[0] - a[0], b[1] - a[1], a[2] - b[2], a[3] - b[3])
                    found.append(hwnd)
            return True
        _u.EnumWindows(_EACH(one), 0)
        if found:
            self.page = found[0]
            if not self._up:
                took = _u.GetForegroundWindow() == self.page
                w.user32.ShowWindow(self.page, 0)
                if took and self._front and _u.IsWindow(self._front):        # Edge puts itself in front when it starts: give that back
                    w.user32.SetForegroundWindow(self._front)
        return self.page

    def _view(self, hwnd):
        """The part of that window that is the web page itself."""
        found = []

        def one(child, _):
            if w.window_class(child) == "Chrome_RenderWidgetHostHWND":
                found.append(child)
            return True
        _u.EnumChildWindows(hwnd, _EACH(one), 0)
        return found[0] if found else None

    def _hole(self):
        """Where the page goes on the screen: the shape less an even black edge, and a hair under that edge so no gap can show."""
        s, mid, (bw, bh, _) = self.scale, self.x + self.pw / 2.0, self.full
        return (int(round(mid - (bw / 2.0 - EDGE) * s)) - 3, int(round(EDGE * s)) - 3, int(round(mid + (bw / 2.0 - EDGE) * s)) + 3, int(round((bh - EDGE) * s)) + 3)

    def _place(self, page):
        """The page exactly in its hole: the window round it is bigger by its title bar and borders."""
        (x0, y0, x1, y1), rim = self._hole(), self._rim
        _u.SetWindowPos(page, None, x0 - rim[0], y0 - rim[1], x1 - x0 + rim[0] + rim[2], y1 - y0 + rim[1] + rim[3], 0x4 | 0x10)

    def _show_page(self):
        page = self._page()
        if not page:
            return False
        if _u.IsWindowVisible(page):
            w.user32.ShowWindow(page, 0)
        ex = w.user32.GetWindowLongW(page, -20)
        w.user32.SetWindowLongW(page, -20, (ex | w.WS_EX_TOOLWINDOW) & ~0x40000)                 # not another button on the taskbar
        over = self.solid if self.moving or _u.IsWindowVisible(self.solid) else self.hwnd
        _u.SetWindowPos(page, None, -32000, 0, 0, 0, 0x1 | 0x4 | 0x40)
        w.user32.SetForegroundWindow(page)                   # out of sight, because this also brings it in front of everything
        _u.SetWindowPos(page, over, 0, 0, 0, 0, 0x1 | 0x2 | 0x10)
        self._place(page)
        self._inside, self._checked, self._shown_at = True, False, time.perf_counter()
        return True

    def _settle(self):
        """Edge has to lay itself out at the new size first. Then open the hole, and let the page fade in."""
        view = self._view(self.page)
        late = time.perf_counter() - self._shown_at > 1.0
        if view:
            a, b = _rect(self.page), _rect(view)
            self._rim = (b[0] - a[0], b[1] - a[1], a[2] - b[2], a[3] - b[3])
            self._checked = b == self._hole()
            if not self._checked:
                self._place(self.page)
        if self._checked or late:
            self._checked = True
            self._draw(hole=True)
            if _u.IsWindowVisible(self.solid):
                self._swap()
            if self.bar and self.bar.hwnd:                   # the bar stays usable on top of it
                _u.SetWindowPos(self.bar.hwnd, w.HWND_TOPMOST, 0, 0, 0, 0, 0x1 | 0x2 | 0x10)
            self.tell(True)

    def _keep_order(self):
        """A click brings the page's window forward: put it back behind the black shape."""
        above = _u.GetWindow(self.hwnd, 3)
        for _ in range(60):
            if not above:
                return
            if above == self.page:
                _u.SetWindowPos(self.page, self.hwnd, 0, 0, 0, 0, 0x1 | 0x2 | 0x10)
                return
            above = _u.GetWindow(above, 3)

    def _hide_page(self):
        if self.page and _u.IsWindow(self.page):
            w.user32.ShowWindow(self.page, 0)
        self._inside = False

    # -- while it is open -----------------------------------------------------------
    def _mine(self, hwnd):
        pid = _pid(hwnd) if hwnd else 0
        return pid == os.getpid() or bool(self.proc and pid == self.proc.pid)

    def _elsewhere(self, hwnd):
        """A window that is neither EDITH's nor the page's."""
        return bool(hwnd) and not self._mine(hwnd) and os.path.basename(w.process_path(hwnd) or "").lower() not in _SNIP

    def _watch(self):
        if not self._inside:                                 # Edge is still starting
            if not self._page() and not self.proc:
                self._start_page()
            waited = time.perf_counter() - self._loading
            if self._show_page():
                pass
            elif waited > 25:
                self.log("the 3D page didn't start")
                self.wanted = False
            elif waited > 0.15:
                self._draw(dots=time.monotonic())
        elif not self._page():                               # its window was closed
            self._inside = self.wanted = False
            return
        elif not self._checked:
            self._settle()
        else:
            self._keep_order()
        pressed = w.key_down(0x01) or w.key_down(0x02)
        if pressed and not self._pressed:
            pt = w.POINT()
            w.user32.GetCursorPos(ctypes.byref(pt))
            if self._elsewhere(_u.GetAncestor(_u.WindowFromPoint(pt), 2)):
                self.wanted = False                          # clicking anywhere else folds it up, like the bar
        self._pressed = pressed
        front = _u.GetForegroundWindow()
        if self._inside and self._mine(front):
            self._was_front = True
        elif self._was_front and self._elsewhere(front):
            self.wanted = False
