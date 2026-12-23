"""Čo je nové v jednotlivých verziách. Zoznam je v docs/changelog.json, najnovšia verzia je prvá.

Berie si ho appka aj vydanie na GitHube:
python updates/news.py 1.4.0 novinky.md    uloží text vydania"""
import json
import os
import sys

FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "docs", "changelog.json")
LABELS = {"en": {"new": "New", "changed": "Changed", "fixed": "Fixed"}, "sk": {"new": "Nové", "changed": "Zmenené", "fixed": "Opravené"}}


def read(text):
    """Zoznam verzií. Neúplný alebo pokazený sa odmietne."""
    try:
        versions = json.loads(text)
        for v in versions:
            for lang in LABELS:
                if not isinstance(v["version"], str) or not all(k in LABELS[lang] and all(isinstance(line, str) for line in lines) for k, lines in v[lang].items()):
                    raise ValueError("neplatný zoznam noviniek")
        return versions
    except (KeyError, TypeError, AttributeError) as e:
        raise ValueError("neplatný zoznam noviniek") from e


def saved():
    with open(FILE, encoding="utf-8") as f:
        return read(f.read())


def since(versions, last):
    """Verzie novšie než last."""
    names = [v["version"] for v in versions]
    return versions[:names.index(last)] if last in names else versions


def view(versions, lang):
    """Novinky v jazyku appky. Preložené sú do slovenčiny a angličtiny."""
    lang = lang if lang in LABELS else "en"
    return [{"version": v["version"], "parts": [{"label": LABELS[lang][k], "items": lines} for k, lines in v[lang].items()]} for v in versions]


def release(version):
    """Text vydania na GitHube, slovensky je pod rozkliknutím."""
    found = [v for v in saved() if v["version"] == version]
    if not found:
        raise SystemExit("Verzia %s nie je v docs/changelog.json" % version)
    text = lambda lang: "\n\n".join("### %s\n%s" % (p["label"], "\n".join("- " + line for line in p["items"])) for p in view(found, lang)[0]["parts"])
    return "%s\n\n<details><summary>Slovensky</summary>\n\n%s\n\n</details>\n" % (text("en"), text("sk"))


if __name__ == "__main__":
    with open(sys.argv[2], "w", encoding="utf-8") as out:
        out.write(release(sys.argv[1]))
