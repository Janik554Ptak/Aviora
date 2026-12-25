"""Okienko s upozornením v rohu obrazovky.

Upozornenia Windows sa pri hre alebo filme na celú obrazovku samy stlmia, preto si Aviora kreslí vlastné. Je navrchu,
nevezme klávesnicu ani myš tomu, čo človek práve robí, a po chvíli zmizne. Kreslí sa cez GDI+ rovnako ako logo pri štarte.
Iba staré hry, ktoré si obrazovku vezmú celú pre seba, nepustia pred seba nič, vtedy ostane znelka.
"""
import ctypes
import logging
import threading
import time
from ctypes import byref, c_float, c_int, c_uint, c_void_p, wintypes

from desktop import splash
from desktop.splash import NAVY, PLANE, WHITE, P, RectF, StartupInput, argb, made

WIDTH, PAD, GAP = 372, 16, 12     # rozmery pri mierke 100 %
TITLE, TEXT, LINE = 15, 14, 19    # veľkosť písma a výška riadka
LINES = 5                         # dlhší text sa skráti
TEXT_X, CROSS = 58, 34            # kde sa začína text a aké veľké je miesto na krížik
STAY, FADE = 12, .2               # sekundy na obrazovke a na zmiznutie
GREY, EDGE = 0xCBD5E1, 0x334155
FONTS = ("Segoe UI Semibold", "Segoe UI")
LAYERED, TOPMOST, TOOL, NO_ACTIVATE, POPUP = 0x80000, 0x8, 0x80, 0x8000000, 0x80000000

user = splash.user
user.SetWindowPos.argtypes = [c_void_p, c_void_p, c_int, c_int, c_int, c_int, c_uint]
user.GetForegroundWindow.restype = user.MonitorFromWindow.restype = user.LoadCursorW.restype = c_void_p
user.MonitorFromWindow.argtypes, user.GetMonitorInfoW.argtypes = [c_void_p, wintypes.DWORD], [c_void_p, c_void_p]
user.LoadCursorW.argtypes = [c_void_p, c_void_p]
_lock, _shown, _started = threading.Lock(), {}, []  # _shown: okienko -> na ktorej obrazovke je a jeho horný okraj


class MonitorInfo(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("all", wintypes.RECT), ("work", wintypes.RECT), ("flags", wintypes.DWORD)]


def state():
    """Čo sa deje na obrazovke: 1 zamknutá, 2 a 3 hra alebo film na celú obrazovku, 4 prezentácia, 5 bežná práca."""
    now = c_int(5)
    ctypes.windll.shell32.SHQueryUserNotificationState(byref(now))
    return now.value


def _start():
    """GDI+ sa zapína raz za celý beh appky."""
    with _lock:
        if not _started:
            token = c_void_p()
            P("GdiplusStartup", byref(token), byref(StartupInput(1, None, 0, 0)), None)
            _started.append(token)


class Card:
    """Nakreslené upozornenie."""
    def __init__(self, title, text, scale):
        self.scale = scale
        self.fonts = [self._font(name, size) for name, size in zip(FONTS, (TITLE, TEXT))]
        self.format = made("GdipCreateStringFormat", 0, 0)
        P("GdipSetStringFormatTrimming", self.format, 4)  # tri bodky za posledným celým slovom
        probe = splash.Canvas(scale, 1, 1)
        probe.world()
        wide = WIDTH - TEXT_X - PAD
        heights = [self._height(probe, words, font, w, most) for words, font, w, most in ((title, self.fonts[0], wide - CROSS + PAD, 2), (text, self.fonts[1], wide, LINES))]
        probe.close()
        self.h = PAD + heights[0] + 3 + heights[1] + PAD
        self.canvas = c = splash.Canvas(scale, WIDTH, self.h)
        c.clear()
        c.world()
        P("GdipSetTextRenderingHint", c.g, 4)
        shape = self._round(.5, .5, WIDTH - 1, self.h - 1, 12)
        c.fill(shape, NAVY)
        pen = made("GdipCreatePen1", argb(EDGE), 1.0, 0)
        P("GdipDrawPath", c.g, pen, shape)
        for a, b in (((WIDTH - 24, 14), (WIDTH - 15, 23)), ((WIDTH - 15, 14), (WIDTH - 24, 23))):
            cross = made("GdipCreatePen1", argb(GREY), 1.4, 0)
            P("GdipDrawLine", c.g, cross, *(float(v) for v in a + b))
            splash.plus.GdipDeletePen(cross)
        self._write(title, self.fonts[0], WHITE, PAD - 2, wide - CROSS + PAD, heights[0])
        self._write(text, self.fonts[1], GREY, PAD + heights[0] + 1, wide, heights[1])
        c.world(PAD - 2, PAD - 2, 0, 1.05)
        for *points, color in PLANE:
            wing = splash.polygon(points)
            c.fill(wing, color)
            splash.plus.GdipDeletePath(wing)
        splash.plus.GdipDeletePath(shape)
        splash.plus.GdipDeletePen(pen)

    @staticmethod
    def _font(name, size):
        family = c_void_p()
        if splash.plus.GdipCreateFontFamilyFromName(name, None, byref(family)):
            P("GdipCreateFontFamilyFromName", "Segoe UI", None, byref(family))
        return made("GdipCreateFont", family, float(size), 0, 2)

    @staticmethod
    def _round(x, y, w, h, r):
        path = made("GdipCreatePath", 0)
        for cx, cy, angle in ((x, y, 180), (x + w - 2 * r, y, 270), (x + w - 2 * r, y + h - 2 * r, 0), (x, y + h - 2 * r, 90)):
            P("GdipAddPathArc", path, float(cx), float(cy), 2.0 * r, 2.0 * r, float(angle), 90.0)
        P("GdipClosePathFigure", path)
        return path

    def _height(self, canvas, words, font, width, most):
        box, found = RectF(0, 0, width, 9999), RectF()
        P("GdipMeasureString", canvas.g, words, len(words.encode("utf-16-le")) // 2, font, byref(box), self.format, byref(found), None, None)
        return min(most * LINE, int(found.h) + 2)

    def _write(self, words, font, color, y, width, height):
        brush, box = made("GdipCreateSolidFill", argb(color)), RectF(TEXT_X, y, width, height + 2)
        P("GdipDrawString", self.canvas.g, words, len(words.encode("utf-16-le")) // 2, font, byref(box), self.format, brush)
        splash.plus.GdipDeleteBrush(brush)

    def close(self):
        self.canvas.close()
        for font in self.fonts:
            splash.plus.GdipDeleteFont(font)
        splash.plus.GdipDeleteStringFormat(self.format)


class Notice:
    def __init__(self, title, text, clicked):
        self.title, self.text, self.clicked = title, text, clicked
        self.pressed, self.over = None, threading.Event()

    def _message(self, window, message, w, l):
        if message == 0x21:       # WM_MOUSEACTIVATE: kliknutie neberie okno pred hru, o tom rozhodne až appka
            return 3
        if message == 0x20:       # WM_SETCURSOR
            user.SetCursor(c_void_p(user.LoadCursorW(None, 32649)))
            return 1
        if message == 0x202 and self.pressed is None:  # WM_LBUTTONUP
            x, y = ctypes.c_short(l & 0xFFFF).value, ctypes.c_short(l >> 16 & 0xFFFF).value
            self.pressed = "cross" if x > (WIDTH - CROSS) * self.scale and y < CROSS * self.scale else "text"
        return user.DefWindowProcW(window, message, w, l)

    def _place(self, height):
        """Pravý dolný roh obrazovky, na ktorú sa človek pozerá, nad upozorneniami, ktoré tam už sú."""
        info = MonitorInfo(size=ctypes.sizeof(MonitorInfo))
        user.GetMonitorInfoW(user.MonitorFromWindow(user.GetForegroundWindow(), 1), byref(info))
        gap, area = round(GAP * self.scale), info.work
        screen = (area.left, area.top)
        with _lock:
            low = min((top for where, top in _shown.values() if where == screen), default=area.bottom)
            y = low - gap - height
            if y < area.top:
                y = area.bottom - gap - height
            _shown[self] = screen, y
        return area.right - gap - self.card.canvas.w, y

    def run(self):
        """Ukáže okienko a vráti sa, až keď zmizne."""
        _start()
        dc = user.GetDC(None)
        self.scale = splash.gdi.GetDeviceCaps(dc, 88) / 96
        user.ReleaseDC(None, dc)
        self.card, window = Card(self.title, self.text, self.scale), None
        proc, name, instance = splash.WNDPROC(self._message), "AvioraNotice%d" % id(self), splash.kernel.GetModuleHandleW(None)
        try:
            canvas = self.card.canvas
            x, y = self._place(canvas.h)
            user.RegisterClassW(byref(splash.WNDCLASS(0, proc, 0, 0, instance, None, None, None, None, name)))
            window = user.CreateWindowExW(LAYERED | TOPMOST | TOOL | NO_ACTIVATE, name, self.title, POPUP, x, y, canvas.w, canvas.h, None, None, instance, None)
            canvas.show(window, x, y, 0)
            user.ShowWindow(window, 4)  # ukázať bez prevzatia klávesnice
            message, began, until, raised = wintypes.MSG(), time.monotonic(), time.monotonic() + STAY, 0
            alpha = 0
            while self.pressed is None and not self.over.is_set():
                now = time.monotonic()
                if now - raised > .5:  # hra môže byť tiež navrchu, okienko sa preto pripomína
                    raised = now
                    user.SetWindowPos(window, c_void_p(-1), 0, 0, 0, 0, 0x1 | 0x2 | 0x10 | 0x200)
                    if state() == 1:   # pri zamknutej obrazovke počká, kým sa človek vráti
                        until = now + STAY
                if now > until + FADE:
                    break
                level = min(1, (now - began) / FADE, max(0, 1 - (now - until) / FADE))
                if level != alpha:
                    alpha = level
                    canvas.show(window, x, y, alpha)
                while user.PeekMessageW(byref(message), None, 0, 0, 1):
                    user.DispatchMessageW(byref(message))
                time.sleep(.015 if alpha < 1 else .04)
        finally:
            with _lock:
                _shown.pop(self, None)
            if window:
                user.DestroyWindow(window)
            user.UnregisterClassW(name, c_void_p(instance))
            self.card.close()
        if self.pressed == "text":
            self.clicked()


def show(title, text, clicked=lambda: None):
    """Ukáže upozornenie a hneď sa vráti. clicked sa zavolá po kliknutí naň."""
    notice = Notice(title, text, clicked)

    def run():
        try:
            notice.run()
        except Exception:  # bez okienka beží appka ďalej
            logging.exception("Upozornenie sa nepodarilo ukázať")
    threading.Thread(target=run, daemon=True, name="notice").start()
    return notice
