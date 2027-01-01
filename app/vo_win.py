"""Thin ctypes layer over the Win32 calls the program needs (standard library only)."""
import ctypes
import os
from ctypes import wintypes as wt

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
shell32 = ctypes.WinDLL("shell32", use_last_error=True)
version = ctypes.WinDLL("version", use_last_error=True)

LRESULT = ctypes.c_ssize_t
WPARAM = ctypes.c_size_t
LPARAM = ctypes.c_ssize_t
HCURSOR = wt.HANDLE
HICON = wt.HANDLE
HBRUSH = wt.HANDLE
HMENU = wt.HANDLE

WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wt.HWND, wt.UINT, WPARAM, LPARAM)

# ---- constants -----------------------------------------------------------
WS_POPUP = 0x80000000
WS_EX_TOPMOST = 0x00000008
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_LAYERED = 0x00080000
WS_EX_NOACTIVATE = 0x08000000
CS_DBLCLKS = 0x0008
SW_SHOWNOACTIVATE = 4
SW_RESTORE = 9
SW_SHOW = 5
SWP_NOSIZE = 0x1
SWP_NOMOVE = 0x2
SWP_NOACTIVATE = 0x10
SWP_SHOWWINDOW = 0x40
HWND_TOPMOST = wt.HWND(-1)
ULW_ALPHA = 2
AC_SRC_OVER = 0
AC_SRC_ALPHA = 1
WM_DESTROY = 0x0002
WM_CLOSE = 0x0010
WM_QUIT = 0x0012
WM_TIMER = 0x0113
WM_MOUSEACTIVATE = 0x0021
WM_NCHITTEST = 0x0084
WM_LBUTTONDBLCLK = 0x0203
WM_RBUTTONUP = 0x0205
WM_DPICHANGED = 0x02E0
WM_DISPLAYCHANGE = 0x007E
WM_NULL = 0
WM_APP = 0x8000
MA_NOACTIVATE = 3
HTCLIENT = 1
TPM_RETURNCMD = 0x0100
TPM_NONOTIFY = 0x0080
TPM_RIGHTBUTTON = 0x0002
MF_STRING = 0
MF_SEPARATOR = 0x800
SM_CXSCREEN = 0
SM_CYSCREEN = 1
DIB_RGB_COLORS = 0
BI_RGB = 0
INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004
VK_SHIFT = 0x10
VK_CONTROL = 0x11
VK_MENU = 0x12
VK_LWIN = 0x5B
VK_RWIN = 0x5C
VK_LSHIFT = 0xA0
VK_RSHIFT = 0xA1
VK_LCONTROL = 0xA2
VK_RCONTROL = 0xA3
VK_LMENU = 0xA4
VK_RMENU = 0xA5
VK_MASK = 0xE8  # unassigned key used to cancel the "Alt alone opens the menu" gesture
ERROR_ALREADY_EXISTS = 183
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


class POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class SIZE(ctypes.Structure):
    _fields_ = [("cx", ctypes.c_long), ("cy", ctypes.c_long)]


class MSG(ctypes.Structure):
    _fields_ = [("hwnd", wt.HWND), ("message", wt.UINT), ("wParam", WPARAM),
                ("lParam", LPARAM), ("time", wt.DWORD), ("pt", POINT)]


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [("cbSize", wt.UINT), ("style", wt.UINT), ("lpfnWndProc", WNDPROC),
                ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int),
                ("hInstance", wt.HINSTANCE), ("hIcon", HICON), ("hCursor", HCURSOR),
                ("hbrBackground", HBRUSH), ("lpszMenuName", wt.LPCWSTR),
                ("lpszClassName", wt.LPCWSTR), ("hIconSm", HICON)]


class BLENDFUNCTION(ctypes.Structure):
    _fields_ = [("BlendOp", ctypes.c_ubyte), ("BlendFlags", ctypes.c_ubyte),
                ("SourceConstantAlpha", ctypes.c_ubyte), ("AlphaFormat", ctypes.c_ubyte)]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wt.DWORD), ("biWidth", ctypes.c_long), ("biHeight", ctypes.c_long),
                ("biPlanes", wt.WORD), ("biBitCount", wt.WORD), ("biCompression", wt.DWORD),
                ("biSizeImage", wt.DWORD), ("biXPelsPerMeter", ctypes.c_long),
                ("biYPelsPerMeter", ctypes.c_long), ("biClrUsed", wt.DWORD),
                ("biClrImportant", wt.DWORD)]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wt.DWORD * 3)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wt.WORD), ("wScan", wt.WORD), ("dwFlags", wt.DWORD),
                ("time", wt.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", ctypes.c_long), ("dy", ctypes.c_long), ("mouseData", wt.DWORD),
                ("dwFlags", wt.DWORD), ("time", wt.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wt.DWORD), ("wParamL", wt.WORD), ("wParamH", wt.WORD)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wt.DWORD), ("u", _INPUTUNION)]


# ---- signatures ----------------------------------------------------------
user32.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, WPARAM, LPARAM]
user32.DefWindowProcW.restype = LRESULT
user32.RegisterClassExW.argtypes = [ctypes.POINTER(WNDCLASSEXW)]
user32.RegisterClassExW.restype = wt.ATOM
user32.CreateWindowExW.argtypes = [wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD, ctypes.c_int,
                                   ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.HWND, HMENU,
                                   wt.HINSTANCE, wt.LPVOID]
user32.CreateWindowExW.restype = wt.HWND
user32.ShowWindow.argtypes = [wt.HWND, ctypes.c_int]
user32.SetWindowPos.argtypes = [wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                ctypes.c_int, wt.UINT]
user32.GetMessageW.argtypes = [ctypes.POINTER(MSG), wt.HWND, wt.UINT, wt.UINT]
user32.TranslateMessage.argtypes = [ctypes.POINTER(MSG)]
user32.DispatchMessageW.argtypes = [ctypes.POINTER(MSG)]
user32.DispatchMessageW.restype = LRESULT
user32.PostMessageW.argtypes = [wt.HWND, wt.UINT, WPARAM, LPARAM]
user32.SetTimer.argtypes = [wt.HWND, ctypes.c_size_t, wt.UINT, wt.LPVOID]
user32.SetTimer.restype = ctypes.c_size_t
user32.KillTimer.argtypes = [wt.HWND, ctypes.c_size_t]
user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
user32.GetAsyncKeyState.restype = ctypes.c_short
user32.GetForegroundWindow.restype = wt.HWND
user32.SetForegroundWindow.argtypes = [wt.HWND]
user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
user32.GetWindowTextW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
user32.GetClassNameW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
user32.IsWindowVisible.argtypes = [wt.HWND]
user32.SendInput.argtypes = [wt.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
user32.SendInput.restype = wt.UINT
user32.GetCursorPos.argtypes = [ctypes.POINTER(POINT)]
user32.CreatePopupMenu.restype = HMENU
user32.AppendMenuW.argtypes = [HMENU, wt.UINT, ctypes.c_size_t, wt.LPCWSTR]
user32.TrackPopupMenu.argtypes = [HMENU, wt.UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                  wt.HWND, wt.LPVOID]
user32.DestroyMenu.argtypes = [HMENU]
user32.DestroyWindow.argtypes = [wt.HWND]
user32.GetDC.argtypes = [wt.HWND]
user32.GetDC.restype = wt.HDC
user32.ReleaseDC.argtypes = [wt.HWND, wt.HDC]
user32.GetSystemMetrics.argtypes = [ctypes.c_int]
user32.UpdateLayeredWindow.argtypes = [wt.HWND, wt.HDC, ctypes.POINTER(POINT), ctypes.POINTER(SIZE),
                                       wt.HDC, ctypes.POINTER(POINT), wt.COLORREF,
                                       ctypes.POINTER(BLENDFUNCTION), wt.DWORD]
user32.UpdateLayeredWindow.restype = wt.BOOL
user32.EnumWindows.argtypes = [ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM), wt.LPARAM]
user32.LoadCursorW.argtypes = [wt.HINSTANCE, wt.LPCWSTR]
user32.LoadCursorW.restype = HCURSOR
user32.SetCursor.argtypes = [HCURSOR]
user32.IsIconic.argtypes = [wt.HWND]
user32.GetKeyboardLayout.argtypes = [wt.DWORD]

gdi32.CreateCompatibleDC.argtypes = [wt.HDC]
gdi32.CreateCompatibleDC.restype = wt.HDC
gdi32.CreateDIBSection.argtypes = [wt.HDC, ctypes.POINTER(BITMAPINFO), wt.UINT,
                                   ctypes.POINTER(ctypes.c_void_p), wt.HANDLE, wt.DWORD]
gdi32.CreateDIBSection.restype = wt.HBITMAP
gdi32.SelectObject.argtypes = [wt.HDC, wt.HGDIOBJ]
gdi32.SelectObject.restype = wt.HGDIOBJ
gdi32.DeleteObject.argtypes = [wt.HGDIOBJ]
gdi32.DeleteDC.argtypes = [wt.HDC]

kernel32.GetModuleHandleW.argtypes = [wt.LPCWSTR]
kernel32.GetModuleHandleW.restype = wt.HMODULE
kernel32.CreateMutexW.argtypes = [wt.LPVOID, wt.BOOL, wt.LPCWSTR]
kernel32.CreateMutexW.restype = wt.HANDLE
kernel32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
kernel32.OpenProcess.restype = wt.HANDLE
kernel32.CloseHandle.argtypes = [wt.HANDLE]
kernel32.QueryFullProcessImageNameW.argtypes = [wt.HANDLE, wt.DWORD, wt.LPWSTR,
                                                ctypes.POINTER(wt.DWORD)]

version.GetFileVersionInfoSizeW.argtypes = [wt.LPCWSTR, ctypes.POINTER(wt.DWORD)]
version.GetFileVersionInfoSizeW.restype = wt.DWORD
version.GetFileVersionInfoW.argtypes = [wt.LPCWSTR, wt.DWORD, wt.DWORD, wt.LPVOID]
version.VerQueryValueW.argtypes = [wt.LPVOID, wt.LPCWSTR, ctypes.POINTER(ctypes.c_void_p),
                                   ctypes.POINTER(wt.UINT)]


# ---- helpers -------------------------------------------------------------
def make_dpi_aware():
    """Per-monitor v2 so the bar is drawn with real device pixels (sharp at high DPI)."""
    try:
        user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except Exception:
        try:
            ctypes.WinDLL("shcore").SetProcessDpiAwareness(2)
        except Exception:
            try:
                user32.SetProcessDPIAware()
            except Exception:
                pass


def system_scale():
    try:
        return max(1.0, user32.GetDpiForSystem() / 96.0)
    except Exception:
        return 1.0


def can_interrupt():
    """Is this a fair moment to bring something up? You have used the PC in the last minute, and Windows would show a notification:
    no full-screen game or video, no presentation, no do-not-disturb."""
    class Last(ctypes.Structure):
        _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]
    last = Last(ctypes.sizeof(Last), 0)
    if not user32.GetLastInputInfo(ctypes.byref(last)):
        return False
    if (ctypes.windll.kernel32.GetTickCount() - last.dwTime) & 0xFFFFFFFF > 60000:
        return False
    state = ctypes.c_int(0)
    return ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(state)) != 0 or state.value == 5


def keep_awake(on):
    """While on, Windows doesn't put the PC to sleep by itself (the screen may still switch off). Call it from one and the same thread."""
    ctypes.windll.kernel32.SetThreadExecutionState(ctypes.c_uint(0x80000000 | (0x00000001 if on else 0)))


_RM = [0.0, False]


def reduce_motion():
    """True when Windows 'Show animations' is off (Settings > Accessibility > Visual effects). Checked at most every two seconds."""
    import time as _t
    now = _t.monotonic()
    if now - _RM[0] > 2.0:
        _RM[0] = now
        try:
            on = ctypes.c_int(1)
            user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(on), 0)      # SPI_GETCLIENTAREAANIMATION
            _RM[1] = not on.value
        except Exception:
            _RM[1] = False
    return _RM[1]


def key_down(vk):
    return bool(user32.GetAsyncKeyState(vk) & 0x8000)


def _key_input(vk=0, scan=0, flags=0):
    i = INPUT()
    i.type = INPUT_KEYBOARD
    i.ki = KEYBDINPUT(vk, scan, flags, 0, 0)
    return i


def tap_mask_key():
    """Press and release an unassigned key: Windows then no longer treats the Alt press as
    'Alt alone', so releasing Alt will not open the target program's menu bar."""
    arr = (INPUT * 2)(_key_input(VK_MASK), _key_input(VK_MASK, 0, KEYEVENTF_KEYUP))
    user32.SendInput(2, arr, ctypes.sizeof(INPUT))


def send_unicode_text(text, per_char_delay=0.0):
    """Type text into the focused window with SendInput, one UTF-16 unit at a time."""
    import time
    units = []
    data = text.encode("utf-16-le")
    for k in range(0, len(data), 2):
        units.append(data[k] | (data[k + 1] << 8))
    batch = []
    for u in units:
        if u == 0x0A:  # newline -> Enter key
            batch.append(_key_input(0x0D))
            batch.append(_key_input(0x0D, 0, KEYEVENTF_KEYUP))
            continue
        batch.append(_key_input(0, u, KEYEVENTF_UNICODE))
        batch.append(_key_input(0, u, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP))
    # send in small chunks so slow targets keep up
    step = 40
    ok = True
    for k in range(0, len(batch), step):
        part = batch[k:k + step]
        arr = (INPUT * len(part))(*part)
        if user32.SendInput(len(part), arr, ctypes.sizeof(INPUT)) != len(part):
            ok = False                                       # blocked (for example by an elevated window)
        time.sleep(0.004 if not per_char_delay else per_char_delay)
    return ok


def set_clipboard_text(text):
    """Put text on the clipboard (used when typing into the original window isn't possible)."""
    k32 = ctypes.windll.kernel32
    k32.GlobalAlloc.restype = ctypes.c_void_p
    k32.GlobalLock.restype = ctypes.c_void_p
    k32.GlobalLock.argtypes = [ctypes.c_void_p]
    k32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    user32.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
    data = (text + "\0").encode("utf-16-le")
    h = k32.GlobalAlloc(0x0042, len(data))
    p = k32.GlobalLock(h)
    ctypes.memmove(p, data, len(data))
    k32.GlobalUnlock(h)
    if not user32.OpenClipboard(None):
        return False
    try:
        user32.EmptyClipboard()
        user32.SetClipboardData(13, h)                       # CF_UNICODETEXT
    finally:
        user32.CloseClipboard()
    return True


def get_clipboard_text():
    """The text on the clipboard ('' if there is none)."""
    k32 = ctypes.windll.kernel32
    user32.GetClipboardData.restype = ctypes.c_void_p
    k32.GlobalLock.restype = ctypes.c_void_p
    k32.GlobalLock.argtypes = [ctypes.c_void_p]
    k32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    if not user32.OpenClipboard(None):
        return ""
    try:
        h = user32.GetClipboardData(13)                      # CF_UNICODETEXT
        if not h:
            return ""
        p = k32.GlobalLock(h)
        if not p:
            return ""
        try:
            return ctypes.wstring_at(p)
        finally:
            k32.GlobalUnlock(h)
    finally:
        user32.CloseClipboard()


# ---- copying what is highlighted, without losing what was on the clipboard ----
_NOT_MEMORY = {2, 3, 9, 14, 0x80, 0x82, 0x83, 0x8E}          # pictures and metafiles held as drawing handles (Windows rebuilds them from the others)


def _clip_api():
    k32 = ctypes.windll.kernel32
    k32.GlobalAlloc.restype = ctypes.c_void_p
    k32.GlobalAlloc.argtypes = [ctypes.c_uint, ctypes.c_size_t]
    k32.GlobalLock.restype = ctypes.c_void_p
    k32.GlobalLock.argtypes = [ctypes.c_void_p]
    k32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    k32.GlobalSize.restype = ctypes.c_size_t
    k32.GlobalSize.argtypes = [ctypes.c_void_p]
    user32.GetClipboardData.restype = ctypes.c_void_p
    user32.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
    user32.EnumClipboardFormats.argtypes = [ctypes.c_uint]
    return k32


def _open_clipboard():
    import time
    for _ in range(20):                                     # another program may have it open for a moment
        if user32.OpenClipboard(None):
            return True
        time.sleep(0.01)
    return False


def clipboard_snapshot():
    """Everything on the clipboard as [(format, bytes)], or None if it couldn't be read."""
    k32 = _clip_api()
    if not _open_clipboard():
        return None
    out = []
    try:
        fmt = user32.EnumClipboardFormats(0)
        while fmt:
            if fmt not in _NOT_MEMORY and not 0x300 <= fmt <= 0x3FF:
                h = user32.GetClipboardData(fmt)
                size = k32.GlobalSize(h) if h else 0
                p = k32.GlobalLock(h) if size else None
                if p:
                    try:
                        out.append((fmt, ctypes.string_at(p, size)))
                    finally:
                        k32.GlobalUnlock(h)
            fmt = user32.EnumClipboardFormats(fmt)
    finally:
        user32.CloseClipboard()
    return out


def clipboard_restore(items):
    k32 = _clip_api()
    if items is None or not _open_clipboard():
        return False
    try:
        user32.EmptyClipboard()
        for fmt, data in items:
            h = k32.GlobalAlloc(0x0042, len(data))
            p = k32.GlobalLock(h)
            ctypes.memmove(p, data, len(data))
            k32.GlobalUnlock(h)
            user32.SetClipboardData(fmt, h)
    finally:
        user32.CloseClipboard()
    return True


def _press_copy():
    """Ctrl+Insert: copies like Ctrl+C, but in a terminal it can never stop the running program."""
    keys = (_key_input(0x11), _key_input(0x2D, 0, 0x0001), _key_input(0x2D, 0, 0x0001 | KEYEVENTF_KEYUP), _key_input(0x11, 0, KEYEVENTF_KEYUP))
    arr = (INPUT * 4)(*keys)
    user32.SendInput(4, arr, ctypes.sizeof(INPUT))


def copy_selection(hwnd):
    """The text highlighted in that window ('' if none). The clipboard is left as it was."""
    import time
    if not hwnd:
        return ""
    user32.GetForegroundWindow.restype = wt.HWND
    end = time.monotonic() + 1.5
    while time.monotonic() < end and any(key_down(k) for k in (0x10, 0x11, 0x12, 0x5B, 0x5C)):
        time.sleep(0.02)                                    # wait until you have let go of the keys
    if user32.GetForegroundWindow() != hwnd or any(key_down(k) for k in (0x10, 0x11, 0x12, 0x5B, 0x5C)):
        return ""                                           # another window, or keys still held: don't press anything
    before = clipboard_snapshot()
    if before is None:
        return ""
    number = user32.GetClipboardSequenceNumber()
    _press_copy()
    end = time.monotonic() + 0.7
    while time.monotonic() < end and user32.GetClipboardSequenceNumber() == number:
        time.sleep(0.02)
    if user32.GetClipboardSequenceNumber() == number:
        return ""                                           # nothing was highlighted
    time.sleep(0.05)
    try:
        return get_clipboard_text()
    finally:
        clipboard_restore(before)


def paste_over(hwnd, text):
    """Paste text into that window over whatever is selected, then give the clipboard back. A paste, not typing, so a new
    line can't press Enter and send a half-written message."""
    import time
    user32.GetForegroundWindow.restype = wt.HWND
    if user32.GetForegroundWindow() != hwnd:
        user32.SetForegroundWindow(hwnd)
        time.sleep(0.15)
    if user32.GetForegroundWindow() != hwnd or any(key_down(k) for k in (0x10, 0x11, 0x12, 0x5B, 0x5C)):
        return False
    before = clipboard_snapshot()
    if before is None or not set_clipboard_text(text):
        return False
    arr = (INPUT * 4)(_key_input(0x11), _key_input(0x56), _key_input(0x56, 0, KEYEVENTF_KEYUP), _key_input(0x11, 0, KEYEVENTF_KEYUP))
    user32.SendInput(4, arr, ctypes.sizeof(INPUT))
    time.sleep(0.5)                                             # let the program read the clipboard before it is restored
    clipboard_restore(before)
    return True


def get_clipboard_files():
    """Paths of the files copied in Explorer (Ctrl+C on a file), or []."""
    user32.GetClipboardData.restype = ctypes.c_void_p
    shell32 = ctypes.windll.shell32
    shell32.DragQueryFileW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_wchar_p, ctypes.c_uint]
    if not user32.OpenClipboard(None):
        return []
    try:
        h = user32.GetClipboardData(15)                      # CF_HDROP
        if not h:
            return []
        out = []
        for i in range(shell32.DragQueryFileW(h, 0xFFFFFFFF, None, 0)):
            n = shell32.DragQueryFileW(h, i, None, 0)
            buf = ctypes.create_unicode_buffer(n + 1)
            shell32.DragQueryFileW(h, i, buf, n + 1)
            out.append(buf.value)
        return out
    finally:
        user32.CloseClipboard()


def window_title(hwnd):
    buf = ctypes.create_unicode_buffer(512)
    user32.GetWindowTextW(hwnd, buf, 512)
    return buf.value


def window_class(hwnd):
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def process_path(hwnd):
    pid = wt.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if not pid.value:
        return ""
    h = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        n = wt.DWORD(1024)
        if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)):
            return buf.value
        return ""
    finally:
        kernel32.CloseHandle(h)


def _file_description(path):
    try:
        dummy = wt.DWORD(0)
        size = version.GetFileVersionInfoSizeW(path, ctypes.byref(dummy))
        if not size:
            return ""
        buf = ctypes.create_string_buffer(size)
        if not version.GetFileVersionInfoW(path, 0, size, buf):
            return ""
        ptr = ctypes.c_void_p()
        ln = wt.UINT(0)
        if not version.VerQueryValueW(buf, "\\VarFileInfo\\Translation", ctypes.byref(ptr),
                                      ctypes.byref(ln)) or ln.value < 4:
            langs = ["040904B0", "040904E4"]
        else:
            lang, cp = ctypes.cast(ptr, ctypes.POINTER(ctypes.c_ushort * 2)).contents
            langs = ["%04X%04X" % (lang, cp), "040904B0", "040904E4"]
        for l in langs:
            if version.VerQueryValueW(buf, "\\StringFileInfo\\%s\\FileDescription" % l,
                                      ctypes.byref(ptr), ctypes.byref(ln)) and ln.value:
                s = ctypes.wstring_at(ptr.value, ln.value).strip("\x00 ").strip()
                if s:
                    return s
    except Exception:
        pass
    return ""


_APP_NAMES = {
    "chrome": "Google Chrome", "msedge": "Microsoft Edge", "firefox": "Firefox",
    "notepad": "Notepad", "code": "Visual Studio Code", "winword": "Word", "excel": "Excel",
    "outlook": "Outlook", "powerpnt": "PowerPoint", "slack": "Slack", "discord": "Discord",
    "teams": "Microsoft Teams", "ms-teams": "Microsoft Teams", "windowsterminal": "Windows Terminal",
    "explorer": "File Explorer", "whatsapp": "WhatsApp", "telegram": "Telegram",
    "cmd": "Command Prompt", "powershell": "PowerShell", "wordpad": "WordPad",
}


def app_name_for_window(hwnd):
    """Friendly name of the program that owns the given window."""
    path = process_path(hwnd)
    if not path:
        return "Unknown app"
    stem = os.path.splitext(os.path.basename(path))[0]
    if stem.lower() in _APP_NAMES:
        return _APP_NAMES[stem.lower()]
    desc = _file_description(path)
    if desc and len(desc) <= 40 and desc.lower() not in ("application", "host process"):
        return desc
    return stem.replace("_", " ").replace("-", " ").title()


def find_windows(title_prefix, class_name=None):
    found = []

    @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def cb(hwnd, lp):
        if user32.IsWindowVisible(hwnd):
            if window_title(hwnd).startswith(title_prefix) and (
                    class_name is None or window_class(hwnd) == class_name):
                found.append(hwnd)
        return True

    user32.EnumWindows(cb, 0)
    return found


# ---- notification-area (tray) icon ------------------------------------------------------
shell32 = ctypes.WinDLL("shell32", use_last_error=True)
WM_TRAY = WM_APP + 1
WM_ACTIVATE = 0x0006
WM_CHAR = 0x0102
WM_KEYDOWN = 0x0100
MF_POPUP = 0x10
MF_CHECKED = 0x8
MF_GRAYED = 0x1
GWL_EXSTYLE = -20


class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [("cbSize", wt.DWORD), ("hWnd", wt.HWND), ("uID", wt.UINT), ("uFlags", wt.UINT),
                ("uCallbackMessage", wt.UINT), ("hIcon", wt.HANDLE), ("szTip", wt.WCHAR * 128),
                ("dwState", wt.DWORD), ("dwStateMask", wt.DWORD), ("szInfo", wt.WCHAR * 256),
                ("uVersion", wt.UINT), ("szInfoTitle", wt.WCHAR * 64), ("dwInfoFlags", wt.DWORD),
                ("guidItem", ctypes.c_ubyte * 16), ("hBalloonIcon", wt.HANDLE)]


shell32.Shell_NotifyIconW.argtypes = [wt.DWORD, ctypes.POINTER(NOTIFYICONDATAW)]
shell32.Shell_NotifyIconW.restype = wt.BOOL
user32.LoadImageW.argtypes = [wt.HINSTANCE, wt.LPCWSTR, wt.UINT, ctypes.c_int, ctypes.c_int, wt.UINT]
user32.LoadImageW.restype = wt.HANDLE
user32.GetWindowLongW.argtypes = [wt.HWND, ctypes.c_int]
user32.GetWindowLongW.restype = ctypes.c_long
user32.SetWindowLongW.argtypes = [wt.HWND, ctypes.c_int, ctypes.c_long]
user32.SetFocus.argtypes = [wt.HWND]
user32.AttachThreadInput.argtypes = [wt.DWORD, wt.DWORD, wt.BOOL]
user32.RegisterWindowMessageW.argtypes = [wt.LPCWSTR]
user32.RegisterWindowMessageW.restype = wt.UINT
user32.AppendMenuW.argtypes = [HMENU, wt.UINT, ctypes.c_size_t, wt.LPCWSTR]
kernel32.GetCurrentThreadId.restype = wt.DWORD
_tray_icon = [None]


def tray_nid(hwnd):
    nid = NOTIFYICONDATAW()
    nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
    nid.hWnd = hwnd
    nid.uID = 1
    return nid


def tray_add(hwnd, ico_path, tip):
    if _tray_icon[0] is None and os.path.isfile(ico_path):
        _tray_icon[0] = user32.LoadImageW(None, ico_path, 1, 32, 32, 0x10)
    nid = tray_nid(hwnd)
    nid.uFlags = 1 | 2 | 4              # message | icon | tip
    nid.uCallbackMessage = WM_TRAY
    nid.hIcon = _tray_icon[0]
    nid.szTip = tip
    return shell32.Shell_NotifyIconW(0, ctypes.byref(nid))


def tray_remove(hwnd):
    shell32.Shell_NotifyIconW(2, ctypes.byref(tray_nid(hwnd)))


def grab_focus(hwnd):
    """Make our (normally non-activating) bar the keyboard target. Returns the previous foreground window."""
    prev = user32.GetForegroundWindow()
    ex = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
    user32.SetWindowLongW(hwnd, GWL_EXSTYLE, ex & ~WS_EX_NOACTIVATE)
    me = kernel32.GetCurrentThreadId()
    other = user32.GetWindowThreadProcessId(prev, None) if prev else 0
    if other and other != me:
        user32.AttachThreadInput(me, other, True)
    user32.keybd_event(VK_MENU, 0, 0, 0)          # a synthetic Alt press lets us take the foreground
    user32.keybd_event(VK_MENU, 0, 2, 0)
    user32.BringWindowToTop(hwnd)
    user32.SetForegroundWindow(hwnd)
    user32.SetFocus(hwnd)
    if other and other != me:
        user32.AttachThreadInput(me, other, False)
    return prev


def give_focus_back(hwnd, prev):
    ex = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
    user32.SetWindowLongW(hwnd, GWL_EXSTYLE, ex | WS_EX_NOACTIVATE)
    if prev and prev != hwnd:
        user32.SetForegroundWindow(prev)
