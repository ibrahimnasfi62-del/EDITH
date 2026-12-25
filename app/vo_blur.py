"""Frosted backdrop: a blurred copy of the desktop behind the bar, drawn under the bar's see-through parts.
The bar window is excluded from screen capture, so the copy never contains the bar itself."""
import ctypes
import threading
import time

import vo_gfx as gfx
import vo_win as w

try:
    from PIL import Image, ImageFilter, ImageEnhance
except ImportError:                                    # no Pillow: no frosting, everything else works
    Image = None

SRCCOPY, CAPTUREBLT = 0x00CC0020, 0x40000000
WDA_EXCLUDEFROMCAPTURE = 0x11


def exclude_from_capture(hwnd):
    try:
        return bool(ctypes.windll.user32.SetWindowDisplayAffinity(ctypes.c_void_p(hwnd), WDA_EXCLUDEFROMCAPTURE))
    except Exception:
        return False


class Backdrop:
    """A blurred picture of the desktop, as a GDI+ bitmap the bar's canvas can draw."""

    def __init__(self, bgra, width, height):
        self.w, self.h = width, height
        self._buf = (ctypes.c_ubyte * len(bgra)).from_buffer_copy(bgra)
        self.bitmap = ctypes.c_void_p()
        gfx.gp.GdipCreateBitmapFromScan0(width, height, width * 4, gfx.PixelFormat32bppPARGB, ctypes.addressof(self._buf), ctypes.byref(self.bitmap))

    def close(self):
        if self.bitmap:
            gfx.gp.GdipDisposeImage(self.bitmap)
            self.bitmap = None


def grab(x, y, width, height):
    """Raw BGRA bytes of the screen rectangle, or None."""
    g32, u32 = ctypes.windll.gdi32, ctypes.windll.user32
    g32.CreateCompatibleDC.restype = ctypes.c_void_p
    g32.CreateDIBSection.restype = ctypes.c_void_p
    g32.SelectObject.restype = ctypes.c_void_p
    g32.BitBlt.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_uint]
    u32.GetDC.restype = ctypes.c_void_p
    screen = u32.GetDC(None)
    try:
        dc = g32.CreateCompatibleDC(ctypes.c_void_p(screen))
        bi = w.BITMAPINFO()
        bi.bmiHeader.biSize = ctypes.sizeof(w.BITMAPINFOHEADER)
        bi.bmiHeader.biWidth, bi.bmiHeader.biHeight = width, -height
        bi.bmiHeader.biPlanes, bi.bmiHeader.biBitCount, bi.bmiHeader.biCompression = 1, 32, w.BI_RGB
        bits = ctypes.c_void_p()
        g32.CreateDIBSection.argtypes = [ctypes.c_void_p, ctypes.POINTER(w.BITMAPINFO), ctypes.c_uint, ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p, ctypes.c_uint]
        bmp = g32.CreateDIBSection(ctypes.c_void_p(screen), ctypes.byref(bi), 0, ctypes.byref(bits), None, 0)
        old = g32.SelectObject(ctypes.c_void_p(dc), ctypes.c_void_p(bmp))
        ok = g32.BitBlt(ctypes.c_void_p(dc), 0, 0, width, height, ctypes.c_void_p(screen), x, y, SRCCOPY | CAPTUREBLT)
        data = ctypes.string_at(bits.value, width * height * 4) if ok else None
        g32.SelectObject(ctypes.c_void_p(dc), ctypes.c_void_p(old))
        g32.DeleteObject(ctypes.c_void_p(bmp))
        g32.DeleteDC(ctypes.c_void_p(dc))
        return data
    finally:
        u32.ReleaseDC(None, ctypes.c_void_p(screen))


def frost(raw, width, height, strength=2.5):
    """Blur the capture (shrunk first so it's fast), slightly darkened and more colourful, like frosted glass. -> BGRA bytes"""
    im = Image.frombuffer("RGBA", (width, height), raw, "raw", "BGRA", 0, 1).convert("RGB")
    k = 3
    small = im.resize((max(1, width // k), max(1, height // k)), Image.BILINEAR)
    small = small.filter(ImageFilter.GaussianBlur(strength))
    small = ImageEnhance.Color(small).enhance(1.1)
    small = ImageEnhance.Brightness(small).enhance(0.92)
    big = small.resize((width, height), Image.BILINEAR).convert("RGBA")
    return big.tobytes("raw", "BGRA")


class Frost:
    """Keeps one fresh backdrop for the bar: grabbed on a background thread so drawing never waits for it."""

    def __init__(self):
        self.current = None
        self._busy = False
        self.stamp = 0.0
        self.enabled = Image is not None
        self.log = None

    def request(self, x, y, width, height):
        if not self.enabled or self._busy or width < 8 or height < 8:
            return
        self._busy = True
        threading.Thread(target=self._work, args=(x, y, width, height), name="frost", daemon=True).start()

    def _work(self, x, y, width, height):
        try:
            raw = grab(x, y, width, height)
            if raw:
                new = Backdrop(frost(raw, width, height), width, height)
                old, self.current = self.current, new
                self.stamp = time.monotonic()
                if old:
                    threading.Timer(0.5, old.close).start()          # a frame may still be drawing it
        except Exception as exc:
            self.enabled = False
            if self.log:
                self.log("frosted backdrop failed: %r" % (exc,))
        finally:
            self._busy = False

    def drop(self):
        old, self.current = self.current, None
        self.stamp = 0.0
        if old:
            threading.Timer(0.5, old.close).start()
