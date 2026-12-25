"""Logo pri štarte: bez okna a rámu, iba lietadlo a názov priamo na ploche.

Kreslí sa cez GDI+, ktoré je v každom Windows. Netreba nič načítavať, preto sa logo ukáže skôr,
než sa pripraví zvyšok appky. Beží vo vlastnom procese, inak by sa pri načítavaní appky sekalo,
a zmizne, len čo je okno hotové.
"""
import ctypes
import math
import os
import subprocess
import threading
import time
from ctypes import POINTER, Structure, byref, c_float, c_int, c_ubyte, c_uint, c_void_p, c_wchar_p, wintypes

W, H = 680, 340             # rozmer kresby pri mierke 100 %
FLIGHT, FADE = 1.25, .22    # sekundy: prílet lietadla a zmiznutie loga
PATH = ((20, 120), (120, 335), (560, 335), (604, 112))  # oblúk popod názov, končí stúpaním
WORD, WORD_SIZE = "Aviora", 128
NAVY, WHITE, CYAN, BLUE = 0x0B1220, 0xF8FAFC, 0x38BDF8, 0x2563EB
PLANE = (((3, 24), (17.5, 4), (21, 16.5), CYAN), ((21, 16.5), (29, 24), (15, 21.5), BLUE))  # rovnaké tvary ako frontend/img/icon.svg
PLANE_SIZE, NOSE = 3.1, math.atan2(4 - 23, 17.5 - 13)  # mierka a smer, ktorým lietadlo na logu letí

user, gdi, kernel, plus = (ctypes.WinDLL(n) for n in ("user32", "gdi32", "kernel32", "gdiplus"))
WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, c_uint, wintypes.WPARAM, wintypes.LPARAM)


class WNDCLASS(Structure):
    _fields_ = [("style", c_uint), ("proc", WNDPROC), ("a", c_int), ("b", c_int), ("instance", c_void_p), ("icon", c_void_p), ("cursor", c_void_p),
                ("brush", c_void_p), ("menu", c_wchar_p), ("name", c_wchar_p)]


class BITMAPINFO(Structure):
    _fields_ = [("size", wintypes.DWORD), ("w", wintypes.LONG), ("h", wintypes.LONG), ("planes", wintypes.WORD), ("bits", wintypes.WORD), ("rest", wintypes.DWORD * 7)]


class BLEND(Structure):
    _fields_ = [("op", c_ubyte), ("flags", c_ubyte), ("alpha", c_ubyte), ("format", c_ubyte)]


class StartupInput(Structure):
    _fields_ = [("version", c_uint), ("callback", c_void_p), ("no_thread", c_int), ("no_codecs", c_int)]


class RectF(Structure):
    _fields_ = [("x", c_float), ("y", c_float), ("w", c_float), ("h", c_float)]


user.CreateWindowExW.restype = user.GetDC.restype = c_void_p
user.CreateWindowExW.argtypes = [wintypes.DWORD, c_wchar_p, c_wchar_p, wintypes.DWORD, c_int, c_int, c_int, c_int, c_void_p, c_void_p, c_void_p, c_void_p]
user.DefWindowProcW.restype, user.DefWindowProcW.argtypes = ctypes.c_ssize_t, [wintypes.HWND, c_uint, wintypes.WPARAM, wintypes.LPARAM]
user.UpdateLayeredWindow.argtypes = [c_void_p, c_void_p, c_void_p, c_void_p, c_void_p, c_void_p, wintypes.DWORD, c_void_p, wintypes.DWORD]
user.ShowWindow.argtypes, user.DestroyWindow.argtypes, user.ReleaseDC.argtypes = [c_void_p, c_int], [c_void_p], [c_void_p, c_void_p]
gdi.CreateCompatibleDC.restype, gdi.CreateCompatibleDC.argtypes = c_void_p, [c_void_p]
gdi.CreateDIBSection.restype, gdi.CreateDIBSection.argtypes = c_void_p, [c_void_p, c_void_p, c_uint, POINTER(c_void_p), c_void_p, wintypes.DWORD]
gdi.SelectObject.restype, gdi.SelectObject.argtypes = c_void_p, [c_void_p, c_void_p]
gdi.DeleteObject.argtypes = gdi.DeleteDC.argtypes = [c_void_p]
gdi.GetDeviceCaps.argtypes = [c_void_p, c_int]
kernel.GetModuleHandleW.restype, kernel.GetModuleHandleW.argtypes = c_void_p, [c_wchar_p]

kernel.CreateEventW.restype = kernel.OpenEventW.restype = kernel.OpenProcess.restype = c_void_p
kernel.SetEvent.argtypes = [c_void_p]


def P(function, *args):
    """Volanie GDI+: desatinné čísla ako float, prvý neúspech skončí chybou."""
    status = getattr(plus, function)(*(c_float(a) if isinstance(a, float) else a for a in args))
    if status:
        raise OSError("%s: %d" % (function, status))


def made(function, *args):
    out = c_void_p()
    P(function, *args, byref(out))
    return out


def argb(color, alpha=1.0):
    return c_uint(max(0, min(255, round(alpha * 255))) << 24 | color)


def bezier(t):
    u = 1 - t
    k = (u ** 3, 3 * u * u * t, 3 * u * t * t, t ** 3)
    d = (-3 * u * u, 3 * u * u - 6 * u * t, 6 * u * t - 3 * t * t, 3 * t * t)
    point = [sum(a * p[i] for a, p in zip(k, PATH)) for i in (0, 1)]
    speed = [sum(a * p[i] for a, p in zip(d, PATH)) for i in (0, 1)]
    return point, math.atan2(speed[1], speed[0])


class Canvas:
    """Priehľadný obrázok, do ktorého sa kreslí v bodoch kresby (w × h)."""
    def __init__(self, scale, w=W, h=H):
        self.scale, self.w, self.h = scale, round(w * scale), round(h * scale)
        self.screen = user.GetDC(None)
        self.dc = gdi.CreateCompatibleDC(self.screen)
        info, self.bits = BITMAPINFO(40, self.w, -self.h, 1, 32), c_void_p()
        self.dib = gdi.CreateDIBSection(self.dc, byref(info), 0, byref(self.bits), None, 0)
        gdi.SelectObject(self.dc, self.dib)
        self.image = made("GdipCreateBitmapFromScan0", self.w, self.h, self.w * 4, 0xE200B, self.bits)
        self.g = made("GdipGetImageGraphicsContext", self.image)
        P("GdipSetSmoothingMode", self.g, 4)
        P("GdipSetInterpolationMode", self.g, 5)
        P("GdipSetPixelOffsetMode", self.g, 4)

    def clear(self):
        P("GdipGraphicsClear", self.g, c_uint(0))

    def world(self, x=0.0, y=0.0, turn=0.0, zoom=1.0):
        P("GdipResetWorldTransform", self.g)
        P("GdipScaleWorldTransform", self.g, float(self.scale), float(self.scale), 0)
        P("GdipTranslateWorldTransform", self.g, float(x), float(y), 0)
        P("GdipRotateWorldTransform", self.g, float(math.degrees(turn)), 0)
        P("GdipScaleWorldTransform", self.g, float(zoom), float(zoom), 0)

    def fill(self, path, color, alpha=1.0):
        brush = made("GdipCreateSolidFill", argb(color, alpha))
        P("GdipFillPath", self.g, brush, path)
        plus.GdipDeleteBrush(brush)

    def glow(self, path, widths, alpha):
        """Tmavý mäkký okraj, aby bolo logo vidieť aj na bielej ploche."""
        for width in widths:
            pen = made("GdipCreatePen1", argb(NAVY, alpha), float(width), 0)
            P("GdipSetPenLineJoin", pen, 2)
            P("GdipDrawPath", self.g, pen, path)
            plus.GdipDeletePen(pen)

    def show(self, window, x, y, alpha=1.0):
        P("GdipFlush", self.g, 1)
        size, at, zero = wintypes.SIZE(self.w, self.h), wintypes.POINT(x, y), wintypes.POINT(0, 0)
        user.UpdateLayeredWindow(window, None, byref(at), byref(size), self.dc, byref(zero), 0, byref(BLEND(0, 0, max(0, min(255, round(alpha * 255))), 1)), 2)

    def close(self):
        plus.GdipDeleteGraphics(self.g)
        plus.GdipDisposeImage(self.image)
        gdi.DeleteDC(self.dc)
        gdi.DeleteObject(self.dib)
        user.ReleaseDC(None, self.screen)


def polygon(points):
    path = made("GdipCreatePath", 0)
    flat = (c_float * (2 * len(points)))(*(c for p in points for c in p))
    P("GdipAddPathPolygon", path, flat, len(points))
    return path


def word_path():
    """Názov ako obrys, vycentrovaný nad oblúkom."""
    family = c_void_p()
    if plus.GdipCreateFontFamilyFromName("Segoe UI Semibold", None, byref(family)):
        P("GdipCreateFontFamilyFromName", "Segoe UI", None, byref(family))
    path, layout, bounds = made("GdipCreatePath", 0), RectF(0, 0, 0, 0), RectF()
    P("GdipAddPathString", path, WORD, len(WORD), family, 0, float(WORD_SIZE), byref(layout), None)
    P("GdipGetPathWorldBounds", path, byref(bounds), None, None)
    move = made("GdipCreateMatrix2", 1.0, 0.0, 0.0, 1.0, (W - 20 - bounds.w) / 2 - bounds.x - 14, 92 - bounds.y)
    P("GdipTransformPath", path, move)
    plus.GdipDeleteMatrix(move)
    return path


class Logo:
    def __init__(self, scale):
        self.canvas, word = Canvas(scale), word_path()
        self.plane = [(polygon(p[:3]), p[3]) for p in PLANE]
        self.word = Canvas(scale)  # názov sa nakreslí raz, potom sa už iba odkrýva
        self.word.clear()
        self.word.world()
        self.word.glow(word, range(30, 1, -2), .042)
        self.word.fill(word, WHITE)
        self.fades = []
        for i in range(10):
            attributes = made("GdipCreateImageAttributes")
            matrix = (c_float * 25)(*(float(a == b) for a in range(5) for b in range(5)))
            matrix[18] = 1 - (i + 1) / 11
            P("GdipSetImageAttributesColorMatrix", attributes, 0, 1, matrix, None, 0)
            self.fades.append(attributes)

    def reveal(self, x, w, fade=None):
        x, w = round(x * self.canvas.scale), round(w * self.canvas.scale)
        if w > 0:
            P("GdipDrawImageRectRectI", self.canvas.g, self.word.image, x, 0, w, self.canvas.h, x, 0, w, self.canvas.h, 2, fade, None, None)

    def draw(self, t):
        """Obrázok v čase t sekúnd od začiatku."""
        c = self.canvas
        k = min(t / FLIGHT, 1)
        at = k * k * (3 - 2 * k)
        (x, y), angle = bezier(at)
        c.clear()
        P("GdipResetWorldTransform", c.g)
        edge, strip = (x - 30 if k < 1 else W + 100), 9
        self.reveal(0, min(edge, W))
        for i, fade in enumerate(self.fades):
            if edge + i * strip < W:
                self.reveal(edge + i * strip, strip, fade)
        c.world()
        for i in range(1, 34):  # stopa za lietadlom, po prílete zmizne
            back = at - i * .028
            alpha = (1 - i / 34) * max(0, min(1, (FLIGHT + .35 - t) / .45))
            if back <= 0 or alpha <= 0:
                break
            (px, py), _ = bezier(back)
            for size, color, share in ((3.4, NAVY, .35), (2.1, CYAN, 1)):
                brush = made("GdipCreateSolidFill", argb(color, alpha * share))
                P("GdipFillEllipse", c.g, brush, px - size, py - size, 2 * size, 2 * size)
                plus.GdipDeleteBrush(brush)
        if k >= 1:
            y += 3 * math.sin((t - FLIGHT) * 3)  # čaká a jemne sa vznáša
        c.world(x, y, angle - NOSE if k < 1 else bezier(1)[1] - NOSE, PLANE_SIZE)
        P("GdipTranslateWorldTransform", c.g, -16.0, -15.0, 0)
        for path, _ in self.plane:
            c.glow(path, (7, 5.6, 4.2, 2.8, 1.4), .09)
        for path, color in self.plane:
            c.fill(path, color)


class Splash:
    def __init__(self):
        self.over, self.gaps = threading.Event(), []  # gaps: časy medzi snímkami, na meranie plynulosti

    def run(self):
        try:
            self._run()
        except Exception:  # logo je iba ozdoba, bez neho sa appka spustí tiež
            pass

    def _run(self):
        token = c_void_p()
        P("GdiplusStartup", byref(token), byref(StartupInput(1, None, 0, 0)), None)
        self.proc = WNDPROC(user.DefWindowProcW)
        user.RegisterClassW(byref(WNDCLASS(0, self.proc, 0, 0, kernel.GetModuleHandleW(None), None, None, None, None, "AvioraLogo")))
        dc = user.GetDC(None)
        scale = gdi.GetDeviceCaps(dc, 88) / 96
        user.ReleaseDC(None, dc)
        logo = Logo(scale)
        x, y = (user.GetSystemMetrics(0) - logo.canvas.w) // 2, (user.GetSystemMetrics(1) - logo.canvas.h) // 2
        # Vrstvené, navrchu, bez tlačidla v paneli úloh, nepreberá kliknutia ani klávesnicu.
        window = user.CreateWindowExW(0x80000 | 0x8 | 0x80 | 0x20 | 0x8000000, "AvioraLogo", None, 0x80000000, x, y, logo.canvas.w, logo.canvas.h, None, None, None, None)
        logo.draw(0)
        logo.canvas.show(window, x, y, 0)
        user.ShowWindow(window, 4)
        message, start, ended, before = wintypes.MSG(), time.perf_counter(), None, None
        while True:
            now = time.perf_counter() - start
            if before is not None:
                self.gaps.append(now - before)
            before = now
            if ended is None and (self.over.is_set() or now > 40):
                ended = now
            alpha = min(1, now / .15) if ended is None else 1 - (now - ended) / FADE
            if alpha <= 0 and ended is not None:
                break
            logo.draw(now)
            logo.canvas.show(window, x, y, alpha)
            while user.PeekMessageW(byref(message), None, 0, 0, 1):
                user.DispatchMessageW(byref(message))
            time.sleep(max(.001, 1 / 60 - (time.perf_counter() - start - now)))
        user.DestroyWindow(c_void_p(window))
        logo.word.close()
        logo.canvas.close()


class LogoProcess:
    """Appka drží logo cez udalosť Windows: keď ju nastaví alebo sama skončí, logo zmizne."""
    def __init__(self, command):
        self.name = "Local\\Aviora-logo-%d" % os.getpid()
        self.event, self.process = kernel.CreateEventW(None, True, False, self.name), None
        try:
            self.process = subprocess.Popen(command + [self.name, str(os.getpid())], close_fds=True, creationflags=0x8)
        except OSError:  # logo je iba ozdoba
            pass

    def finish(self):
        """Okno je hotové, logo zmizne."""
        kernel.SetEvent(self.event)

    def join(self, seconds):
        try:
            self.process and self.process.wait(seconds)
        except subprocess.TimeoutExpired:
            pass


def alone(name, parent):
    """Proces s logom."""
    user.SetProcessDPIAware()
    logo = Splash()
    handles = (c_void_p * 2)(kernel.OpenEventW(0x100000, False, name), kernel.OpenProcess(0x100000, False, int(parent)))
    if all(handles):
        threading.Thread(target=lambda: (kernel.WaitForMultipleObjects(2, handles, False, 0xFFFFFFFF), logo.over.set()), daemon=True).start()
        logo.run()
    return logo
