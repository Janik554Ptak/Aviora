"""Spustenie appky.

python app/main.py                okno na ploche
python app/main.py --favorites    okno rovno s obľúbenými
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
import threading
import time
from logging.handlers import RotatingFileHandler

from database import db
from desktop import system

SHOW_ANYWAY = 25  # ak by stránka nenahlásila, že je hotová, okno sa ukáže po toľkých sekundách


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


def window(favorites):
    """Okno appky. Kým sa pripraví, na ploche je iba logo."""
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
        http = serve(5211, server)
        threading.Thread(target=http.serve_forever, daemon=True).start()
        now = server.settings()
        if now["background"] == "on":
            system.start_with_windows(True)  # po presune alebo aktualizácii appky sa zmení cesta
        url = "http://127.0.0.1:%d/?k=%s%s" % (http.server_port, server.KEY, "#oblubene" if favorites else "")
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
        threading.Thread(target=tell_news, args=(server, frame), daemon=True, name="news").start()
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


def tell_news(server, frame):
    """Kým okno nie je vidieť, Windows oznámi dokončené hľadanie, trasu či let pod nastavenou cenou a pri zapnutom strážení aj každé zlacnenie.
    Prihlásenému oznámi aj novú verziu."""
    from account import account
    from currencies import rates
    from languages import texts
    from updates import updates
    seen, states, told = server.noticed, db.statuses(), None
    while True:
        try:
            now, before, states = server.settings(), states, db.statuses()
            words, money = texts.load(now["lang"]), lambda euros: rates.money(euros, now["currency"])
            done = system.finished(before, states, server.search_list, words, money)
            if done and frame.away():
                frame.notify("Aviora", done[1], lambda address=done[0]: frame.show(address))
            found = system.news(server.watched(), seen, words, money, only_targets=now["background"] != "on")
            if found and frame.away():
                frame.notify(*found, lambda: frame.show("oblubene"))
            version = updates.check(often=True) if account.user() else None
            if version and version != told and frame.away():  # otvorené okno ju ponúkne samo
                told = version
                frame.notify("Aviora", words["upd_title"].replace("{0}", version), frame.front)
            if not frame.away():
                server.verify_hits()
        except Exception:  # nabudúce to skúsi znova
            logging.exception("Obľúbené sa nedali skontrolovať")
        time.sleep(3)


def background():
    if system.running("window") or not system.claim("tray"):
        return
    from currencies import rates
    from languages import texts
    from server import server
    server.start()
    if server.settings()["currency"] != "EUR":
        rates.current()
    system.tray(server.watched, lambda: texts.load(server.settings()["lang"]),
                lambda euros: rates.money(euros, server.settings()["currency"]), server.noticed)


def dev():
    from server import server
    server.start()
    print("Aviora beží na http://127.0.0.1:5210", flush=True)
    serve(5210, server).serve_forever()


def main():
    args = sys.argv[1:]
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
        background() if "--background" in args else window("--favorites" in args)
    except Exception as e:
        logging.exception("Appka sa nespustila")
        if "--background" not in args:
            system.message("Aviora sa nepodarilo spustiť.\n\n%s\n\nPodrobnosti: %s" % (e, log))
    logging.shutdown()
    os._exit(0)  # vlákna na pozadí už nemajú čo dokončovať


if __name__ == "__main__":
    main()
