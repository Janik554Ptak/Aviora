"""Spustenie appky.

python app/main.py                okno na ploche
python app/main.py --open=12      okno rovno s hľadaním číslo 12, --open=oblubene s obľúbenými
python app/main.py --background   bez okna, stráži ceny obľúbených a sedí pri hodinách
python app/main.py --quit         zavrie všetko, čo beží
python app/main.py --dev          iba server, appka sa otvorí v prehliadači
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # aby našiel ostatné priečinky appky

if sys.argv[1:2] == ["--logo"]:  # samostatný proces s logom, nič ďalšie nepotrebuje
    from desktop import splash
    splash.alone(*sys.argv[2:4])
    os._exit(0)

import logging
import queue
import re
import threading
import time
from logging.handlers import RotatingFileHandler

from database import db
from desktop import system

SHOW_ANYWAY = 25  # ak by stránka nenahlásila, že je hotová, okno sa ukáže po toľkých sekundách
TIDY_FIRST, TIDY_EVERY = 60, 600  # po koľkých sekundách od spustenia sa uprace a ako často potom


def serve(port, server):
    from werkzeug.serving import BaseWSGIServer, make_server
    BaseWSGIServer.allow_reuse_address = False  # Windows by inak dovolil dva servery na jednom porte
    try:
        return make_server("127.0.0.1", port, server.app, threaded=True)
    except (OSError, SystemExit):  # port je obsadený, vyberie sa voľný
        return make_server("127.0.0.1", 0, server.app, threaded=True)


def dark_windows():
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as key:
            return winreg.QueryValueEx(key, "AppsUseLightTheme")[0] == 0
    except OSError:
        return False


def window(address):
    """Okno appky, address je stránka, na ktorej sa otvorí. Kým sa pripraví, na ploche je iba logo."""
    if not system.claim("window"):
        system.fire("window-show")
        return
    system.fire("tray-quit")  # ceny ďalej stráži okno
    from desktop import splash
    logo = splash.LogoProcess(system.command("--logo"))
    try:
        import webview
        import webview.platforms.winforms as winforms
        if not winforms.is_chromium:
            raise RuntimeError("Vo Windows chýba Microsoft Edge WebView2 Runtime. Stiahni ho z developer.microsoft.com/microsoft-edge/webview2 a spusti Aviora znova.\n\n"
                               "Microsoft Edge WebView2 Runtime is missing.")
        from account import account
        from languages import texts
        from server import server
        from desktop.window import SIZE, SMALLEST, Frame

        frame = Frame()
        server.on_background = system.start_with_windows
        server.start(desktop=frame)
        db.keep_open()
        http = serve(5211, server)
        threading.Thread(target=http.serve_forever, daemon=True).start()
        now = server.settings()
        if now["background"] == "on":
            system.start_with_windows(True)  # po presune alebo aktualizácii appky sa zmení cesta
        url = "http://127.0.0.1:%d/?k=%s%s" % (http.server_port, server.KEY, address and "#" + address)
        dark = now["theme"] == "dark" or now["theme"] == "system" and dark_windows()
        view = webview.create_window("Aviora", url, width=SIZE[0], height=SIZE[1], min_size=SMALLEST, hidden=True, text_select=True, background_color="#0B1220" if dark else "#F1F5FA")
        frame._attach(view, now["window"], now["theme"], now["tray"] == "on", texts.load(now["lang"]))
        ready, leaving = threading.Event(), threading.Event()

        def show():
            ready.wait(SHOW_ANYWAY)
            if not leaving.is_set():
                frame.front()
            logo.finish()

        def close_others():
            leaving.set()
            ready.set()
            for other in list(webview.windows):
                if other is not view:
                    other.destroy()

        def stop_background():
            server.on_background = None

        frame.on_quit = stop_background
        frame.on_hide = account.drop_unfinished
        view.events.loaded += ready.set
        view.events.closed += close_others
        threading.Thread(target=show, daemon=True).start()
        threading.Thread(target=tell_news, args=(server, frame.show, frame), daemon=True, name="news").start()
        threading.Thread(target=tidy, args=(server, frame), daemon=True, name="tidy").start()
        system.on("window-show", frame.front)
        system.on("window-quit", frame.quit)
        # private_mode=False: súhlas s cookies na Skyscanneri stačí potvrdiť raz.
        webview.start(private_mode=False, storage_path=os.path.join(db.DATA_DIR, "prehliadac"), icon=system.ICON)
    finally:
        logo.finish()
        logo.join(1)
    if server.on_background and server.settings()["background"] == "on" and server.settings()["tray"] == "off":
        system.release("window")
        system.spawn("--background")


def tell_news(server, show, frame=None, alive=lambda: True):
    """Znelka po každom dokončenom hľadaní, nech človek robí čokoľvek. Keď je vpredu iné okno, hra alebo film, aj okienko v rohu obrazovky.
    Rovnako oznámi trasu či let pod nastavenou cenou a pri zapnutom strážení každé zlacnenie. V appke o tom hovorí stránka sama.

    show(adresa) otvorí okno appky na danej stránke. Bez okna (frame) sa iba stráži pri hodinách."""
    from desktop import notice, sounds
    from languages import texts
    told = [None]
    while alive():
        try:
            done = [server.worker.ended.get(timeout=3)]
            while not server.worker.ended.empty():
                done.append(server.worker.ended.get())
        except queue.Empty:
            done = []
        try:
            now, away = server.settings(), system.aside()
            words = texts.load(now["lang"])
            tell(server, now, words, done, away, lambda: sounds.play(now["sound"], now["volume"]), lambda title, text, address: notice.show(title, text, lambda: show(address)))
            if frame:
                tell_version(server, frame, words, told, notice)
        except Exception:  # nabudúce to skúsi znova
            logging.exception("Upozornenia sa nedali pripraviť")


def tell(server, now, words, done, away, ring, notify):
    """Jedna obhliadka. done: čísla práve dokončených hľadaní, away: vpredu je niečo iné než appka."""
    from currencies import rates
    money = lambda euros: rates.money(euros, now["currency"])
    if done:
        ring()  # hneď, ešte pred čítaním z databázy
        text = away and system.finished(done, server.search_list(done), words, money)
        if text:
            notify("Aviora", text, str(done[-1]))
    found = system.news(server.watched(), server.noticed, words, money, only_targets=now["background"] != "on")
    if found and away:
        if not done:
            ring()
        notify(*found, "oblubene")


def tell_version(server, frame, words, told, notice):
    """Novú verziu oznámi prihlásenému, keď okno nevidno a nikto nehrá ani nepozerá film. Otvorené okno ju ponúkne samo."""
    from account import account
    from updates import updates
    version = updates.check(often=True) if account.user() else None
    if version and version != told[0] and frame.away() and notice.state() == 5:
        told[0] = version
        notice.show("Aviora", words["upd_title"].replace("{0}", version), frame.front)
    if not frame.away():
        server.verify_hits()


def tidy(server, frame=None, wait=time.sleep, alive=lambda: True):
    """Keď sa nič nehľadá ani neoveruje, vráti miesto na disku, ktoré appka nepotrebuje."""
    wait(TIDY_FIRST)
    while alive():
        for work in (db.shrink,) + ((frame.trim,) if frame else ()):
            try:
                if server.quiet():
                    work()
            except Exception:  # plný disk či práve zatvárané okno, skúsi sa nabudúce
                logging.exception("Upratovanie sa nepodarilo")
        wait(TIDY_EVERY)


def background():
    if system.running("window") or not system.claim("tray"):
        return
    from currencies import rates
    from languages import texts
    from server import server
    server.start()
    db.keep_open()
    if server.settings()["currency"] != "EUR":
        rates.current()
    wanted = []
    threading.Thread(target=tell_news, args=(server, wanted.append), daemon=True, name="news").start()
    threading.Thread(target=tidy, args=(server,), daemon=True, name="tidy").start()
    system.tray(texts.load(server.settings()["lang"]), wanted)


def dev():
    from server import server
    server.start()
    db.keep_open()
    print("Aviora beží na http://127.0.0.1:5210", flush=True)
    serve(5210, server).serve_forever()


def main():
    args = sys.argv[1:]
    address = next((a[7:] for a in args if re.fullmatch(r"--open=(\d+|oblubene)", a)), "")
    if "--dev" in args:
        return dev()
    import ctypes
    ctypes.WinDLL("user32").SetProcessDPIAware()
    ctypes.WinDLL("shell32").SetCurrentProcessExplicitAppUserModelID(ctypes.c_wchar_p(system.APP_ID))
    if "--quit" in args:
        return system.quit_all()
    log = os.path.join(db.DATA_DIR, "aviora.log")
    try:
        os.makedirs(db.DATA_DIR, exist_ok=True)
        logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(name)s %(levelname)s %(message)s",
                            handlers=[RotatingFileHandler(log, maxBytes=300000, backupCount=1, encoding="utf-8")])
        logging.getLogger("werkzeug").setLevel(logging.ERROR)
        background() if "--background" in args else window(address)
    except Exception as e:
        logging.exception("Appka sa nespustila")
        if "--background" not in args:
            system.message("Aviora sa nepodarilo spustiť.\n\n%s\n\nPodrobnosti: %s" % (e, log))
    logging.shutdown()
    os._exit(0)  # vlákna na pozadí už nemajú čo dokončovať


if __name__ == "__main__":
    main()
