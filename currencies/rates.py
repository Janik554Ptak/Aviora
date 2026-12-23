"""Meny a ich kurzy. Ceny sú v databáze vždy v eurách, na inú menu sa prepočítajú až pri zobrazení.

Kurzy vydáva každý pracovný deň Európska centrálna banka, zadarmo a bez kľúča. Kto má eurá, toho appka nič nesťahuje."""
import ctypes
import logging
import re
import threading
import urllib.request
from datetime import datetime, timedelta

from database import db

URL = "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml"
FRESH = timedelta(hours=6)    # po takom čase sa opýta znova
AGAIN = timedelta(minutes=5)  # po neúspechu to skúsi skôr
START = {"day": "2026-12-22", "rates": {  # kým sa prvýkrát podarí stiahnuť dnešné
    "AUD": 1.6458, "BRL": 6.0686, "CAD": 1.5345, "CHF": .9247, "CNY": 7.1692, "CZK": 24.435, "DKK": 7.4757, "GBP": .83609, "HKD": 8.3749, "HUF": 366.55,
    "IDR": 19702.15, "ILS": 3.582, "INR": 99.1975, "ISK": 136.0, "JPY": 172.84, "KRW": 1431.26, "MXN": 21.4137, "MYR": 4.4636, "NOK": 10.609, "NZD": 1.987,
    "PHP": 68.657, "PLN": 4.4338, "RON": 5.349, "SEK": 11.2555, "SGD": 1.3909, "THB": 36.448, "TRY": 55.0132, "USD": 1.069, "ZAR": 19.0987}}
CODES = tuple(sorted(["EUR", *START["rates"]]))
_lock, _next = threading.Lock(), datetime.min


def windows():
    """Mena podľa oblasti nastavenej vo Windows. Ak ju appka nemá, tak euro."""
    text = ctypes.create_unicode_buffer(9)
    ctypes.WinDLL("kernel32").GetLocaleInfoEx(None, 0x15, text, 9)
    return text.value if text.value in CODES else "EUR"


def _download():
    request = urllib.request.Request(URL, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(request, timeout=8) as answer:
        return answer.read(200000).decode("utf-8", "replace")


def read(text):
    """Deň a kurzy zo stránky banky. Neúplná odpoveď sa odmietne."""
    day = re.search(r"time=['\"](\d{4}-\d\d-\d\d)['\"]", text)
    rates = {code: float(rate) for code, rate in re.findall(r"currency=['\"]([A-Z]{3})['\"]\s+rate=['\"](\d+(?:\.\d+)?)['\"]", text)}
    if not day or len(rates) < 15 or min(rates.values()) <= 0:
        raise ValueError("kurzy sa nedajú prečítať")
    return {"day": day.group(1), "rates": rates}


def saved():
    """Posledné známe kurzy. Mena, ktorú banka prestala uvádzať, má posledný známy kurz."""
    last = db.get_settings().get("rates") or START
    return {"day": last["day"], "rates": {**START["rates"], **last["rates"]}}


def current():
    """Čerstvé kurzy. Bez internetu ostanú posledné známe."""
    global _next
    with _lock:
        if datetime.now() >= _next:
            try:
                db.save_settings({"rates": read(_download())})
                _next = datetime.now() + FRESH
            except (OSError, ValueError) as e:
                logging.warning("Kurzy sa nestiahli: %s", e)
                _next = datetime.now() + AGAIN
    return saved()


def money(euros, currency):
    """Cena do upozornenia Windows, napríklad 638 € alebo 15 590 CZK."""
    value = euros if currency == "EUR" else euros * saved()["rates"][currency]
    return "%s %s" % ("{:,}".format(round(value)).replace(",", "\u00a0"), "€" if currency == "EUR" else currency)
