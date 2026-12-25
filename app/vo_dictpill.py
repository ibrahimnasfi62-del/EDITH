"""The dictation pill: while you hold the dictation keys a small black pill with a live voice animation shows at the bottom
of the screen (just above the taskbar). It never takes focus and clicks pass through it."""
import ctypes
import time
from ctypes import wintypes as wt

import vo_gfx as gfx
import vo_win as w
import vo_bar

WIN_W, WIN_H = 150, 70
PILL_W, PILL_H = 92, 32
BARS = 9
WS_EX_TRANSPARENT = 0x00000020


class PillWindow:
    CLASS = "VoiceNotchDictPill"
    TIMER_ID = 3

    def __init__(self, ctl):
        self.ctl = ctl
        self.hwnd = None
        self.scale = w.system_scale()
        self._wndproc = w.WNDPROC(self._proc)
        self.a = 0.0                      # 0 hidden .. 1 fully shown
        self._last = time.monotonic()
        self._since = 0.0
        self._was_active = False
        self._dc = self._bmp = self._old = self._cv = None
        self._bits = ctypes.c_void_p()
        self._shown = False

    def create(self):
        hinst = w.kernel32.GetModuleHandleW(None)
        wc = w.WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(w.WNDCLASSEXW)
        wc.lpfnWndProc = self._wndproc
        wc.hInstance = hinst
        wc.lpszClassName = self.CLASS
        w.user32.RegisterClassExW(ctypes.byref(wc))
        ex = w.WS_EX_LAYERED | w.WS_EX_TOPMOST | w.WS_EX_TOOLWINDOW | w.WS_EX_NOACTIVATE | WS_EX_TRANSPARENT
        self.hwnd = w.user32.CreateWindowExW(ex, self.CLASS, "EDITH dictation pill", w.WS_POPUP, 0, 0, 10, 10, None, None, hinst, None)
        self._make_surface()
        w.user32.SetTimer(self.hwnd, self.TIMER_ID, 16, None)

    def _make_surface(self):
        self.pw, self.ph = int(round(WIN_W * self.scale)), int(round(WIN_H * self.scale))
        screen = w.user32.GetDC(None)
        self._dc = w.gdi32.CreateCompatibleDC(screen)
        bi = w.BITMAPINFO()
        bi.bmiHeader.biSize = ctypes.sizeof(w.BITMAPINFOHEADER)
        bi.bmiHeader.biWidth = self.pw
        bi.bmiHeader.biHeight = -self.ph
        bi.bmiHeader.biPlanes = 1
        bi.bmiHeader.biBitCount = 32
        bi.bmiHeader.biCompression = w.BI_RGB
        self._bmp = w.gdi32.CreateDIBSection(screen, ctypes.byref(bi), w.DIB_RGB_COLORS, ctypes.byref(self._bits), None, 0)
        w.user32.ReleaseDC(None, screen)
        self._old = w.gdi32.SelectObject(self._dc, self._bmp)
        self._cv = gfx.Canvas(self.pw, self.ph, self.scale, scan0=self._bits.value)

    def _position(self):
        rc = wt.RECT()
        w.user32.SystemParametersInfoW(48, 0, ctypes.byref(rc), 0)          # SPI_GETWORKAREA: the screen without the taskbar
        self.x = int((rc.left + rc.right - self.pw) / 2)
        self.y = int(rc.bottom - self.ph - 2 * self.scale)

    def _active(self):
        c = self.ctl
        return c.listen_kind == "dictation" and c.mode in ("listening", "transcribing")

    def tick(self):
        now = time.monotonic()
        dt, self._last = now - self._last, now
        act = self._active()
        if act and not self._was_active:
            self._since = now
        self._was_active = act
        self.a = min(1.0, self.a + dt / 0.16) if act else max(0.0, self.a - dt / 0.14)
        if self.a <= 0.0:
            if self._shown:
                w.user32.ShowWindow(self.hwnd, 0)
                self._shown = False
            return
        self._draw(now)

    def _draw(self, now):
        cv = self._cv
        cv.clear()
        e = 1 - (1 - self.a) ** 3
        sc = 0.82 + 0.18 * e
        cx, cy = WIN_W / 2.0, WIN_H / 2.0
        pw, ph = PILL_W * sc, PILL_H * sc
        x, y = cx - pw / 2, cy - ph / 2
        for k in (6, 4, 2):                                                  # soft shadow
            cv.fill_round_rect(x - k, y - k + 2, pw + 2 * k, ph + 2 * k, ph / 2 + k, gfx.argb(0, 0, 0, 0.05 * e))
        cv.fill_round_rect(x, y, pw, ph, ph / 2, gfx.argb(0, 0, 0, 0.97 * e))
        c = self.ctl
        t = now
        if c.mode == "listening":
            wv = list(c.wave)[-BARS:]
            wv = [vo_bar.WAVE_MIN_H] * (BARS - len(wv)) + wv
            span = BARS * 6.0 - 3.0
            for i, h in enumerate(wv):
                tb = max(0.0, min(1.0, (h - vo_bar.WAVE_MIN_H) / (vo_bar.WAVE_MAX_H - vo_bar.WAVE_MIN_H)))
                hh = (3.0 + tb * 21.0) * sc
                g = int(round(120 + tb ** 1.3 * 135))
                bx = cx - span * sc / 2 + i * 6.0 * sc
                cv.fill_round_rect(bx, cy - hh / 2, 3.0 * sc, hh, 1.5 * sc, gfx.argb(g, g, g, e))
        else:                                                                # transcribing: dots hop one after another
            for i in range(4):
                ph_ = (t / 1.15 - i * 0.13) % 1.0
                h2 = vo_bar._bounce(ph_)
                g = int(round(110 + h2 * 145))
                dx = cx + (i - 1.5) * 9.0 * sc
                cv.fill_ellipse(dx - 2.5 * sc, cy - 2.5 * sc - (0.0 if w.reduce_motion() else 5.0 * h2 * sc), 5.0 * sc, 5.0 * sc, gfx.argb(g, g, g, e))
        self._present()

    def _present(self):
        self._position()
        if not self._shown:
            w.user32.ShowWindow(self.hwnd, w.SW_SHOWNOACTIVATE)
            self._shown = True
        pos = w.POINT(self.x, self.y)
        size = w.SIZE(self.pw, self.ph)
        src = w.POINT(0, 0)
        bf = w.BLENDFUNCTION(w.AC_SRC_OVER, 0, 255, w.AC_SRC_ALPHA)
        w.user32.UpdateLayeredWindow(self.hwnd, None, ctypes.byref(pos), ctypes.byref(size), self._dc, ctypes.byref(src), 0,
                                     ctypes.byref(bf), w.ULW_ALPHA)
        w.user32.SetWindowPos(self.hwnd, w.HWND_TOPMOST, 0, 0, 0, 0, w.SWP_NOMOVE | w.SWP_NOSIZE | w.SWP_NOACTIVATE)

    def _proc(self, hwnd, msg, wp, lp):
        try:
            if msg == w.WM_TIMER and wp == self.TIMER_ID:
                self.tick()
                return 0
            if msg == w.WM_MOUSEACTIVATE:
                return w.MA_NOACTIVATE
        except Exception as exc:
            try:
                self.ctl.log("dictation pill error: %r" % (exc,))
            except Exception:
                pass
        return w.user32.DefWindowProcW(hwnd, msg, wp, lp)

    def destroy(self):
        if self.hwnd:
            w.user32.DestroyWindow(self.hwnd)
            self.hwnd = None
