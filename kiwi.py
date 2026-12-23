"""Orientačné ceny z verejného vyhľadávača Kiwi.com (https://mcp.kiwi.com)."""
import json
import msvcrt
import os
import threading
import time
import urllib.error
import urllib.request
from datetime import date

import db
import places

URL = "https://mcp.kiwi.com"
PAUSE = 0.4            # Kiwi pri viacerých požiadavkách naraz odmieta, preto idú po jednej.
RETRY_WAITS = (4, 12)  # sekundy pred ďalším pokusom po chybe
CABINS = {"economy": "M", "premiumeconomy": "W", "business": "C", "first": "F"}


class KiwiError(Exception):
    pass


def _call(arguments):
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "search-flight", "arguments": arguments}}
    req = urllib.request.Request(URL, json.dumps(body).encode("utf-8"), {
        "Content-Type": "application/json", "Accept": "application/json, text/event-stream",
        "User-Agent": "generic-client/1.0", "MCP-Protocol-Version": "2025-06-18"})
    try:
        with urllib.request.urlopen(req, timeout=45) as resp:
            raw = resp.read().decode("utf-8")
        events = [line[5:] for line in raw.splitlines() if line.startswith("data:")]
        msg = json.loads(events[-1] if events else raw)
    except urllib.error.HTTPError as e:
        raise KiwiError("Kiwi odpovedalo chybou %d" % e.code)
    except (OSError, ValueError) as e:
        raise KiwiError("Kiwi neodpovedá (%s)" % type(e).__name__)
    result = msg.get("result") or {}
    data = result.get("structuredContent") or {}
    if msg.get("error") or result.get("isError") or data.get("error") or "itineraries" not in data:
        raise KiwiError("Kiwi odmietlo požiadavku: %s" % str(data.get("error") or msg.get("error") or "neznáma chyba")[:200])
    return data["itineraries"] or []


def _airlines(segments):
    return list(dict.fromkeys(s.get("carrierName") or s.get("carrier") or "?" for s in segments))


def _leg(prefix, leg):
    names = _airlines(leg["segments"])
    return names, {
        prefix + "from": leg["from"], prefix + "to": leg["to"],
        prefix + "dep": leg["departureTime"][:16], prefix + "arr": leg["arrivalTime"][:16],
        prefix + "min": round(leg["durationSeconds"] / 60), prefix + "stops": leg["stops"],
        prefix + "via": ", ".join(leg["route"][1:-1]), prefix + "airlines": ", ".join(names)}


def to_flight(item):
    out_names, out = _leg("out_", item["outbound"])
    in_names, back = _leg("in_", item["inbound"])
    bags = item.get("baggage") or {}
    return dict(out, **back, price=item["price"], airlines=", ".join(dict.fromkeys(out_names + in_names)),
                cabin_bags=bags.get("cabinBag"), checked_bags=bags.get("checkedBag"), url=item.get("bookingUrl"))


def search(params, dep, ret):
    fmt = lambda iso: date.fromisoformat(iso).strftime("%d/%m/%Y")
    args = {"flyFrom": params["origin"]["kiwi"], "flyTo": params["dest"]["kiwi"],
            "departureDate": fmt(dep), "returnDate": fmt(ret),
            "adults": params["adults"], "children": params["children"], "infants": params["infants"],
            "cabinClass": CABINS[params["cabin"]], "currency": "EUR",
            "allow_self_transfer": params["self_transfer"]}
    if params.get("max_stops") is not None:
        args["max_sector_stopovers"] = params["max_stops"]
    items = [i for i in _call(args) if i.get("price") and i.get("outbound") and i.get("inbound")]
    return [to_flight(i) for i in items]


class Worker(threading.Thread):
    """Jedno vlákno pre všetky hľadania, takže na Kiwi ide vždy len jedna požiadavka."""

    def __init__(self):
        super().__init__(daemon=True, name="kiwi")
        self.wake = threading.Event()

    @staticmethod
    def wait_for_turn():
        """Ak appka beží dvakrát (okno aj prehliadač), hľadá len prvá z nich."""
        os.makedirs(db.DATA_DIR, exist_ok=True)
        lock = open(os.path.join(db.DATA_DIR, "worker.lock"), "a+")
        while True:
            try:
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                return lock
            except OSError:
                time.sleep(2)

    def run(self):
        self.lock_file = self.wait_for_turn()
        db.stop_interrupted()
        while True:
            search_id = db.next_queued()
            if search_id is None:
                self.wake.wait(2)
                self.wake.clear()
                continue
            try:
                self.process(search_id)
            except Exception as e:  # neočakávaná chyba nesmie zastaviť ďalšie hľadania
                db.set_status(search_id, "error", "Neočakávaná chyba: %s" % e)

    def process(self, search_id):
        if not db.set_status(search_id, "running", only_from=("queued",)):
            return
        search_row = db.get_search(search_id)
        failed_in_row = 0
        for day in [d for d in search_row["days"] if d["status"] == "pending"]:
            if db.get_status(search_id) != "running":
                return
            try:
                flights = self.fetch(search_row["params"], day)
            except KiwiError as e:
                db.set_day(search_id, day["dep"], "error")
                failed_in_row += 1
                if failed_in_row >= 4:
                    db.set_status(search_id, "error", str(e), only_from=("running",))
                    return
                continue
            failed_in_row = 0
            usual = [f["price"] for f in flights if places.same_city(f.get("out_to"), f.get("in_from"))]
            db.save_flights(search_id, day["dep"], day["ret"], "kiwi", flights, lowest=min(usual, default=None))
            db.set_day(search_id, day["dep"], "ok" if flights else "empty")
            time.sleep(PAUSE)
        db.set_status(search_id, "done", only_from=("running",))

    @staticmethod
    def fetch(params, day):
        for wait in RETRY_WAITS + (None,):
            try:
                return search(params, day["dep"], day["ret"])
            except KiwiError:
                if wait is None:
                    raise
                time.sleep(wait)
