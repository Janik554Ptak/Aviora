"""Približné miesto, kde človek je, aby appka ponúkla letiská v okolí.

Zistí sa podľa internetového pripojenia cez GeoJS (zadarmo a bez kľúča), presnosť sú desiatky kilometrov. Uloží sa zaokrúhlené na desatinu stupňa,
teda asi na desať kilometrov. V nastaveniach sa to dá vypnúť, vtedy sa miesto vymaže a nič sa nezisťuje."""
import json
import logging
import threading
import urllib.request
from datetime import datetime, timedelta

from database import db

URL = "https://get.geojs.io/v1/ip/geo.json"
FRESH = timedelta(hours=12)    # po takom čase sa opýta znova
AGAIN = timedelta(minutes=30)  # po neúspechu to skúsi skôr
_lock, _next = threading.Lock(), datetime.min


def _download():
    request = urllib.request.Request(URL, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(request, timeout=5) as answer:
        return answer.read(20000).decode("utf-8", "replace")


def read(text):
    """Zemepisná šírka a dĺžka z odpovede. Neúplná odpoveď sa odmietne."""
    try:
        answer = json.loads(text)
        lat, lon = float(answer["latitude"]), float(answer["longitude"])
    except (KeyError, TypeError) as e:
        raise ValueError("miesto sa nedá prečítať") from e
    if not (-90 <= lat <= 90 and -180 <= lon <= 180) or lat == lon == 0:
        raise ValueError("miesto sa nedá prečítať")
    return [round(lat, 1), round(lon, 1)]


def saved():
    """Posledné známe miesto (šírka, dĺžka) alebo None."""
    return db.get_settings().get("spot")


def current():
    """Čerstvé miesto. Bez internetu ostane posledné známe."""
    global _next
    with _lock:
        if datetime.now() >= _next:
            try:
                db.save_settings({"spot": read(_download())})
                _next = datetime.now() + FRESH
            except (OSError, ValueError) as e:
                logging.warning("Približné miesto sa nezistilo: %s", e)
                _next = datetime.now() + AGAIN
    return saved()


def forget():
    global _next
    with _lock:
        _next = datetime.min
        db.save_settings({"spot": None})
