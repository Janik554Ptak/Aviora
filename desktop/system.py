"""Appka a Windows: jediná spustená appka, štart s Windows, chybové hlásenie a stráženie cien pri hodinách."""
import ctypes
import hashlib
import os
import subprocess
import sys
import threading
import time
from ctypes import wintypes

from database import db

FROZEN = getattr(sys, "frozen", False)  # nainštalovaná appka, nie spustenie z Pythonu
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ICON = os.path.join(ROOT, "frontend", "img", "aviora.ico")
APP_ID = "Aviora.Letenky"  # rovnaké má odkaz v ponuke Štart, preto Windows vie, že okno a upozornenia patria k nemu
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
NAME = "Aviora-" + hashlib.md5(os.path.normcase(os.path.abspath(db.DATA_DIR)).encode()).hexdigest()[:10]  # appka s inými údajmi je iná appka

kernel, user = ctypes.WinDLL("kernel32", use_last_error=True), ctypes.WinDLL("user32")
kernel.CreateMutexW.restype = kernel.CreateEventW.restype = kernel.OpenEventW.restype = kernel.OpenMutexW.restype = wintypes.HANDLE
kernel.CloseHandle.argtypes = kernel.SetEvent.argtypes = [wintypes.HANDLE]
kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
_held = {}


# ---------- jediná spustená appka ----------
def claim(kind):
    """kind: window (okno) alebo tray (stráženie). Vráti False, ak taká appka už beží."""
    handle = kernel.CreateMutexW(None, False, "Local\\%s-%s" % (NAME, kind))
    if ctypes.get_last_error() == 183:
        kernel.CloseHandle(handle)
        return False
    _held[kind] = handle
    return True


def release(kind):
    if kind in _held:
        kernel.CloseHandle(_held.pop(kind))


def running(kind):
    handle = kernel.OpenMutexW(0x100000, False, "Local\\%s-%s" % (NAME, kind))
    if handle:
        kernel.CloseHandle(handle)
    return bool(handle)


def on(signal, action):
    """Keď iná spustená appka pošle signál, zavolá sa action."""
    handle = kernel.CreateEventW(None, False, False, "Local\\%s-%s" % (NAME, signal))

    def wait():
        while kernel.WaitForSingleObject(handle, 0xFFFFFFFF) == 0:
            action()
    threading.Thread(target=wait, daemon=True, name=signal).start()


def fire(signal):
    user.AllowSetForegroundWindow(0xFFFFFFFF)  # bežiaca appka smie vyskočiť dopredu
    handle = kernel.OpenEventW(2, False, "Local\\%s-%s" % (NAME, signal))
    if handle:
        kernel.SetEvent(handle)
        kernel.CloseHandle(handle)
    return bool(handle)


def quit_all(seconds=10):
    """Zavrie okno aj stráženie. Volá to inštalačka pred aktualizáciou a odinštalovaním."""
    fire("window-quit"), fire("tray-quit")
    until = time.time() + seconds
    while time.time() < until and (running("window") or running("tray")):
        time.sleep(.2)


# ---------- spúšťanie ----------
def command(*args):
    return [sys.executable] + ([] if FROZEN else [os.path.join(ROOT, "app", "main.py")]) + list(args)


def spawn(*args):
    subprocess.Popen(command(*args), env=dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1"), close_fds=True, cwd=os.path.expanduser("~"),
                     creationflags=0x8 | 0x200)  # samostatný proces, ktorý prežije zavretie okna


def start_with_windows(enabled):
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
        if enabled:
            winreg.SetValueEx(key, "Aviora", 0, winreg.REG_SZ, subprocess.list2cmdline(command("--background")))
        else:
            try:
                winreg.DeleteValue(key, "Aviora")
            except FileNotFoundError:
                pass


def message(text):
    user.MessageBoxW(None, text, "Aviora", 0x10 | 0x10000)


# ---------- stráženie cien ----------
WORDS = {
    "sk": {"open": "Otvoriť Aviora", "quit": "Ukončiť stráženie", "tip": "Aviora stráži tvoje obľúbené lety", "less": "o %d € menej", "target": "pod tvojou cenou", "more": "a ďalšie: %d",
           "title": ("Let zlacnel", "Lety zlacneli")},
    "en": {"open": "Open Aviora", "quit": "Stop watching", "tip": "Aviora is watching your favourite flights", "less": "€%d less", "target": "under your price", "more": "and %d more",
           "title": ("A flight is cheaper", "Flights are cheaper")},
}


def news(favorites, seen, lang):
    """Čo zlacnelo alebo kleslo pod nastavenú cenu od poslednej kontroly. seen si pamätá čas poslednej videnej kontroly."""
    words, lines = WORDS[lang], []
    for f in favorites:
        if f["past"] or f["status"] in ("queued", "running") or seen.get(f["id"]) == f["checked_at"]:
            continue
        new = f["id"] not in seen
        seen[f["id"]] = f["checked_at"]
        if new or not f["current"] or not f["previous"]:
            continue
        now, old = f["current"]["value"], f["previous"]["value"]
        less, reached = round(old) - round(now), f["target"] is not None and now <= f["target"] < old
        if less > 0 or reached:
            name = f["params"]["dest"]["label_en" if lang == "en" else "label"]
            day = "%d. %d." % (int(f["dep"][8:]), int(f["dep"][5:7])) if lang == "sk" else "%d/%d" % (int(f["dep"][8:]), int(f["dep"][5:7]))
            price = "%d €" % round(now) if lang == "sk" else "€%d" % round(now)
            lines.append("%s, %s: %s, %s" % (name, day, price, words["target"] if reached else words["less"] % less))
    if not lines:
        return None
    return words["title"][len(lines) > 1], "\n".join(lines[:3] + ([words["more"] % (len(lines) - 3)] if len(lines) > 3 else []))


def tray(favorites, lang):
    """Ikona pri hodinách. Beží, kým ju používateľ neukončí alebo neotvorí appku.

    favorites a lang sú funkcie, ktoré vrátia aktuálne obľúbené a jazyk."""
    import clr
    clr.AddReference("System.Windows.Forms")
    clr.AddReference("System.Drawing")
    import System.Windows.Forms as forms
    from System.Drawing import Icon
    from System.Threading import ApartmentState, Thread, ThreadStart

    seen = {}
    news(favorites(), seen, "sk")  # od tohto stavu sa hlásia zmeny

    def run():
        words = WORDS[lang()]
        icon, menu, timer = forms.NotifyIcon(), forms.ContextMenuStrip(), forms.Timer()
        icon.Icon, icon.Text, icon.Visible, icon.ContextMenuStrip = Icon(ICON), words["tip"], True, menu

        def leave(*args):
            icon.Visible = False
            if args:
                release("tray")
                spawn(*args[0])
            forms.Application.Exit()

        def tick(*_):
            if quit_now.is_set():
                leave()
                return
            found = news(favorites(), seen, lang())
            if found:
                icon.ShowBalloonTip(15000, found[0], found[1], getattr(forms.ToolTipIcon, "None"))

        menu.Items.Add(words["open"]).Click += lambda *_: leave([])
        menu.Items.Add(words["quit"]).Click += lambda *_: leave()
        icon.DoubleClick += lambda *_: leave([])
        icon.BalloonTipClicked += lambda *_: leave(["--favorites"])
        timer.Interval = 1500
        timer.Tick += tick
        timer.Start()
        forms.Application.Run()

    quit_now = threading.Event()
    on("tray-quit", quit_now.set)
    thread = Thread(ThreadStart(run))
    thread.SetApartmentState(ApartmentState.STA)
    thread.Start()
    thread.Join()
