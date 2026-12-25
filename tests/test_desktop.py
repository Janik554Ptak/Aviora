"""Upozornenia Windows na lacnejšie lety."""
import sys
import unittest
from types import SimpleNamespace as Box
from unittest import mock

import tests.common  # noqa: F401  vlastný priečinok s údajmi
from currencies import rates
from desktop import system, window
from desktop.window import Frame
from languages import texts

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
        done = lambda before, after, best=142: system.finished(before, after, lambda: [{"id": i, "status": after[i], "best": best, "params": {"origin": {"label": "Viedeň"}, "dest": {"label": "Neapol"}}} for i in after], texts.load("sk"), euros)
        self.assertEqual(done({1: "running"}, {1: "done"}), (1, "Viedeň – Neapol: hľadanie je hotové, najlacnejšie za 142 €."))
        self.assertEqual(done({1: "done"}, {1: "done", 2: "done"}, None), (2, "Viedeň – Neapol: hľadanie je hotové, nič sa nenašlo."))
        self.assertTrue(done({1: "queued"}, {1: "error"})[1].endswith("prerušilo."))
        for after in ("running", "stopped"):
            self.assertIsNone(done({1: "running"}, {1: after}))
        self.assertIsNone(done({1: "done"}, {1: "done"}))
        title, text = system.news([fav(40, 50, id=i) for i in range(5)], {i: "1" for i in range(5)}, texts.load("sk"), euros)
        self.assertEqual((title, text.count("\n"), text.endswith("a ďalšie: 2")), ("Lety zlacneli", 3, True))
