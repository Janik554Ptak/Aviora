"""Upozornenia: znelka, okienko v rohu obrazovky a čo sa v nich píše."""
import os
import struct
import sys
import tempfile
import threading
import time
import unittest
from datetime import date, timedelta
from types import SimpleNamespace as Box
from unittest import mock

from tests.common import AppTest, apart, flight
from app import main
from currencies import rates
from database import db
from desktop import notice, sounds, system, window
from desktop.window import Frame
from flights import kiwi, skyscanner
from languages import texts
from server import server

euros = lambda value: rates.money(value, "EUR")


class News(unittest.TestCase):
    def test_starting_app_hears_the_quit_signal(self):
        busy = [True, True, True, False]
        with mock.patch.object(system, "running", side_effect=lambda kind: kind == "window" and busy.pop(0)), mock.patch.object(system, "fire") as fire, mock.patch.object(system.time, "sleep"):
            system.quit_all()
        self.assertEqual([c.args[0] for c in fire.call_args_list], ["window-quit", "tray-quit"] * 3)

    def test_window_is_away(self):
        frame, forms = Frame(), Box(FormWindowState=Box(Minimized=1))
        form = Box(InvokeRequired=True, WindowState=0, Invoke=lambda action: self.assertIsNone(action()))  # Windows Forms od Pythonu prijme iba None
        frame._window = Box(native=form)
        with mock.patch.dict(sys.modules, System=Box(Func={"T": lambda action: action}, Type="T")), mock.patch.object(Frame, "_forms", staticmethod(lambda: forms)):
            self.assertFalse(frame.away())
            form.WindowState = 1
            self.assertTrue(frame.away())
            form.WindowState, frame.hidden = 0, True
            self.assertTrue(frame.away())

    def test_window_comes_back_as_it_was(self):
        """Minimalizované okno vráti Windows samo, aj zväčšené. Pevné „Normal“ by ho zmenšilo."""
        forms = Box(FormWindowState=Box(Minimized=1))
        for state, calls in ((1, 1), (2, 0), (0, 0)):
            frame, shown, handle = Frame(), [], mock.Mock()
            handle.ToInt64.return_value = 77
            form = Box(WindowState=state, Handle=handle, Show=lambda: shown.append("show"), Activate=lambda: shown.append("front"))
            frame._window, frame.hidden = Box(native=form), True
            with self.subTest(state), mock.patch.object(Frame, "_forms", staticmethod(lambda: forms)), mock.patch.object(frame, "_ui", side_effect=lambda action: action()), \
                    mock.patch.object(window.ctypes, "windll", mock.Mock(), create=True) as windll:
                frame.front()
                show = windll.user32.ShowWindow
                self.assertEqual([(c.args[0].value, c.args[1]) for c in show.call_args_list], [(77, window.RESTORE)] * calls)
                self.assertEqual((form.WindowState, shown, frame.hidden), (state, ["show", "front"], False))

    def test_page_starts_again_after_hiding(self):
        """Nedokončená registrácia: skryté okno sa vráti na prihlásenie. Inak stránka ostane, ako bola."""
        for unfinished in (False, True):
            frame = Frame()
            frame.on_hide = lambda: unfinished
            with self.subTest(unfinished), mock.patch.object(frame, "_run") as run:
                frame._after_hide()
                self.assertEqual([c.args for c in run.call_args_list], [("freshPage()",)] * unfinished)

    def test_background_news(self):
        fav = lambda now, old, at="2", **k: dict({"id": 1, "past": False, "status": "idle", "checked_at": at, "target": None, "dep": "2027-05-12", "params": {"dest": {"label": "Neapol"}},
                                                  "current": {"value": now}, "previous": {"value": old}}, **k)
        say = lambda f, seen, lang="sk": system.news([f], seen, texts.load(lang), euros)
        self.assertIsNone(say(fav(40, 50), {}))  # stav pri spustení sa nehlási
        self.assertEqual(say(fav(40, 50), {1: "1"}), ("Let zlacnel", "Neapol, 12. 5.: 40 €, o 10 € menej"))
        self.assertEqual(say(fav(40, 50, target=45), {1: "1"}, "en"), ("A flight is cheaper", "Neapol, 12/5: 40 €, under your price"))
        self.assertIsNone(say(fav(40, 50), {1: "2"}))  # to isté dvakrát nie
        seen = {}
        self.assertIsNone(say(fav(50, 50, at="1", status="queued"), seen))  # po štarte sa cena hneď kontroluje
        self.assertTrue(say(fav(40, 50), seen))
        self.assertIsNone(say(fav(50, 40), {1: "1"}))
        self.assertIsNone(say(fav(40, 40, target=45), {1: "1"}))
        self.assertIsNone(say(fav(40, 50, status="running"), {1: "1"}))
        self.assertIsNone(system.news([fav(40, 50)], {1: "1"}, texts.load("sk"), euros, only_targets=True))  # stráženie na pozadí je vypnuté
        self.assertTrue(system.news([fav(40, 50, target=45)], {1: "1"}, texts.load("sk"), euros, only_targets=True))
        done = lambda ids, status="done", best=142: system.finished(ids, [{"id": i, "status": status, "best": best, "params": {"origin": {"label": "Viedeň"}, "dest": {"label": "Neapol"}}} for i in (1, 2)], texts.load("sk"), euros)
        self.assertEqual(done([1]), "Viedeň – Neapol: hľadanie je hotové, najlacnejšie za 142 €.")
        self.assertEqual(done([2], best=None), "Viedeň – Neapol: hľadanie je hotové, nič sa nenašlo.")
        self.assertTrue(done([1], "error").endswith("prerušilo."))
        self.assertEqual(done([1, 2]).count("\n"), 1)
        self.assertIsNone(done([7]))  # medzitým zmazané
        title, text = system.news([fav(40, 50, id=i) for i in range(5)], {i: "1" for i in range(5)}, texts.load("sk"), euros)
        self.assertEqual((title, text.count("\n"), text.endswith("a ďalšie: 2")), ("Lety zlacneli", 3, True))


class Announce(AppTest):
    """Dokončené hľadanie: znelka vždy, okienko iba keď je vpredu niečo iné než appka."""
    def look(self, done, away, **more):
        calls = []
        main.tell(server, dict(server.settings(), **more), texts.load("sk"), done, away, lambda: calls.append("znelka"), lambda *a: calls.append(a))
        return calls

    def finish(self, answer=lambda params, origin, dep, ret, *a, **k: [flight(500, dep, ret)]):
        """Hľadanie, ktoré prejde vláknom ako v appke. Vráti jeho číslo a čo vlákno ohlásilo."""
        search_id, worker = self.create(date_to=(date.today() + timedelta(52)).isoformat()).get_json()["id"], kiwi.Worker()
        with mock.patch.object(kiwi, "search", side_effect=apart(answer)), mock.patch.object(kiwi, "quick", return_value=[]), mock.patch.object(kiwi, "reachable", return_value=False), mock.patch.object(kiwi.time, "sleep"):
            worker.step()
        return search_id, [worker.ended.get() for _ in range(worker.ended.qsize())]

    def test_worker_says_what_ended(self):
        search_id, ended = self.finish()
        self.assertEqual((db.get_status(search_id), ended), ("done", [search_id]))
        search_id, ended = self.finish(kiwi.KiwiError("kiwi_silent"))
        self.assertEqual((db.get_status(search_id), ended), ("error", [search_id]))

        def stop(*_, **__):
            db.set_status(db.list_searches()[0]["id"], "stopped")
            return []
        search_id, ended = self.finish(stop)
        self.assertEqual((db.get_status(search_id), ended), ("stopped", []))  # čo človek zastavil sám, sa neoznamuje

    def test_sound_always_window_only_when_busy_elsewhere(self):
        search_id, _ = self.finish()
        self.assertEqual(self.look([search_id], away=False), ["znelka"])
        ring, (title, text, address) = self.look([search_id], away=True)
        self.assertEqual((ring, title, address), ("znelka", "Aviora", str(search_id)))
        self.assertTrue(text.endswith("hľadanie je hotové, najlacnejšie za 500 €."), text)
        self.assertEqual(self.look([], away=True), [])
        self.assertEqual(self.look([10 ** 6], away=True), ["znelka"])  # medzitým zmazané hľadanie nemá čo ukázať

    def test_cheaper_flight(self):
        fav = lambda at: [{"id": 5, "past": False, "status": "idle", "checked_at": at, "target": None, "dep": "2027-05-12", "params": {"dest": {"label": "Neapol"}}, "current": {"value": 40}, "previous": {"value": 50}}]
        for away, background, calls in ((True, "on", ["znelka", ("Let zlacnel", "Neapol, 12. 5.: 40 €, o 10 € menej", "oblubene")]), (False, "on", []), (True, "off", [])):
            with self.subTest(away=away, background=background), mock.patch.object(server, "watched", return_value=fav("2")), mock.patch.dict(server.noticed, {5: "1"}):
                self.assertEqual(self.look([], away, background=background), calls)
        search_id, _ = self.finish()
        with mock.patch.object(server, "watched", return_value=fav("2")), mock.patch.dict(server.noticed, {5: "1"}):
            self.assertEqual(self.look([search_id], True, background="on").count("znelka"), 1)  # dve správy naraz, znelka iba raz

    def test_new_version_does_not_disturb_a_game(self):
        from account import account
        from updates import updates
        frame, told = mock.Mock(), [None]
        with mock.patch.object(account, "user", return_value="ja"), mock.patch.object(updates, "check", return_value="9.9.9"), mock.patch.object(server, "verify_hits") as hits, mock.patch.object(notice, "show") as show, mock.patch.object(notice, "state") as state:
            for away, now, shown in ((True, 2, 0), (True, 3, 0), (False, 5, 0), (True, 5, 1), (True, 5, 1)):  # po hre ju oznámi, druhýkrát už nie
                frame.away.return_value, state.return_value = away, now
                main.tell_version(server, frame, texts.load("sk"), told, notice)
                self.assertEqual(show.call_count, shown, (away, now))
            self.assertEqual(hits.call_count, 1)

    def test_loop_connects_everything(self):
        """Od konca hľadania po okienko: kliknutie otvorí práve to hľadanie."""
        search_id, _ = self.finish()
        opened, shown = [], threading.Event()

        def show(title, text, clicked):
            clicked()
            shown.set()
        with mock.patch.object(sounds, "play") as play, mock.patch.object(notice, "show", side_effect=show), mock.patch.object(system, "aside", return_value=True):
            loop = threading.Thread(target=main.tell_news, args=(server, opened.append, None, lambda: not shown.is_set()), daemon=True)
            loop.start()
            server.worker.ended.put(search_id)
            loop.join(10)
            self.assertFalse(loop.is_alive())
            self.assertEqual((opened, play.call_args.args), ([str(search_id)], ("cabin", 70)))

    def test_page_asks_for_a_sound(self):
        post = lambda **data: self.http.post("/api/sound", json=data).status_code
        with mock.patch.object(sounds, "play") as play:
            self.assertEqual((post(), post(sound="harp"), post(volume=20), post(sound="none")), (200,) * 4)
            self.assertEqual([c.args for c in play.call_args_list], [("cabin", 70), ("harp", 70), ("cabin", 20), ("none", 70)])
            for bad in ({"sound": "x"}, {"sound": []}, {"volume": 101}, {"volume": True}, {"volume": "5"}):
                self.assertEqual(post(**bad), 400, bad)
            play.reset_mock()
            with mock.patch.object(server, "frame", mock.Mock()):
                for aside, calls in ((True, 0), (False, 1)):  # keď je vpredu hra, o cene povie okienko a znelka by bola dvakrát
                    with mock.patch.object(system, "aside", return_value=aside):
                        post(news=True)
                    self.assertEqual(play.call_count, calls)

    def test_aside(self):
        with mock.patch.object(system, "user") as user:
            for owner, aside in ((os.getpid(), False), (os.getpid() + 4, True), (0, True)):
                user.GetForegroundWindow.return_value = 77
                user.GetWindowThreadProcessId.side_effect = lambda _, out: setattr(out._obj, "value", owner)
                self.assertEqual(system.aside(), aside, owner)


class Tidy(AppTest):
    """Vracanie miesta na disku."""
    def test_only_a_big_store_is_cleared(self):
        folder, frame = tempfile.mkdtemp(), Frame()
        frame._window, frame._ui = mock.MagicMock(), lambda action: self.assertIsNone(action())
        clear = frame._window.native.browser.webview.CoreWebView2.Profile.ClearBrowsingDataAsync
        for name, size in (("Cache/Cache_Data/f_1", 700), ("Code Cache/js/a", 400), ("Network/Cookies", 5000)):
            path = os.path.join(folder, "prehliadac", "EBWebView", "Default", *name.split("/"))
            os.makedirs(os.path.dirname(path))
            with open(path, "wb") as f:
                f.write(b"x" * size)
        core = Box(CoreWebView2BrowsingDataKinds=Box(DiskCache="stránky"))
        with mock.patch.object(window.db, "DATA_DIR", folder), mock.patch.dict(sys.modules, {"Microsoft": Box(), "Microsoft.Web": Box(), "Microsoft.Web.WebView2": Box(), "Microsoft.Web.WebView2.Core": core}):
            self.assertFalse(frame.trim(1100))
            clear.assert_not_called()
            self.assertTrue(frame.trim(1099))
            clear.assert_called_once_with("stránky")  # iba odložené stránky, nie cookies
        with mock.patch.object(window.db, "DATA_DIR", tempfile.mkdtemp()):
            self.assertFalse(frame.trim(0))  # prehliadač ešte nič neodložil

    def test_only_in_a_quiet_moment(self):
        for quiet, broken, expected in ((True, None, ["databáza", "stránky"]), (False, None, []), (True, OSError, ["stránky"])):
            done, waits = [], []
            frame = Box(trim=lambda: done.append("stránky"))
            with mock.patch.object(main.db, "shrink", side_effect=broken or (lambda: done.append("databáza"))), mock.patch.object(main.logging, "exception") as told:
                main.tidy(Box(quiet=lambda: quiet), frame, waits.append, lambda: len(waits) < 2)
            self.assertEqual((done, waits, told.call_count), (expected, [main.TIDY_FIRST, main.TIDY_EVERY], int(bool(broken))))
        with mock.patch.object(main.db, "shrink") as shrink:  # stráženie pri hodinách okno nemá
            waits = []
            main.tidy(Box(quiet=lambda: True), None, waits.append, lambda: len(waits) < 2)
            shrink.assert_called_once_with()

    def test_quiet(self):
        verifier = skyscanner.Verifier()
        with mock.patch.object(server, "verifier", verifier):
            self.assertTrue(server.quiet())
            verifier.add(("search", 1), "2027-05-01", "2027-05-08", "https://example.com", None)
            self.assertFalse(server.quiet())
            verifier._set(("search", 1), "failed", "empty")
            self.assertTrue(server.quiet())
        search_id = self.create().get_json()["id"]
        self.assertFalse(server.quiet())
        db.set_status(search_id, "done")
        self.assertTrue(server.quiet())


class ShowFile(unittest.TestCase):
    def test_file_is_marked_in_its_folder(self):
        folder = tempfile.mkdtemp(prefix="moje údaje ")
        path = os.path.join(folder, "Aviora-2027-01-01.json")
        with mock.patch.object(system.subprocess, "Popen") as run:
            system.show_file(path)  # súbor medzitým niekto presunul
            open(path, "w").close()
            system.show_file(path)
        (gone,), (here,) = (c.args for c in run.call_args_list)
        self.assertTrue(gone.endswith('explorer.exe" "%s"' % folder), gone)
        self.assertTrue(here.endswith('explorer.exe" /select,"%s"' % path), here)


class Sounds(unittest.TestCase):
    def test_every_sound(self):
        self.assertEqual(tuple(sounds.NOTES) + ("none",), server.SETTINGS["sound"])
        for name, notes in sounds.NOTES.items():
            data = sounds.wav(name, 70)
            self.assertEqual((data[:4], data[8:16], struct.unpack("<I", data[4:8])[0]), (b"RIFF", b"WAVEfmt ", len(data) - 8), name)
            samples = struct.unpack("<%dh" % ((len(data) - 44) // 2), data[44:])
            self.assertAlmostEqual(len(samples) / sounds.RATE, max(n[1] + n[2] for n in notes) + .1, 2)
            self.assertTrue(4000 < max(map(abs, samples)) < 20000, name)      # počuť ho a neskresľuje
            self.assertLess(max(map(abs, samples[-400:])), 60, name)          # na konci nelupne
        self.assertLess(max(sounds.wav("cabin", 10)[45::2]), 256)

    def test_silence(self):
        with mock.patch.object(sounds, "winmm") as winmm:
            self.assertFalse(sounds.play("none", 70) or sounds.play("cabin", 0))
            winmm.PlaySoundW.assert_not_called()
            sounds.play("drop", 50)
            self.assertEqual(winmm.PlaySoundW.call_count, 2)  # najprv ukončí starý zvuk


class Notices(unittest.TestCase):
    """Okienka sa v testoch kreslia do pamäte, na obrazovke sa neukážu."""
    @classmethod
    def setUpClass(cls):
        notice._start()

    def test_text_fits_in_every_language(self):
        for code in texts.CODES:
            words = texts.load(code)
            card = notice.Card("Aviora", words["finished"].replace("{0}", "Budapešť (BUD), Vienna (VIE), Bratislava (BTS) – Osaka Kansai (KIX)").replace("{1}", "3\u00a0585 €"), 1)
            self.assertTrue(70 <= card.canvas.h <= 2 * notice.PAD + (notice.LINES + 2) * notice.LINE, (code, card.canvas.h))
            card.close()

    def test_long_text_and_big_screen(self):
        long = notice.Card("Lety zlacneli " * 9, "slovo " * 500, 1)
        self.assertLessEqual(long.canvas.h, 2 * notice.PAD + (notice.LINES + 2) * notice.LINE + 3)
        small, big = notice.Card("Aviora", "Text", 1), notice.Card("Aviora", "Text", 2)
        self.assertEqual((big.canvas.w, big.canvas.h), (2 * small.canvas.w, 2 * small.canvas.h))
        for card in (long, small, big):
            card.close()

    def test_every_screen_has_its_own_stack(self):
        """Na nižšej obrazovke by sa inak upozornenie počítalo od tých na vyššej a skončilo by pod jej okrajom."""
        areas = {1: (0, 0, 1920, 1040), 2: (-1366, 0, 0, 728)}

        def place(screen):
            one = notice.Notice("Aviora", "text", lambda: None)
            one.scale, one.card = 1, mock.Mock(**{"canvas.w": 372})

            def info(handle, out):
                out._obj.work = notice.wintypes.RECT(*areas[screen])
            with mock.patch.object(notice, "user", mock.Mock(GetMonitorInfoW=info)):
                return one._place(100)
        with mock.patch.dict(notice._shown, clear=True):
            self.assertEqual([place(1), place(1), place(2), place(1), place(2)], [(1536, 928), (1536, 816), (-384, 616), (1536, 704), (-384, 504)])

    def test_clicks(self):
        one = notice.Notice("Aviora", "Text", None)
        one.scale = 1
        at = lambda x, y: one._message(None, 0x202, 0, y << 16 | x)
        with mock.patch.object(notice, "user") as user:
            user.DefWindowProcW.return_value = 0
            self.assertEqual(one._message(None, 0x21, 0, 0), 3)  # hra ostane vpredu
            at(100, 40)
            self.assertEqual(one.pressed, "text")
            at(notice.WIDTH - 5, 5)
            self.assertEqual(one.pressed, "text")  # platí prvé kliknutie
            one.pressed = None
            at(notice.WIDTH - 5, 5)
            self.assertEqual(one.pressed, "cross")

    def run_hidden(self, state=5, press=None, wait=.5, stay=.1):
        """Celé okienko, ale na obrazovku sa nič nedostane. Vráti, čo sa stalo s kliknutím a ako dlho trvalo."""
        clicked = []
        one = notice.Notice("Aviora", "Text", lambda: clicked.append(1))
        fake = mock.Mock(wraps=notice.user)
        fake.ShowWindow = fake.SetWindowPos = lambda *_: 1
        if press:
            threading.Timer(.1, lambda: setattr(one, "pressed", press)).start()
        threading.Timer(wait, one.over.set).start()
        began = time.monotonic()
        with mock.patch.object(notice, "user", fake), mock.patch.object(notice, "STAY", stay), mock.patch.object(notice, "state", return_value=state):
            one.run()
        self.assertEqual(notice._shown, {})
        return clicked, time.monotonic() - began

    def test_goes_away(self):
        clicked, took = self.run_hidden(wait=5)
        self.assertEqual(clicked, [])
        self.assertLess(took, 3)  # samo po čase
        self.assertEqual((self.run_hidden(press="text")[0], self.run_hidden(press="cross")[0]), ([1], []))

    def test_waits_for_locked_screen(self):
        self.assertLess(self.run_hidden(state=5, wait=3, stay=.7)[1], 2)
        self.assertGreater(self.run_hidden(state=1, wait=3, stay=.7)[1], 2.9)

    def test_more_at_once(self):
        """Ďalšie okienko sa ukáže nad predošlým. Keď sa už nezmestí, začne sa odspodu."""
        made, screen = [], notice.wintypes.RECT(0, 0, 1000, 400)
        with mock.patch.object(notice, "user") as user, mock.patch.dict(notice._shown, clear=True):
            user.GetMonitorInfoW.side_effect = lambda _, info: setattr(info._obj, "work", screen)
            for _ in range(4):
                one = notice.Notice("a", "b", None)
                one.scale, one.card = 1, Box(canvas=Box(w=372))
                made.append(one._place(100))
        self.assertEqual(made, [(616, 288), (616, 176), (616, 64), (616, 288)])


if __name__ == "__main__":
    unittest.main()
