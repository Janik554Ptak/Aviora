"""Jazyky appky. Každý jazyk je jeden súbor .json v tomto priečinku, nový jazyk stačí pridať ako ďalší súbor.

{0} v texte je údaj, {0:noc|noci|nocí} číslo so správnym tvarom slova a {0;je|sú} iba tvar slova.
Texty používa stránka (frontend/js/i18n.js) aj upozornenia pri hodinách (desktop/system.py)."""
import ctypes
import json
import os
from functools import lru_cache

FOLDER = os.path.dirname(os.path.abspath(__file__))
CODES = tuple(sorted(name[:-5] for name in os.listdir(FOLDER) if name.endswith(".json")))
SAME = {"no": "nb", "nn": "nb"}  # Windows má pre nórčinu viac kódov


@lru_cache(None)
def load(code):
    """Všetky texty jazyka."""
    with open(os.path.join(FOLDER, code + ".json"), encoding="utf-8") as f:
        return json.load(f)


def names():
    """Kód jazyka a ako sa jazyk volá sám v sebe."""
    return {code: load(code)["name"] for code in CODES}


def windows():
    """Jazyk Windows. Ak ho appka nemá, tak angličtina."""
    kernel, name = ctypes.WinDLL("kernel32"), ctypes.create_unicode_buffer(85)
    kernel.LCIDToLocaleName(kernel.GetUserDefaultUILanguage(), name, 85, 0)
    code = name.value.split("-")[0].lower()
    code = SAME.get(code, code)
    return code if code in CODES else "en"
