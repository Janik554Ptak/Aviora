"""Appka a Windows: jediná spustená appka, štart s Windows, chybové hlásenie a stráženie cien pri hodinách."""
import ctypes
import hashlib
import logging
import os
import subprocess
import sys
import threading
import time
import uuid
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
    until = time.time() + seconds
    while time.time() < until and (running("window") or running("tray")):
        fire("window-quit"), fire("tray-quit")  # opakovane, práve štartujúca appka prvý signál ešte nepočuje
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
def news(watched, seen, words, money, only_targets=False):
    """Čo zlacnelo alebo kleslo pod nastavenú cenu od poslednej kontroly. seen si pamätá čas poslednej videnej kontroly.

    watched sú obľúbené lety a strážené trasy, trasa sa hlási iba pod nastavenou cenou. only_targets tak berie aj lety.
    words sú texty v zvolenom jazyku, money spraví zo sumy v eurách cenu v zvolenej mene."""
    lines, english = [], words["locale"].startswith("en")
    for f in watched:
        key = f.get("key", f["id"])
        before = seen.setdefault(key, f["checked_at"])  # aj keď sa práve kontroluje, inak by sa výsledok prvej kontroly nehlásil
        if f["past"] or f["status"] in ("queued", "running") or before == f["checked_at"]:
            continue
        seen[key] = f["checked_at"]
        if not f["current"] or not f["previous"]:
            continue
        now, old = f["current"]["value"], f["previous"]["value"]
        less, reached = round(old) - round(now), f["target"] is not None and now <= f["target"] < old
        if reached or less > 0 and (now <= f["target"] if f.get("route") else not only_targets):
            day = ("%d/%d" if english else "%d. %d.") % (int(f["dep"][8:]), int(f["dep"][5:7]))
            price = ("Kiwi " if f.get("sky") else "") + money(now)  # v appke je pri overenom lete hlavná cena zo Skyscannera
            lines.append("%s, %s: %s, %s" % (f["params"]["dest"]["label"], day, price, words["tray_target"] if reached or f.get("route") else words["tray_less"].replace("{0}", money(less))))
    if not lines:
        return None
    return words["tray_many" if len(lines) > 1 else "tray_one"], "\n".join(lines[:3] + ([words["tray_more"].replace("{0}", str(len(lines) - 3))] if len(lines) > 3 else []))


def finished(before, after, searches, words, money):
    """Hľadania, ktoré od poslednej kontroly dobehli: číslo posledného a text upozornenia. before a after: číslo hľadania -> stav."""
    done = [i for i, state in after.items() if state in ("done", "error") and before.get(i, "queued") in ("queued", "running")]
    if not done:
        return None
    lines = []
    for s in searches():
        if s["id"] in done:
            key = "finished_error" if s["status"] == "error" else "finished_none" if s["best"] is None else "finished"
            name = "%s – %s" % (", ".join(p["label"] for p in [s["params"]["origin"]] + s["params"].get("nearby", [])), s["params"]["dest"]["label"])
            lines.append(words[key].replace("{0}", name).replace("{1}", money(s["best"]) if s["best"] is not None else ""))
    return max(done), "\n".join(lines[:3])


def icon(words, leaving, show, leave):
    """Ikona pri hodinách: klik appku otvorí, pravý klik ponúkne aj ukončenie. leaving je kľúč textu na ukončenie."""
    import System.Windows.Forms as forms
    from System.Drawing import Icon
    made, menu = forms.NotifyIcon(), forms.ContextMenuStrip()
    menu.Items.Add(words["tray_open"]).Click += lambda *_: show()
    menu.Items.Add(words[leaving]).Click += lambda *_: leave()
    made.Icon, made.Text, made.ContextMenuStrip = Icon(ICON), "Aviora", menu
    made.MouseClick += lambda _, e: show() if e.Button == forms.MouseButtons.Left else None
    made.Visible = True
    return made


def tray(watched, words, money, seen):
    """Ikona pri hodinách. Beží, kým ju používateľ neukončí alebo neotvorí appku.

    watched a words sú funkcie, ktoré vrátia aktuálne sledované ceny a texty. seen je stav pred prvou kontrolou, od neho sa hlásia zmeny."""
    import clr
    clr.AddReference("System.Windows.Forms")
    clr.AddReference("System.Drawing")
    import System.Windows.Forms as forms
    from System.Threading import ApartmentState, Thread, ThreadStart

    if running("window"):  # človek otvoril appku, kým stráženie štartovalo
        return

    def run():
        now = words()
        timer = forms.Timer()

        def leave(*args):
            shown.Visible = False
            if args:
                release("tray")
                spawn(*args[0])
            forms.Application.Exit()

        def tick(*_):
            if quit_now.is_set() or running("window"):  # okno stráži samo, dve ikony netreba
                leave()
                return
            try:
                found = news(watched(), seen, words(), money)
            except Exception:  # nabudúce to skúsi znova
                logging.exception("Sledované ceny sa nedali prečítať")
                return
            if found:
                shown.ShowBalloonTip(15000, found[0], found[1], getattr(forms.ToolTipIcon, "None"))

        shown = icon(now, "tray_quit", lambda: leave([]), leave)
        shown.Text = now["tray_tip"][:63]
        shown.BalloonTipClicked += lambda *_: leave(["--favorites"])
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


def downloads():
    """Priečinok Stiahnuté súbory, aj keď ho človek presunul."""
    guid, path = (ctypes.c_byte * 16)(*uuid.UUID("{374DE290-123F-4565-9164-39C4925E467B}").bytes_le), ctypes.c_wchar_p()
    if ctypes.WinDLL("shell32").SHGetKnownFolderPath(ctypes.byref(guid), 0, None, ctypes.byref(path)) == 0 and path.value and os.path.isdir(path.value):
        return path.value
    return os.path.expanduser("~")
