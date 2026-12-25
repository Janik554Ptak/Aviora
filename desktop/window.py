"""Režimy okna: obyčajné okno, malé okno, bez okrajov a celá obrazovka. Krížik okno iba skryje k hodinám.

Stránka si zmenu okna pýta cez /api/window v server/server.py, k objektom Pythonu prístup nemá. Okno je
Windows Forms, preto sa mení priamo cez jeho vlastnosti. Všetky rozmery sú v skutočných bodoch obrazovky.
"""
import ctypes
import os
import threading

from database import db
from desktop import system

SIZE, SMALL, SMALLEST = (1360, 900), (430, 780), (380, 520)
EDGE = 60  # toľko bodov okna musí ostať na obrazovke, aby sa nedalo stratiť
RESTORE = 9  # SW_RESTORE: vráti okno tak, ako bolo pred minimalizovaním, teda aj zväčšené


class Frame:
    def __init__(self):
        self._window = self._grabbed = self._normal = None
        self._mode, self._theme = "window", "system"
        self._icon = None          # ikona pri hodinách
        self._keep = False         # krížik okno iba skryje
        self._words = {}
        self.hidden = self._leaving = False
        self.on_quit = lambda: None
        self.on_hide = lambda: False  # vráti, či má stránka začať odznova

    def _attach(self, window, mode, theme, keep, words):
        self._window, self._mode, self._theme = window, "window", theme
        self._normal = db.get_settings().get("bounds")
        window.events.before_show += lambda: self._first(mode, keep, words)
        window.events.closing += self._remember

    # ---------- pomôcky ----------
    def _ui(self, action):
        """Okno sa smie meniť iba z jeho vlastného vlákna."""
        from System import Func, Type
        form = self._window.native
        return form.Invoke(Func[Type](action)) if form.InvokeRequired else action()

    @staticmethod
    def _forms():
        import System.Windows.Forms as forms
        return forms

    def _first(self, mode, keep, words):
        def action():
            form = self._window.native
            form.FormClosing += self._closing
            form.is_dark_theme = self._dark
            form.update_title_bar_theme()
            self._place(self._usual(self._forms().Screen.FromControl(form).WorkingArea))
        self._ui(action)
        self.tray(keep, words)
        if mode != "window":
            self.mode(mode)

    def _dark(self):
        if self._theme != "system":
            return self._theme == "dark"
        return type(self._window.native).is_dark_theme(self._window.native)

    def _visible(self, b):
        """Uložené miesto nemusí existovať, napríklad po odpojení monitora."""
        return any(b[0] < s.WorkingArea.Right - EDGE and b[0] + b[2] > s.WorkingArea.Left + EDGE and s.WorkingArea.Top - 20 <= b[1] < s.WorkingArea.Bottom - EDGE
                   for s in self._forms().Screen.AllScreens)

    def _usual(self, area):
        """Naposledy použité miesto okna, inak stred obrazovky."""
        if self._normal and self._visible(self._normal):
            return self._normal
        scale = self._window.native._scale
        w, h = min(int(SIZE[0] * scale), area.Width), min(int(SIZE[1] * scale), area.Height)
        return [area.Left + (area.Width - w) // 2, area.Top + (area.Height - h) // 2, w, h]

    def _bounds(self):
        b = self._window.native.Bounds
        return [b.X, b.Y, b.Width, b.Height]

    def _place(self, b):
        from System.Drawing import Rectangle
        self._window.native.Bounds = Rectangle(*(int(v) for v in b))

    def _remember(self, *_):
        forms, form = self._forms(), self._window.native
        if self._mode in ("window", "borderless") and form.WindowState == forms.FormWindowState.Normal:
            self._normal = self._bounds()
        if self._normal:
            db.save_settings({"bounds": self._normal})

    # ---------- volá server ----------
    def mode(self, name):
        if name not in ("window", "small", "borderless", "fullscreen"):
            return

        def action():
            forms, form = self._forms(), self._window.native
            self._remember()
            screen = forms.Screen.FromControl(form)
            if form.WindowState != forms.FormWindowState.Normal:
                form.WindowState = forms.FormWindowState.Normal
            style = forms.FormBorderStyle
            form.FormBorderStyle = getattr(style, "None") if name in ("borderless", "fullscreen") else style.Sizable
            area, scale = screen.WorkingArea, form._scale
            if name == "fullscreen":
                s = screen.Bounds
                self._place([s.X, s.Y, s.Width, s.Height])
            elif name == "small":
                w, h = min(int(SMALL[0] * scale), area.Width), min(int(SMALL[1] * scale), area.Height)
                self._place([area.Right - w - int(24 * scale), area.Top + (area.Height - h) // 2, w, h])
            else:
                self._place(self._usual(area))
            self._mode = name
        self._ui(action)

    def theme(self, name):
        """Aj lišta okna ide s farbami appky."""
        self._theme = name
        self._ui(lambda: self._window.native.update_title_bar_theme())

    def minimize(self):
        self._window.minimize()

    def maximize(self):
        """Bez okrajov: na celú plochu bez panela úloh a späť."""
        def action():
            forms, form = self._forms(), self._window.native
            a = forms.Screen.FromControl(form).WorkingArea
            full = [a.X, a.Y, a.Width, a.Height]
            if self._bounds() == full:
                w, h = int(a.Width * .75), int(a.Height * .8)
                self._place(self._normal if self._normal and self._normal != full else [a.X + (a.Width - w) // 2, a.Y + (a.Height - h) // 2, w, h])
            else:
                self._normal = self._bounds()
                self._place(full)
        self._ui(action)

    def close(self):
        """To isté ako krížik okna."""
        self._ui(lambda: self._window.native.Close())

    # ---------- pri hodinách ----------
    def tray(self, keep, words):
        """keep: krížik okno iba skryje a appka beží ďalej, kým ju človek neukončí cez ikonu."""
        def action():
            self._drop_icon()
            self._keep, self._words = keep, words
            if keep:
                self._icon = system.icon(words, "tray_exit", self.front, self.quit)
                self._icon.BalloonTipClicked += lambda *_: self.front()
        self._ui(action)

    def _drop_icon(self):
        if self._icon:
            self._icon.Visible = False
            self._icon.Dispose()
            self._icon = None

    def _closing(self, _, args):
        if self._keep and not self._leaving and args.CloseReason == self._forms().CloseReason.UserClosing:  # vypnutie počítača sa nezdržiava
            args.Cancel = True
            self._window.native.Hide()
            self.hidden = True
            threading.Thread(target=self._after_hide, daemon=True).start()  # nech okno na nič nečaká
            if not db.get_settings().get("tray_told"):  # povie sa to iba raz
                db.save_settings({"tray_told": 1})
                self._point(self._words["tray_still"], self._words["tray_still_text"])
        else:
            self._drop_icon()

    def _after_hide(self):
        if self.on_hide():
            self._run("freshPage()")

    def _run(self, script):
        self._ui(lambda: self._window.native.browser.webview.CoreWebView2.ExecuteScriptAsync(script) and None)

    def _point(self, title, text):
        """Bublina Windows pri ikone, o ktorej hovorí. Ostatné upozornenia ukazuje desktop/notice.py."""
        def action():
            if self._icon:
                self._icon.ShowBalloonTip(15000, title, text, getattr(self._forms().ToolTipIcon, "None"))
        self._ui(action)

    def away(self):
        """Okno nie je vidieť: je skryté pri hodinách alebo minimalizované."""
        small = []  # _ui výsledok nevracia
        self._ui(lambda: small.append(self._window.native.WindowState == self._forms().FormWindowState.Minimized))
        return self.hidden or small[0]

    def show(self, address):
        """Otvorí okno na stránke appky: oblubene alebo číslo hľadania. Prázdna adresa okno iba ukáže."""
        self.front()
        if address:
            self._run("location.hash = '%s'" % address)

    def quit(self):
        """Naozaj ukončí appku."""
        if self._leaving:
            return
        self._leaving = True
        self.on_quit()
        self._window.destroy()

    def front(self):
        """Ukáže okno a dá ho dopredu, aj keď bolo skryté alebo minimalizované."""
        def action():
            forms, form = self._forms(), self._window.native
            self.hidden = False
            form.Show()
            if form.WindowState == forms.FormWindowState.Minimized:
                ctypes.windll.user32.ShowWindow(ctypes.c_void_p(form.Handle.ToInt64()), RESTORE)
            form.Activate()
        self._ui(action)

    def forget(self):
        """Vymaže cookies zo stránok Skyscannera."""
        self._window.clear_cookies()

    def trim(self, most=50e6):
        """Zahodí obrázky a skripty, ktoré si prehliadač odložil zo stránok Skyscannera, keď ich je veľa. Cookies ani nastavenia stránky sa to netýka."""
        size = 0
        for store in ("Cache", "Code Cache"):
            for folder, _, names in os.walk(os.path.join(db.DATA_DIR, "prehliadac", "EBWebView", "Default", store)):
                for name in names:
                    try:
                        size += os.path.getsize(os.path.join(folder, name))
                    except OSError:  # prehliadač ho práve zmazal
                        pass
        if size <= most:
            return False

        def action():
            from Microsoft.Web.WebView2.Core import CoreWebView2BrowsingDataKinds as Kinds
            self._window.native.browser.webview.CoreWebView2.Profile.ClearBrowsingDataAsync(Kinds.DiskCache)
        self._ui(action)
        return True

    def grab(self):
        """Začiatok ťahania okna bez okrajov."""
        self._ui(lambda: setattr(self, "_grabbed", self._bounds()))

    def drag(self, edge, dx, dy):
        """edge: prázdny text presúva okno, písmená n, s, w, e menia veľkosť. dx a dy sú od začiatku ťahania."""
        if not self._grabbed or self._mode != "borderless":
            return

        def action():
            x, y, w, h = self._grabbed
            scale = self._window.native._scale
            low_w, low_h = SMALLEST[0] * scale, SMALLEST[1] * scale
            if not edge:
                x, y = x + dx, y + dy
            if "e" in edge:
                w = max(low_w, w + dx)
            if "s" in edge:
                h = max(low_h, h + dy)
            if "w" in edge:
                x, w = x + w - max(low_w, w - dx), max(low_w, w - dx)
            if "n" in edge:
                y, h = y + h - max(low_h, h - dy), max(low_h, h - dy)
            if self._visible([x, y, w, h]):
                self._place([x, y, w, h])
        self._ui(action)
