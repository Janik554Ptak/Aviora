"""Kontrola údajov, nastavenia a ochrana servera."""
import re
from unittest import mock

from tests.common import AppTest, params
from database import db
from places import places
from server import server


class Server(AppTest):
    def test_validation(self):
        for bad in ({"origin": None}, {"nights": 0}, {"nights": "20"}, {"date_from": "2020-01-01"}, {"date_to": ""}, {"nights": 60},
                    {"adults": 0}, {"infants": 2}, {"cabin": "x"}, {"dest": places.find("viedeň")[0]},
                    {"nights_to": 10}, {"nights_to": 90}, {"children": 1, "child_ages": [1]}, {"children": 1, "child_ages": [5, 6]}, {"nearby": [{"type": "airport", "kiwi": "XXX"}]},
                    {"origin": places.known({"type": "airport", "kiwi": "HND"})}, {"nearby": [places.known({"type": "airport", "kiwi": "NRT"})]}):
            res = self.create(**bad)
            self.assertEqual(res.status_code, 400, bad)
            self.assertTrue(res.get_json()["error"])

    def test_settings_are_saved_and_checked(self):
        post = lambda data: self.http.post("/api/settings", json=data, headers=self.head)
        self.assertIn('<html lang="sk" data-theme="system" data-window="browser">', self.http.get("/").get_data(as_text=True))
        self.assertEqual(post({"theme": "light", "lang": "en", "volume": 0}).get_json(), {"theme": "light", "lang": "en", "currency": "EUR", "sound": "cabin", "volume": 0, "window": "window", "background": "off", "near": "on", "tray": "on"})
        page = self.http.get("/").get_data(as_text=True)
        self.assertIn('<html lang="en" data-theme="light" data-window="browser">', page)
        self.assertIn('"sound": "cabin"', page)
        for bad in ({"theme": "x"}, {"volume": 101}, {"volume": True}, {"other": 1}):
            self.assertEqual(post(bad).status_code, 400, bad)
        post({"theme": "dark", "lang": "sk", "volume": 70})

    def test_foreign_requests_are_blocked(self):
        stranger = server.app.test_client()  # nepozná kľúč
        self.assertEqual(stranger.post("/api/searches", json=params()).status_code, 403)
        self.assertEqual(stranger.get("/api/searches").status_code, 403)
        self.assertEqual(stranger.get("/api/searches", headers={"X-Letenky": "ý"}).status_code, 403)
        self.assertEqual(self.http.get("/api/searches", headers={"Host": "zla-stranka.sk"}).status_code, 403)
        page = stranger.get("/")
        self.assertIn("frame-ancestors 'none'", page.headers["Content-Security-Policy"])
        self.assertIn("script-src 'self';", page.headers["Content-Security-Policy"])
        self.assertIsNone(re.search(r"<script>|<style>| on\w+=", page.get_data(as_text=True)))  # inak by ich pravidlá zablokovali
        with mock.patch.object(server, "frame", mock.Mock()) as frame:  # v okne na ploche sa bez kľúča neotvorí ani stránka
            self.assertEqual((stranger.get("/").status_code, stranger.get("/?k=" + server.KEY).status_code), (403, 200))
            window = lambda action, **data: self.http.post("/api/window/" + action, json=data, headers=self.head).status_code
            self.assertEqual((window("mode", value="small"), window("drag", edge="se", dx=5, dy=-3), window("minimize")), (200, 200, 200))
            self.assertEqual([window("mode", value="x"), window("drag", edge="se", dx="5", dy=1), window("_window"), window("__class__"), window("front")], [400] * 5)
            frame.drag.assert_called_once_with("se", 5, -3)

    def test_broken_requests_never_crash(self):
        big = 2 ** 70
        for path, data in (("searches", [1]), ("searches", "x"), ("searches", 5), ("calendar", []), ("calendar", dict(params(), **{"from": 5, "to": []})), ("settings", [1]), ("settings", {"volume": [1]}), ("settings", {"theme": {}}),
                           ("searches", params(origin={"type": [], "kiwi": {}})), ("searches", params(days=["1"])), ("searches", params(days=5)), ("searches", params(kinds=["x"])), ("searches", params(cabin={})),
                           ("searches", params(date_to="9999-12-31")), ("searches", params(origin=places.find("")[0])), ("favorites", {"flight": "a"}), ("favorites", {"flight": [1]}), ("favorites", {"flight": big}), ("favorites", {"flight": True})):
            res = self.http.post("/api/" + path, json=data, headers=self.head)
            self.assertIn(res.status_code, (400, 404), (path, data))
            self.assertTrue(res.get_json()["error"])
        for path in ("/api/searches/%d" % big, "/api/flights/%d/history" % big, "/../database/db.py", "/static/../database/db.py"):
            self.assertEqual(self.http.get(path).status_code, 404, path)
        self.assertEqual(self.http.post("/api/searches", data=b"x" * 70000, headers=dict(self.head, **{"Content-Type": "application/json"})).status_code, 413)
        self.assertEqual(self.http.get("/static/js/app.js").headers["Content-Type"].split(";")[0], "text/javascript")

    def test_list_says_which_searches_are_over(self):
        """Hľadanie, ktorého dni prešli, sa už dokončiť nedá. Appka preto tlačidlo ani neukáže."""
        i = self.create().get_json()["id"]
        over = lambda: next(s["past"] for s in self.http.get("/api/searches", headers=self.head).get_json() if s["id"] == i)
        self.assertIs(over(), False)
        with mock.patch.object(db, "today", return_value="2099-01-01"):
            self.assertIs(over(), True)
            self.assertEqual(self.http.post("/api/searches/%d/continue" % i, headers=self.head).status_code, 400)

    def test_terms(self):
        """Podmienky majú v oboch jazykoch rovnakú stavbu."""
        shape = {}
        for lang in ("de", "en", "sk"):
            self.http.post("/api/settings", json={"lang": lang})
            shape[lang] = self.http.get("/api/terms").get_json()
        self.assertEqual(shape["de"], shape["en"])
        self.assertEqual([tag for tag, _ in shape["sk"]], [tag for tag, _ in shape["en"]])
        self.assertEqual((shape["sk"][0], shape["en"][0]), (["h3", "Podmienky a súkromie"], ["h3", "Terms and privacy"]))

    def test_language_of_first_start(self):
        """Nová appka je po anglicky. Komu sa doteraz riadila podľa Windows, tomu jazyk ostane."""
        with mock.patch.object(server.texts, "windows", return_value="sk"), mock.patch.object(server.db, "init"), mock.patch.object(server.db, "queue_favorites"), \
                mock.patch.object(server, "worker"), mock.patch.object(server, "calendar"), mock.patch.object(server, "travel"), mock.patch.object(server, "cloud"):
            for before, expected in ((None, None), ("2.0.0", "sk")):
                server.db.save_settings({"lang": None, "version": before})
                with mock.patch.object(server.db, "get_settings", side_effect=lambda real=server.db.get_settings: {k: v for k, v in real().items() if v is not None}):
                    server.start()
                    self.assertEqual(server.db.get_settings().get("lang"), expected)
        self.http.post("/api/settings", json={"lang": "sk"})
