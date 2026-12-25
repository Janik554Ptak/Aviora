"""Účet a synchronizácia. Supabase nahrádza tests/fake_cloud.py."""
import json
import os
import re
import shutil
import tempfile
from unittest import mock

from tests.common import AppTest, flight, params
from tests.fake_cloud import CODE, FakeCloud
from account import account, cloud, secret, sync
from account.cloud import CloudError
from database import db
from flights import kiwi
from places import places
from server import server

MAIL, PASSWORD = "jana@example.com", "dlhe-heslo-123"
NASTY = "Robert'); DROP TABLE searches; -- <img src=x onerror=alert(1)>"


class Account(AppTest):
    def setUp(self):
        self.cloud = FakeCloud()
        patch = mock.patch.object(cloud, "call", self.cloud.call)
        patch.start()
        self.addCleanup(patch.stop)
        self.homes = []
        self.computer()

    def tearDown(self):
        for home in self.homes:
            shutil.rmtree(home, ignore_errors=True)

    def computer(self, home=None):
        """Prejde na iný počítač: nový alebo ten, ktorého priečinok dostane."""
        if home is None:
            home = tempfile.mkdtemp()
            self.homes.append(home)
        db.DATA_DIR = home
        db.init()
        account._access.update(token=None, until=0)
        account._state.update(recovery=False, error=None, out=False)
        self.sync = server.cloud
        self.sync.cursor, self.sync.owner, self.sync.next_remote, self.sync.next_check, self.sync.state = {}, None, 0, 0, ""
        return home

    def post(self, action, status=200, **data):
        answer = self.http.post("/api/account/" + action, json=data)
        self.assertEqual(answer.status_code, status, answer.get_json())
        return answer.get_json()

    def once(self):
        self.sync.next_remote = 0
        self.sync.once()

    def signed(self, email=MAIL):
        if email not in self.cloud.users:
            self.cloud.add(email, PASSWORD)
        return self.post("login", email=email, password=PASSWORD)

    def searched(self, price=100.0, **over):
        search_id = self.create(**over).get_json()["id"]
        db.save_flights(search_id, params()["date_from"], params()["date_to"], "VIE", "kiwi", [dict(flight(price), url="https://www.kiwi.com/x")], lowest=price)
        db.set_status(search_id, "done")
        return search_id

    def favorite(self, search_id):
        return self.http.post("/api/favorites", json={"flight": db.get_flights(search_id)[0]["id"]}).get_json()["id"]

    # ---------- prihlásenie ----------
    def test_registration_with_code(self):
        self.assertEqual(self.post("register", 400, email="zle", password=PASSWORD)["error"], "ac_email")
        self.assertEqual(self.post("register", 400, email=MAIL, password="kratke")["error"], "ac_weak")
        self.assertEqual(self.post("register", email=MAIL, password=PASSWORD)["waiting"], {"kind": "signup", "email": MAIL})
        self.assertEqual(self.post("confirm", 400, code="000000")["error"], "ac_code")
        now = self.post("confirm", code=" %s %s " % (CODE[:4], CODE[4:]))
        self.assertEqual((now["user"]["email"], now["waiting"], now["profile"], now["recovery"]), (MAIL, None, None, False))
        self.post("logout")
        self.assertEqual(self.post("register", 400, email=MAIL, password=PASSWORD)["error"], "ac_exists")
        self.assertIsNone(self.http.get("/api/account").get_json()["user"])

    def test_only_invited(self):
        self.cloud.invited = {"iny@example.com"}
        self.assertEqual(self.post("register", 400, email=MAIL, password=PASSWORD)["error"], "ac_invite")

    def test_wrong_password_and_unconfirmed(self):
        self.cloud.add(MAIL, PASSWORD, confirmed=False)
        self.assertEqual(self.post("login", 400, email=MAIL, password="ine-heslo-999")["error"], "ac_bad")
        self.assertEqual(self.post("login", email=MAIL, password=PASSWORD)["waiting"]["kind"], "signup")  # nový kód je na ceste

    def test_password_is_never_stored(self):
        self.signed()
        saved = json.dumps(db.get_settings())
        self.assertNotIn(PASSWORD, saved)
        self.assertNotIn("refresh-", saved)
        self.assertNotIn("access-", self.http.get("/api/account").get_data(as_text=True))
        self.assertEqual(secret.unlock(secret.lock("tajné")), "tajné")

    def test_browser_way_back(self):
        self.cloud.add(MAIL)
        with mock.patch("webbrowser.open") as opened:
            self.assertEqual(self.post("google")["waiting"]["kind"], "google")
        url = opened.call_args[0][0]
        self.assertTrue(url.startswith(cloud.URL + "/auth/v1/authorize?provider=google&"))
        self.cloud.users[MAIL]["challenge"] = re.search("code_challenge=([^&]+)", url)[1]
        path = "/account/" + db.get_settings()["account_flow"]["path"]
        browser = server.app.test_client()  # prehliadač kľúč appky nepozná
        self.assertIn("Nepodarilo", browser.get("/account/cudzia-adresa?code=code-" + MAIL).get_data(as_text=True))
        self.assertIsNone(account.user())
        self.assertIn("Hotovo", browser.get(path + "?code=code-" + MAIL).get_data(as_text=True))
        self.assertEqual((account.user()["email"], account.user()["google"]), (MAIL, True))
        self.assertIn("Nepodarilo", browser.get(path + "?code=code-" + MAIL).get_data(as_text=True))  # platí raz

    def test_browser_refused(self):
        with mock.patch("webbrowser.open"):
            self.post("google")
        path = "/account/" + db.get_settings()["account_flow"]["path"]
        page = server.app.test_client().get(path + "?error=server_error&error_code=unexpected_failure&error_description=Database+error+saving+new+user<script>").get_data(as_text=True)
        self.assertNotIn("<script>", page)
        self.assertEqual(self.http.get("/api/account").get_json()["error"], "ac_invite")

    def test_forgotten_password(self):
        self.cloud.add(MAIL, PASSWORD)
        self.post("forgot", email=MAIL)
        self.assertTrue(self.post("confirm", code=CODE)["recovery"])
        self.assertFalse(self.post("password", password="nove-heslo-456")["recovery"])
        self.assertEqual(self.cloud.users[MAIL]["password"], "nove-heslo-456")
        self.assertEqual(self.post("password", 400, password="dalsie-heslo-7", current="zle")["error"], "ac_bad")  # bežná zmena chce terajšie
        self.post("password", password="dalsie-heslo-7", current="nove-heslo-456")
        self.assertEqual(self.cloud.users[MAIL]["password"], "dalsie-heslo-7")

    def test_refresh_offline_and_ended_login(self):
        self.signed()
        account._access.update(token=None, until=0)
        self.cloud.offline = True
        self.assertEqual(self.post("profile", 502, first_name="Jana")["error"], "ac_offline")
        self.assertTrue(account.user())  # bez internetu sa neodhlasuje
        self.cloud.offline = False
        self.post("profile", first_name="Jana")
        self.cloud.access.clear(), self.cloud.refresh.clear()  # odhlásený na inom počítači
        self.assertEqual(self.post("profile", 400, first_name="Jana")["error"], "ac_out")
        self.assertTrue(self.http.get("/api/account").get_json()["out"])

    def test_foreign_page_cannot_use_account(self):
        stranger = server.app.test_client()
        self.assertEqual((stranger.get("/api/account").status_code, stranger.post("/api/account/logout").status_code), (403, 403))
        self.assertEqual(self.post("nieco", 404)["error"], "not_found")
        for bad in ({"email": 5, "password": []}, {"email": {}, "password": None}, {}):
            self.post("login", 400, **bad)
            self.post("register", 400, **bad)

    # ---------- profil ----------
    def test_town_chooses_airports(self):
        self.signed()
        kosice = {"label": "Košice", "lat": 48.72, "lon": 21.26}
        with mock.patch("places.location._download") as asked:
            self.assertEqual(self.post("profile", first_name="  Jana  ", last_name=NASTY, town=kosice)["profile"], {"first_name": "Jana", "last_name": NASTY[:60], "town": kosice, "birth_year": None, "gender": "", "postal_code": "", "country": ""})
            near = self.http.get("/api/near").get_json()
            self.assertFalse(asked.called)  # odhad podľa internetu netreba
        self.assertTrue({"KSC", "BUD", "KRK"} <= {p["kiwi"] for p in near})
        self.assertIsNone(self.post("profile", town={"label": "x", "lat": 500, "lon": 0})["profile"]["town"])
        self.post("logout")
        self.assertIsNone(account.town())

    def test_whole_profile(self):
        self.signed()
        full = {"first_name": "Jana", "last_name": "Nová", "birth_year": 2001, "gender": "woman", "town": None, "postal_code": "040 01", "country": "SK"}
        self.assertEqual(self.post("profile", **dict(full, origin="CZ"))["profile"], full)  # krajina pôvodu sa už neukladá
        self.post("logout")
        self.assertIsNone(account.profile())
        self.assertEqual(self.signed()["profile"], full)  # načíta sa z účtu
        for wrong in ({"birth_year": "2001"}, {"birth_year": True}, {"birth_year": 1850}, {"birth_year": 9999}, {"gender": "x"}, {"gender": ["man"]}, {"country": "sk"}, {"country": NASTY}, {"country": {}}, {"postal_code": 5}):
            with self.subTest(wrong):
                key = next(iter(wrong))
                self.assertFalse(self.post("profile", **dict(full, **wrong))["profile"][key])
        self.assertEqual(self.post("profile", **dict(full, postal_code=NASTY))["profile"]["postal_code"], NASTY[:12])

    def test_countries(self):
        countries = dict(self.http.get("/api/countries").get_json())
        self.assertEqual((countries["SK"], countries["CZ"]), ("Slovensko", "Česko"))
        self.assertTrue(all(re.fullmatch("[A-Z]{2}", code) and name for code, name in countries.items()))  # inak by profil databáza odmietla

    def test_signed_in_after_restart(self):
        home = self.computer()
        self.signed()
        for _ in range(3):
            self.computer(home)  # zavretie a nové spustenie, prístupový kľúč z pamäte je preč
            self.assertEqual(account.user()["email"], MAIL)
            self.post("profile", first_name="Jana")

    def test_unfinished_registration(self):
        """Bez uloženého profilu sa po zavretí začína prihlásením. S profilom, hoci prázdnym, ostáva človek prihlásený."""
        home = self.computer()
        self.assertFalse(account.drop_unfinished())
        self.signed()
        self.computer(home)
        self.assertTrue(account.drop_unfinished())
        state = self.http.get("/api/account").get_json()
        self.once()  # synchronizácia, ktorá čakala na odhlásenie, nič nerobí
        self.assertEqual((state["user"], state["waiting"], state["out"], state["skipped"]), (None, None, False, False))
        self.assertEqual(self.signed()["user"]["email"], MAIL)  # účet ostal
        self.post("profile")
        self.computer(home)
        self.assertFalse(account.drop_unfinished())
        self.assertEqual(account.user()["email"], MAIL)

    def test_deleted_account_signs_out(self):
        """Účet zmizol v Supabase, prístupový kľúč ešte platí. Nový účet s tým istým e-mailom je prázdny."""
        self.signed()
        self.favorite(self.searched())
        self.once()
        self.cloud.remove(MAIL)
        self.sync.once()  # minúta ešte neprešla
        self.assertTrue(account.user())
        self.sync.next_check = 0
        with self.assertRaises(CloudError) as stopped:
            self.sync.once()
        now = self.http.get("/api/account").get_json()
        self.assertEqual((stopped.exception.lost, now["user"], now["profile"], now["out"]), (True, None, None, True))
        with db.connect() as con:  # neostalo ani nič skryté
            self.assertEqual([con.execute("SELECT COUNT(*) FROM " + table).fetchone()[0] for table in ("searches", "flights", "favorites", "favorite_prices", "cloud")], [0] * 5)
        self.signed()
        self.once()
        self.assertEqual((db.list_searches(), db.list_favorites(), self.cloud.tables["searches"], self.cloud.tables["saved"]), ([], [], {}, {}))

    def test_signed_out_elsewhere(self):
        """Odhlásenie všade platí do minúty, výpadok internetu nikoho neodhlási."""
        self.signed()
        self.once()
        self.sync.next_check, self.cloud.offline = 0, True
        with self.assertRaises(CloudError):
            self.sync.once()
        self.assertTrue(account.user())
        self.cloud.offline, self.sync.state = False, "error"
        self.sync.once()
        self.assertEqual(self.sync.state, "ok")
        self.cloud.access.clear(), self.cloud.refresh.clear()
        self.sync.next_check = 0
        with self.assertRaises(CloudError):
            self.sync.once()
        self.assertIsNone(account.user())

    # ---------- synchronizácia ----------
    def test_everything_gets_to_other_computer(self):
        first = self.computer()
        self.signed()
        search_id = self.searched()
        fav = self.favorite(search_id)
        self.http.post("/api/favorites/%d" % fav, json={"note": NASTY, "target": 90})
        self.http.post("/api/routes", json={"search": search_id, "target": 80})
        self.http.post("/api/settings", json={"theme": "dark"})
        self.once()
        self.assertEqual((len(self.cloud.tables["searches"]), len(self.cloud.tables["saved"])), (1, 2))
        second = self.computer()
        self.signed()
        self.once()
        there = self.http.get("/api/searches").get_json()
        self.assertEqual([(s["status"], s["best"]) for s in there], [("done", 100.0)])
        self.assertEqual(self.http.get("/api/searches/%d" % there[0]["id"]).status_code, 200)
        f = self.http.get("/api/favorites").get_json()[0]
        self.assertEqual((f["note"], f["target"], f["current"]["value"], len(self.http.get("/api/routes").get_json())), (NASTY.strip(), 90, 100.0, 1))
        self.assertEqual(server.settings()["theme"], "dark")
        asked = len(self.cloud.asked)
        self.sync.once()  # nič sa nezmenilo, nič sa neposiela
        self.assertEqual(len(self.cloud.asked), asked)
        # zmena poznámky a zmazanie hľadania sa vrátia na prvý počítač
        self.http.post("/api/favorites/%d" % f["id"], json={"note": "s rodinou", "target": 70})
        self.http.delete("/api/searches/%d" % there[0]["id"])
        self.once()
        self.computer(first)
        self.once()
        self.assertEqual((self.http.get("/api/searches").get_json(), self.http.get("/api/favorites").get_json()[0]["note"]), ([], "s rodinou"))
        self.assertNotEqual(first, second)

    def test_changes_on_both_computers_are_joined(self):
        first = self.computer()
        self.signed()
        fav = self.favorite(self.searched())
        self.once()
        second = self.computer()
        self.signed()
        self.once()
        with mock.patch.object(db, "now", return_value="2027-02-01T10:00:00"):
            db.add_favorite_price(self.http.get("/api/favorites").get_json()[0]["id"], "kiwi", 95.0, 95.0, None)
        self.once()
        self.computer(first)
        with mock.patch.object(db, "now", return_value="2027-02-02T10:00:00"):
            db.add_favorite_price(fav, "kiwi", 91.0, 91.0, None)
        self.once()
        self.computer(second)
        self.once()
        for home in (second, first):
            self.computer(home)
            self.assertEqual([p["price"] for p in db.list_favorites()[0]["prices"]], [100.0, 95.0, 91.0])

    def test_big_search_is_sent_smaller(self):
        self.signed()
        first = self.computer()
        self.signed()
        search_id = self.create().get_json()["id"]
        self.run_worker(search_id, lambda p, o, dep, ret, ret_to=None: [flight(100 + i, dep, ret, out_dep="%sT%02d:00" % (dep, i), url="https://kiwi.com/u/%s%d" % (dep, i)) for i in range(14)])
        day = db.get_flights(search_id)[0]
        db.save_flights(search_id, day["dep"], day["ret"], day["origin"], "skyscanner", [flight(900)], lowest=900)
        whole = sync.pack(db.cloud_export("search", search_id))
        with mock.patch.dict(sync.MOST, search=len(whole) * 3 // 4):
            self.once()
            sent = list(self.cloud.tables["searches"].values())
            self.assertEqual((len(sent), len(sent[0]["data"]) <= sync.MOST["search"]), (1, True))
        self.assertEqual(len(db.get_flights(search_id)), 14 * 6 + 1)  # tu ostáva celé
        self.computer()
        self.signed()
        self.once()
        there = self.http.get("/api/searches/%d" % db.list_searches()[0]["id"]).get_json()
        self.assertEqual({d["dep"]: min(f["price"] for f in there["flights"] if f["dep"] == d["dep"]) for d in there["days"]}, {d["dep"]: 100 for d in there["days"]})
        self.assertEqual((len(there["flights"]) < 14 * 6, [f["price"] for f in there["flights"] if f["source"] == "skyscanner"]), (True, [900]))
        self.computer(first)
        with db.connect(write=True) as con:
            con.execute("UPDATE searches SET updated_at = '2027-01-01T00:00:00'")
        with mock.patch.dict(sync.MOST, search=10), mock.patch.object(sync, "pack", side_effect=sync.pack) as pack, self.assertLogs(level="WARNING"):
            self.once()
            tried = pack.call_count
            self.once()
        self.assertEqual((tried, pack.call_count), (1 + len(sync.KEEP), tried))  # čo sa nezmestí, sa nebalí stále dokola

    def test_expired_search_stays_here(self):
        self.signed()
        self.searched()
        self.once()
        self.cloud.tables["searches"].clear()  # po týždni ho databáza zmaže
        self.sync.cursor = {}
        self.once()
        self.assertEqual((len(db.list_searches()), len(self.cloud.tables["searches"])), (1, 0))

    def seen(self):
        """Čo appka ukazuje: počet hľadaní, obľúbených a trás."""
        return tuple(len(self.http.get("/api/" + what).get_json()) for what in ("searches", "favorites", "routes"))

    def test_everything_belongs_to_one_account(self):
        """Bez účtu, Jana a Peter na jednom počítači: každý vidí iba svoje a nič sa nestratí ani neprenesie."""
        self.searched()
        self.signed()
        self.assertEqual(self.seen(), (0, 0, 0))  # nový e-mail začína prázdny
        search_id = self.searched()
        self.favorite(search_id)
        self.http.post("/api/routes", json={"search": search_id, "target": 80})
        self.once()
        self.assertEqual((self.seen(), len(self.cloud.tables["searches"])), ((1, 1, 1), 1))  # hľadanie bez účtu sa neposlalo
        self.post("logout")
        self.assertEqual(self.seen(), (1, 0, 0))
        self.signed("peter@example.com")
        self.once()
        self.assertEqual((self.seen(), self.http.get("/api/searches/%d" % search_id).status_code), ((0, 0, 0), 404))
        db.queue_favorites(-1), db.queue_routes(-1)
        self.assertEqual((db.next_favorite(), db.next_route()), (None, None))  # cudzie sa ani nekontroluje
        self.assertEqual({r["user_id"] for r in self.cloud.tables["searches"].values()}, {self.cloud.users[MAIL]["id"]})
        self.post("logout")
        self.signed()
        self.assertEqual(self.seen(), (1, 1, 1))  # hneď, ešte pred synchronizáciou
        asked = len(self.cloud.tables["searches"])
        self.once()
        self.assertEqual((self.seen(), len(self.cloud.tables["searches"])), ((1, 1, 1), asked))

    def test_running_search_waits_for_its_owner(self):
        self.signed()
        search_id = self.create().get_json()["id"]
        db.set_status(search_id, "running")
        self.post("logout")
        self.assertEqual((db.get_status(search_id), db.next_queued()), ("queued", None))
        kiwi.Worker().process(search_id)  # prihlásenie sa zmenilo tesne pred začiatkom
        self.assertEqual(db.get_status(search_id), "queued")
        self.signed()
        self.assertEqual(db.next_queued(), search_id)

    def test_owners_after_update(self):
        """Databáza z 2.1.0: poslané patrí svojmu účtu, ostatné prihlásenému."""
        self.signed()
        self.searched()
        self.once()
        self.post("logout")
        self.signed("peter@example.com")
        self.searched()
        with db.connect(write=True) as con:
            for table in ("searches", "favorites", "routes"):
                con.execute("ALTER TABLE %s DROP COLUMN owner" % table)
        db.init(), db.init()
        self.assertEqual([s["id"] for s in db.list_searches()], [2])
        self.post("logout")
        self.assertEqual(db.list_searches(), [])
        self.signed()
        self.assertEqual([s["id"] for s in db.list_searches()], [1])

    def test_sign_out_can_clean_computer(self):
        self.signed()
        self.favorite(self.searched())
        self.once()
        self.post("logout", wipe=True)
        with db.connect() as con:
            self.assertEqual([con.execute("SELECT COUNT(*) FROM " + table).fetchone()[0] for table in ("searches", "favorites", "cloud")], [0, 0, 0])
        self.signed()
        self.once()
        self.assertEqual((len(db.list_searches()), len(db.list_favorites())), (1, 1))  # v účte ostali

    def test_export_and_delete_account(self):
        self.signed()
        self.searched()
        self.post("profile", first_name="Jana")
        self.once()
        with mock.patch("desktop.system.downloads", return_value=db.DATA_DIR):
            path = self.post("export")["path"]
        with open(path, encoding="utf-8") as f:
            mine = json.load(f)
        self.assertEqual((mine["profiles"][0]["first_name"], mine["searches"][0]["data"]["flights"][0]["price"]), ("Jana", 100.0))
        self.assertEqual(os.path.dirname(path), db.DATA_DIR)
        with mock.patch("desktop.system.show_file") as show:
            self.post("folder")
        show.assert_called_once_with(path)
        self.post("delete")
        self.assertEqual((self.cloud.users, self.cloud.tables["searches"], len(db.list_searches()), account.user()), ({}, {}, 0, None))
        self.cloud.add(MAIL, PASSWORD)  # nový účet s tým istým e-mailom začína prázdny
        self.signed()
        self.once()
        self.assertEqual((len(db.list_searches()), len(self.cloud.tables["searches"])), (0, 0))

    def test_page_knows_when_syncing_is_over(self):
        class Enough(Exception):
            """Koniec jednej obhliadky."""

        def around():
            with mock.patch.object(self.sync, "wake", mock.Mock(wait=mock.Mock(side_effect=Enough))), self.assertRaises(Enough):
                self.sync.run()
        waiting = lambda: self.http.get("/api/account").get_json()["sync"]["waiting"]
        self.signed()
        around()
        self.assertFalse(waiting())
        self.assertTrue(self.post("sync")["sync"]["waiting"])
        around()
        self.assertEqual((waiting(), self.sync.state), (False, "ok"))
        self.post("sync")
        with mock.patch.object(self.sync, "once", side_effect=CloudError("ac_offline")):
            around()
        self.assertEqual((waiting(), self.sync.state), (False, "error"))  # nedostupný účet stránku nenechá čakať
        self.post("sync")
        with mock.patch.object(self.sync, "once", side_effect=lambda: self.sync.now()):
            around()
        self.assertTrue(waiting())  # druhá žiadosť prišla až počas prvej
        around()
        self.assertFalse(waiting())

    def test_sync_asked_during_syncing_receives_again(self):
        self.signed()
        self.once()
        self.assertGreater(self.sync.next_remote, 0)
        with mock.patch.object(self.sync, "_receive", side_effect=lambda *_: self.sync.now()):
            self.once()
        self.assertEqual(self.sync.next_remote, 0)
        self.sync.once()
        self.assertGreater(self.sync.next_remote, 0)

    def test_broken_rows_are_refused(self):
        self.signed()
        me = account.user()["id"]
        good = {"name": "x", "params": params(), "status": "done", "created_at": "2027-01-01T10:00:00", "jobs": [], "flights": [], "price_history": [], "around": []}
        bad = ["nie je base64", sync.pack({"a": 1}), sync.pack(dict(good, params=[1])), sync.pack(dict(good, flights="x")), sync.pack(dict(good, flights=[{"price": {"a": 1}}])), sync.pack(dict(good, params={"origin": 1}))]
        for i, data in enumerate(bad):
            self.cloud.tables["searches"][str(i)] = {"id": str(i), "user_id": me, "data": data, "deleted": False, "updated_at": "2027-01-01T00:00:00.%06d+00:00" % i}
        link = dict(good, flights=[dict(flight(50.0), dep="2027-05-01", ret="2027-05-21", source="kiwi", fetched_at="2027-01-01T10:00:00", url="javascript:alert(1)", unknown="x")])
        self.cloud.tables["searches"]["9"] = {"id": "9", "user_id": me, "data": sync.pack(link), "deleted": False, "updated_at": "2027-01-02T00:00:00.000000+00:00"}
        with self.assertLogs(level="WARNING"):
            self.once()
        self.assertEqual([[f["url"] for f in db.get_flights(s["id"])] for s in db.list_searches()], [[None]])
        self.assertEqual(self.http.get("/api/searches").status_code, 200)

    def test_too_big_data(self):
        import base64
        import gzip
        with mock.patch.object(sync, "BIGGEST", 1000), self.assertRaises(ValueError):
            sync.unpack(base64.b64encode(gzip.compress(b"{" + b" " * 5000 + b"}")).decode())


class Reach(AppTest):
    def test_useful_airports_come_first(self):
        poprad = [p["kiwi"] for p in places.near_you([49.1, 20.3])]
        self.assertEqual(poprad[0], "KRK")
        self.assertIn("VIE", poprad)
        self.assertIn("TAT", poprad)  # vlastné letisko sa nestratí, ale nie je prvé
        self.assertTrue(all(p["km"] <= 300 for p in places.near_you([49.1, 20.3])))
        self.assertGreater(places.near_you([48.1, 17.1])[0]["reach"], 100)  # Viedeň z Bratislavy
        self.assertIsNone(places.near_you([39.7, -105.0])[0]["reach"])  # Denver trasy nehlási
