"""Upozornenia Windows na lacnejšie lety."""
import unittest

import tests.common  # noqa: F401  vlastný priečinok s údajmi
from currencies import rates
from desktop import system
from languages import texts

euros = lambda value: rates.money(value, "EUR")


class News(unittest.TestCase):
    def test_background_news(self):
        fav = lambda now, old, at="2", **k: dict({"id": 1, "past": False, "status": "idle", "checked_at": at, "target": None, "dep": "2027-05-12", "params": {"dest": {"label": "Neapol"}},
                                                  "current": {"value": now}, "previous": {"value": old}}, **k)
        say = lambda f, seen, lang="sk": system.news([f], seen, texts.load(lang), euros)
        self.assertIsNone(say(fav(40, 50), {}))  # stav pri spustení sa nehlási
        self.assertEqual(say(fav(40, 50), {1: "1"}), ("Let zlacnel", "Neapol, 12. 5.: 40 €, o 10 € menej"))
        self.assertEqual(say(fav(40, 50, target=45), {1: "1"}, "en"), ("A flight is cheaper", "Neapol, 12/5: 40 €, under your price"))
        self.assertIsNone(say(fav(40, 50), {1: "2"}))  # to isté dvakrát nie
        self.assertIsNone(say(fav(50, 40), {1: "1"}))
        self.assertIsNone(say(fav(40, 40, target=45), {1: "1"}))
        self.assertIsNone(say(fav(40, 50, status="running"), {1: "1"}))
        title, text = system.news([fav(40, 50, id=i) for i in range(5)], {i: "1" for i in range(5)}, texts.load("sk"), euros)
        self.assertEqual((title, text.count("\n"), text.endswith("a ďalšie: 2")), ("Lety zlacneli", 3, True))
