"""Nová verzia appky. Vydania sú na GitHube, zadarmo a bez kľúča.

Appka sa opýta na posledné vydanie, inštalačku stiahne, porovná jej odtlačok a spustí ju. Inštalačka appku zavrie, vymení a znova otvorí."""
import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import threading
import urllib.request
from datetime import datetime, timedelta

from app.version import VERSION
from database import db
from desktop import system
from updates import news

LATEST = "https://api.github.com/repos/Janik554Ptak/Aviora/releases/latest"
FILES = "https://github.com/Janik554Ptak/Aviora/releases/download/"  # odinakiaľ sa inštalačka nestiahne
NEWS = "https://raw.githubusercontent.com/Janik554Ptak/Aviora/v%s/docs/changelog.json"
NAME = "Aviora-Setup.exe"
BIGGEST = 200_000_000
FRESH = timedelta(hours=6)     # po takom čase sa opýta znova
SOON = timedelta(minutes=5)    # za prihláseného človeka častejšie, GitHub dovolí 60 otázok za hodinu
AGAIN = timedelta(minutes=30)  # po neúspechu to skúsi skôr
_lock, _next, _soon, _found = threading.Lock(), datetime.min, datetime.min, None
_job = {"status": "", "percent": 0}  # loading (sťahuje sa), installing (beží inštalačka), error


def able():
    """Aktualizovať sa vie iba nainštalovaná appka, nie spustenie z Pythonu."""
    return system.FROZEN


def number(version):
    """v1.2.10 -> (1, 2, 10), aby bola 1.10 viac ako 1.9"""
    parts = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", version)
    if not parts:
        raise ValueError("neznáme číslo verzie")
    return tuple(int(p) for p in parts.groups())


def read(answer):
    """Verzia, adresa, veľkosť a odtlačok inštalačky z odpovede GitHubu. Neúplná odpoveď sa odmietne."""
    try:
        file = next(a for a in answer["assets"] if a["name"] == NAME)
        url, size, digest = file["browser_download_url"], file["size"], re.fullmatch(r"sha256:([0-9a-f]{64})", file["digest"])
        version = ".".join(str(n) for n in number(answer["tag_name"]))
        if not url.startswith(FILES) or not digest or not 0 < size < BIGGEST:
            raise ValueError("neúplné vydanie")
    except (KeyError, TypeError, StopIteration) as e:
        raise ValueError("neúplné vydanie") from e
    return {"version": version, "url": url, "size": size, "sha256": digest.group(1)}


def _open(url):
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=15)


def _ask():
    with _open(LATEST) as answer:
        return json.loads(answer.read(2_000_000))


def _ask_news(version):
    """Novinky z nového vydania. Bez nich sa aktualizovať dá tiež."""
    try:
        with _open(NEWS % version) as answer:
            return news.read(answer.read(500_000).decode("utf-8"))
    except (OSError, ValueError) as e:
        logging.warning("Novinky sa nenačítali: %s", e)
        return []


def whats_new():
    """Novinky všetkých verzií medzi touto a ponúkanou."""
    if _found and "news" not in _found:
        _found["news"] = news.since(_ask_news(_found["version"]), VERSION)
    return _found["news"] if _found else []


def check(now=False, often=False):
    """Číslo novej verzie alebo None. now=True sa opýta hneď a pri neúspechu vyvolá chybu, often=True sa pýta každých päť minút."""
    global _next, _soon, _found
    if not able():
        return None
    with _lock:
        if now or datetime.now() >= (_soon if often else _next):
            try:
                found = read(_ask())
                if not _found or _found["version"] != found["version"]:  # inak ostanú aj stiahnuté novinky
                    _found = found
                _next, _soon = datetime.now() + FRESH, datetime.now() + SOON
            except (OSError, ValueError) as e:
                logging.warning("Nová verzia sa nedala zistiť: %s", e)
                _next = _soon = datetime.now() + AGAIN
                if now:
                    raise
        return _found["version"] if _found and number(_found["version"]) > number(VERSION) else None


def state():
    return dict(_job)


def _folder():
    return os.path.join(db.DATA_DIR, "aktualizacia")


def clean():
    """Po aktualizácii už inštalačku netreba."""
    shutil.rmtree(_folder(), ignore_errors=True)


def _fetch(found):
    os.makedirs(_folder(), exist_ok=True)
    path, done, digest = os.path.join(_folder(), NAME), 0, hashlib.sha256()
    with _open(found["url"]) as answer, open(path, "wb") as f:
        while part := answer.read(65536):
            done += len(part)
            if done > found["size"]:
                break
            digest.update(part)
            f.write(part)
            _job["percent"] = 100 * done // found["size"]
    if done != found["size"] or digest.hexdigest() != found["sha256"]:
        os.remove(path)
        raise ValueError("stiahnutý súbor nesedí s vydaním")
    return path


def _run(path, lang):
    return subprocess.Popen([path, "/SILENT", "/SP-", "/SUPPRESSMSGBOXES", "/NORESTART", "/UPDATE=1", "/LANG=" + ("sk" if lang == "sk" else "en")],
                            close_fds=True, cwd=os.path.expanduser("~"), creationflags=0x8 | 0x200)  # prežije zavretie appky


def install(lang):
    """Na pozadí stiahne a spustí inštalačku. Vráti False, ak nie je čo inštalovať."""
    if check() is None:
        return False
    with _lock:
        if _job["status"] in ("loading", "installing"):
            return True
        _job.update(status="loading", percent=0)
        found = _found

    def work():
        try:
            process = _run(_fetch(found), lang)
            _job["status"] = "installing"
            process.wait()
            _job["status"] = "error"  # inštalačka by appku zavrela, takže sa nepodarila
        except (OSError, ValueError) as e:
            logging.warning("Aktualizácia sa nepodarila: %s", e)
            _job["status"] = "error"
    threading.Thread(target=work, daemon=True, name="update").start()
    return True
