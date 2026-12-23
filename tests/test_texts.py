"""Texty appky vo všetkých jazykoch."""
import json
import re
import unittest
from pathlib import Path

import tests.common  # noqa: F401  vlastný priečinok s údajmi
from languages import texts
from places import places
from server import server

# Koľko tvarov slova má jazyk pri celých číslach: 1 noc, 2 noci, 5 nocí. Jazyky, ktoré tu nie sú, majú dva.
FORMS = {"sk": 3, "cs": 3, "pl": 3, "ru": 3, "uk": 3, "hr": 3, "sr": 3, "ro": 3, "lt": 3, "lv": 3, "sl": 4, "zh": 1, "ja": 1, "ko": 1, "vi": 1, "id": 1, "th": 1, "ms": 1}
PARTS = re.compile(r"\{(\d)(?:([:;])([^}]*))?\}")


def once(pairs):
    """Text zapísaný dvakrát by potichu prepísal ten prvý."""
    twice = {k for k, _ in pairs if [x for x, _ in pairs].count(k) > 1}
    if twice:
        raise ValueError("dvakrát: %s" % twice)
    return dict(pairs)


def read(code):
    return json.loads(Path(texts.FOLDER, code + ".json").read_text(encoding="utf-8"), object_pairs_hook=once)


class Texts(unittest.TestCase):
    def test_every_language_is_complete(self):
        english = read("en")
        self.assertGreater(len(english), 340)
        for code in texts.CODES:
            with self.subTest(code):
                words = read(code)
                self.assertEqual(set(words) ^ set(english), set())
                self.assertTrue(len(words["hero"]) >= 3 and all(len(h) == 2 and all(h) for h in words["hero"]))
                for key, text in words.items():
                    if key == "hero":
                        continue
                    self.assertTrue(text.strip(), key)
                    self.assertEqual(text.count("{"), len(PARTS.findall(text)), key)  # žiadna pokazená zátvorka
                    self.assertEqual({p[0] for p in PARTS.findall(text)}, {p[0] for p in PARTS.findall(english[key])}, key)
                    for _, kind, forms in PARTS.findall(text):
                        if kind:
                            self.assertEqual(len(forms.split("|")), FORMS.get(code, 2), key)

    def test_page_uses_only_known_texts(self):
        used, pages = set(), Path(server.app.static_folder)
        for path in [pages / "index.html", *pages.rglob("*.js")]:
            used |= set(re.findall(r"data-t(?:-\w+)?=\"(\w+)\"|\bt\('(\w+)'(?! ?\+)", path.read_text(encoding="utf-8")))
        self.assertEqual({a or b for a, b in used} - set(read("en")), set())

    def test_places_are_translated(self):
        names = json.loads(Path(places.__file__).with_name("names.json").read_text(encoding="utf-8"))
        self.assertEqual(set(texts.CODES) - set(names), {"sk", "en"})
        for code, own in names.items():
            self.assertGreater(len(own["countries"]), 230, code)
