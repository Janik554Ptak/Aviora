"""Nová verzia appky. GitHub sa v testoch nevolá a nič sa neinštaluje."""
import hashlib
import io
import os
import time
from datetime import datetime, timedelta
from unittest import mock

from server import server
from tests.common import AppTest
from updates import news, updates

FILE = b"instalacka" * 9000


def release(version="99.0.0", **over):
    return {"tag_name": "v" + version, "assets": [dict({"name": updates.NAME, "size": len(FILE), "browser_download_url": updates.FILES + "v%s/%s" % (version, updates.NAME),
                                                         "digest": "sha256:" + hashlib.sha256(FILE).hexdigest()}, **over)]}


class Updates(AppTest):
    def setUp(self):
        updates._next = updates._soon = datetime.min
        updates._found = None
        updates._job.update(status="", percent=0)
        installed = mock.patch.object(updates, "able", return_value=True)
        installed.start()
        self.addCleanup(installed.stop)
        online = mock.patch.object(updates, "_ask_news", side_effect=lambda version: [{"version": version, "en": {"new": ["Faster"]}, "sk": {"new": ["Rýchlejšie"]}}] + news.saved())
        online.start()
        self.addCleanup(online.stop)

    def ask(self, answer, path="/api/update"):
        with mock.patch.object(updates, "_ask", **({"side_effect": answer} if isinstance(answer, Exception) else {"return_value": answer})) as asked:
            return self.http.get(path), asked

    def test_only_a_newer_version_is_offered(self):
        for version, offered in (("99.0.0", "99.0.0"), (updates.VERSION, None), ("0.9.9", None)):
            self.assertEqual(self.ask(release(version), "/api/update?now=1")[0].get_json()["version"], offered)
        self.assertGreater(updates.number("v1.10.0"), updates.number("1.9.9"))
        self.assertFalse(self.ask(release())[1].called)  # odpoveď platí šesť hodín

    def test_signed_in_learns_soon(self):
        """Prihlásenému sa nová verzia ponúkne aj v otvorenej appke, ostatným až pri ďalšom spustení."""
        self.assertIsNone(self.ask(release(updates.VERSION))[0].get_json()["version"])
        updates._soon -= updates.SOON + timedelta(seconds=1)  # prešlo päť minút
        self.assertFalse(self.ask(release())[1].called)
        with mock.patch("server.server.account.user", return_value={"id": "x"}):
            answer, asked = self.ask(release())
            self.assertEqual((answer.get_json()["version"], asked.called), ("99.0.0", True))
            self.assertFalse(self.ask(release())[1].called)  # GitHubu sa nepýta pri každej otázke stránky
            updates._soon = datetime.min
            with mock.patch.object(updates, "_ask_news", side_effect=AssertionError("novinky sa sťahujú raz")):
                self.assertTrue(self.ask(release())[0].get_json()["news"])

    def test_news(self):
        versions = news.saved()
        self.assertEqual(versions[0]["version"], updates.VERSION)  # každá verzia povie, čo je v nej nové
        for v in versions:
            self.assertEqual({k: len(x) for k, x in v["sk"].items()}, {k: len(x) for k, x in v["en"].items()}, v["version"])
        self.assertEqual(self.ask(release(), "/api/update?now=1")[0].get_json()["news"], [{"version": "99.0.0", "parts": [{"label": "Nové", "items": ["Rýchlejšie"]}]}])
        self.assertEqual(self.http.get("/api/news").get_json()[0]["parts"][0]["items"], next(versions[0]["sk"][k] for k in ("new", "changed", "fixed") if k in versions[0]["sk"]))
        self.assertEqual(news.view(versions, "de"), news.view(versions, "en"))
        self.assertEqual([v["version"] for v in news.since(versions, "1.2.0")][-1], "1.3.0")
        self.assertRegex(news.release(updates.VERSION), r"^### (New|Changed|Fixed)\n- ")
        for bad in ("{}x", '[{"version": 1, "en": {}, "sk": {}}]', '[{"version": "1.0.0", "en": {"new": [5]}, "sk": {}}]', '[{"en": {}}]', "[5]"):
            with self.assertRaises(ValueError):
                news.read(bad)

    def test_news_are_shown_once_after_update(self):
        with mock.patch.object(server.worker, "start"), mock.patch.object(server.calendar, "start"), mock.patch.object(server.travel, "start"):
            for before, shown in ((None, []), (updates.VERSION, []), ("1.3.0", [v["version"] for v in news.since(news.saved(), "1.3.0")])):
                server.fresh = []
                updates.db.save_settings({"version": before})
                server.start()
                self.assertEqual(server.fresh, shown)
                self.assertEqual(updates.db.get_settings()["version"], updates.VERSION)
        server.fresh = []

    def test_damaged_release_is_refused(self):
        for answer in ({}, {"tag_name": "v99.0.0", "assets": []}, release("latest"), release(browser_download_url="https://example.com/Aviora-Setup.exe"), release(digest=None), release(size=0)):
            with self.assertRaises(ValueError):
                updates.read(answer)

    def test_without_internet(self):
        with self.assertLogs(level="WARNING"):
            self.assertIsNone(self.ask(OSError("bez siete"))[0].get_json()["version"])
            answer = self.ask(OSError("bez siete"), "/api/update?now=1")[0]
        self.assertEqual((answer.status_code, answer.get_json()["error"]), (502, "update_check"))

    def test_only_an_untouched_installer_runs(self):
        for data, runs in ((FILE, True), (FILE[:-1] + b"x", False), (FILE + b"x", False), (FILE[:100], False)):
            updates._job.update(status="", percent=0)
            self.ask(release(), "/api/update?now=1")
            with mock.patch.object(updates, "_open", return_value=io.BytesIO(data)), mock.patch.object(updates, "_run") as run, mock.patch.object(updates.logging, "warning"):
                self.assertEqual(self.http.post("/api/update").status_code, 200)
                until = time.time() + 5
                while updates.state()["status"] != "error" and time.time() < until:  # po skončení inštalačky appka ostala otvorená
                    time.sleep(.01)
            self.assertEqual((run.called, os.path.exists(os.path.join(updates._folder(), updates.NAME))), (runs, runs))
        updates.clean()
        self.assertFalse(os.path.exists(updates._folder()))

    def test_nothing_to_install(self):
        self.ask(release(updates.VERSION))
        self.assertEqual(self.http.post("/api/update").status_code, 404)
        with mock.patch.object(updates, "able", return_value=False):
            self.assertIsNone(self.ask(release())[0].get_json()["version"])
