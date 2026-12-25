"""Adresy pre účet: prihlásenie, profil, synchronizácia a návrat z prehliadača."""
import html
import json
import os
import webbrowser
from datetime import date

from flask import jsonify, request

from account import account, sync
from account.cloud import CloudError
from database import db
from desktop import system
from languages import texts


def add(app, body, fail, settings, worker, window):
    """Pridá adresy k serveru appky. worker: synchronizácia, window: funkcia, ktorá vráti okno appky alebo None."""
    port = lambda: int(request.environ["SERVER_PORT"])
    exported = []  # naposledy stiahnuté údaje

    def view(**more):
        return jsonify(**dict(account.view(), sync=worker.view(), skipped=bool(db.get_settings().get("account_skip")), **more))

    def google(data):
        webbrowser.open(account.google(port()))

    def password(data):
        account.new_password(data.get("password"), data.get("current"))

    def logout(data):
        me = account.user()
        with worker.busy:  # nech sa práve neposiela to, čo sa má zmazať
            account.logout(bool(data.get("everywhere")))
            if me and data.get("wipe"):
                db.wipe_owner(me["id"])

    def delete(data):
        me = account.user()
        with worker.busy:
            account.delete()
            db.wipe_owner(me["id"])

    def entered():
        """Profil sa načíta hneď, aby sa naň appka nepýtala toho, kto ho už má."""
        if account.user():
            db.save_settings({"account_skip": False})
            if account.profile() is None:
                try:
                    account.load_profile()
                except CloudError:
                    pass  # načíta ho synchronizácia
        worker.now()

    actions = {
        "register": lambda d: account.register(d.get("email"), d.get("password"), port()), "login": lambda d: account.login(d.get("email"), d.get("password"), port()),
        "google": google, "confirm": lambda d: account.confirm(d.get("code")), "resend": lambda d: account.resend(port()), "forgot": lambda d: account.forgot(d.get("email"), port()),
        "password": password, "cancel": lambda d: account.cancel(), "logout": logout, "delete": delete, "profile": account.save_profile,
        "skip": lambda d: db.save_settings({"account_skip": True}), "sync": lambda d: None,
    }

    @app.get("/api/account")
    def account_state():
        if request.args.get("google") == "1":
            account.google_ready()
        return view()

    @app.post("/api/account/<action>")
    def account_action(action):
        if action not in actions:
            fail("not_found", status=404)
        try:
            actions[action](body())
        except CloudError as e:
            fail(e.code, e.detail, status=502 if e.code == "ac_offline" else 400)
        entered()
        return view()

    @app.post("/api/account/export")
    def account_export():
        try:
            data = sync.everything()
        except CloudError as e:
            fail(e.code, e.detail, status=502)
        path = os.path.join(system.downloads(), "Aviora-%s.json" % date.today().isoformat())
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        exported[:] = [path]
        return jsonify(path=path)

    @app.post("/api/account/folder")
    def account_folder():
        if not exported:
            fail("not_found", status=404)
        system.show_file(exported[0])
        return jsonify(ok=True)

    @app.get("/account/<path>")
    def account_back(path):
        """Sem sa vráti prehliadač po prihlásení cez Google alebo po kliknutí v e-maile. Adresa platí raz."""
        ok = account.finish(path, request.args.get("code", ""), request.args.get("error_code") or request.args.get("error", ""), request.args.get("error_description", ""))
        words = texts.load(settings()["lang"])
        if ok:
            entered()
            if window():
                window().front()
        return '<!DOCTYPE html><html lang="%s" data-theme="%s"><meta charset="utf-8"><title>Aviora</title><link rel="stylesheet" href="/static/css/base.css"><link rel="stylesheet" href="/static/css/account.css"><body class="account-back"><h2>%s</h2><p>%s</p></body></html>' % (
            settings()["lang"], settings()["theme"], "Aviora", html.escape(words["ac_page_ok" if ok else "ac_page_bad"]))
