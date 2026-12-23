"""Texty stránky v oboch jazykoch."""
import os
import re
import unittest
from pathlib import Path

import tests.common  # noqa: F401  vlastný priečinok s údajmi
from server import server


class Texts(unittest.TestCase):
    def test_both_languages_have_the_same_keys(self):
        with open(os.path.join(server.app.static_folder, "js", "i18n.js"), encoding="utf-8") as f:
            text = f.read()
        keys = [set(re.findall(r"(?:^\s*|, )([a-z]\w*): (?=['`\[(]|\w+ => )", part, re.M)) for part in text[text.index("  sk: {"):].split("  en: {")]
        self.assertGreater(len(keys[0]), 250)
        self.assertEqual(keys[0] ^ keys[1], set())
        used = set()
        pages = Path(server.app.static_folder)
        for path in [pages / "index.html", *pages.rglob("*.js")]:
            with open(path, encoding="utf-8") as f:
                used |= set(re.findall(r"data-t(?:-\w+)?=\"(\w+)\"|\bt\('(\w+)'(?! ?\+)", f.read()))
        self.assertEqual({a or b for a, b in used} - keys[0], set())
