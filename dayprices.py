"""Orientačné ceny do kalendára, v ktorom sa vyberá obdobie.

Najprv idú rýchle požiadavky po troch dňoch (farby sú hneď), potom presná cena každého dňa.
Všetko je z Kiwi, rovnako ako výsledky hľadania, takže farby a výsledky k sebe sedia.
"""
import json
import threading
import time
from collections import deque
from datetime import date, datetime, timedelta

import db
import kiwi
import places

FRESH_HOURS = 48   # staršie ceny sa načítajú znova
WINDOW = 3         # toľko dní odletu naraz berie rýchla požiadavka
FORGET = 12        # keď sa kalendár toľko sekúnd nepýta, je zavretý a načítavanie sa zastaví
BASE = ("adults", "children", "infants", "cabin", "max_stops", "self_transfer")


def _base(params):
    origins = sorted(p["kiwi"] for p in [params["origin"]] + params.get("nearby", []))
    return [origins, params["dest"]["kiwi"], kiwi.kinds(params)] + [params.get(k) for k in BASE]


class DayPrices:
    def __init__(self):
        self.lock = threading.Lock()
        self.wake = threading.Event()
        self.plan = None      # čo sa práve načítava: (kľúč, prvý deň, posledný deň)
        self.params = None
        self.tasks = deque()
        self.busy = self.errors = 0
        self.error = None
        self.asked = 0

    def start(self):
        for i in range(kiwi.AT_ONCE):
            threading.Thread(target=self._run, daemon=True, name="calendar-%d" % i).start()

    def view(self, params, first, last):
        """Známe ceny v období a počet dní, ktoré ešte chýbajú. Chýbajúce sa začnú načítavať."""
        first = max(first, date.today() + timedelta(1))
        key = json.dumps([_base(params), params["nights"], params["nights_to"]])
        limit = (datetime.now() - timedelta(hours=FRESH_HOURS)).isoformat()
        days = db.day_prices(key, first.isoformat(), last.isoformat(), limit)
        for dep, price in self._from_searches(params, first, last, limit).items():
            if not days.get(dep, {}).get("exact"):
                days[dep] = {"price": price, "exact": 1}
        plan = (key, first, last)
        with self.lock:
            self.asked = time.time()
            if plan != self.plan:
                self.plan, self.params, self.errors, self.error = plan, params, 0, None
                self.tasks = deque(self._tasks(first, last, days))
            left, error = len(self.tasks) + self.busy, self.error
        self.wake.set()
        return {"days": days, "left": left, "error": error}

    @staticmethod
    def _tasks(first, last, days):
        every = [first + timedelta(i) for i in range((last - first).days + 1)]
        for i in range(0, len(every), WINDOW):
            group = every[i:i + WINDOW]
            if any(d.isoformat() not in days for d in group):
                yield "quick", group[0], group[-1]
        for d in every:
            if not days.get(d.isoformat(), {}).get("exact"):
                yield "exact", d, d

    @staticmethod
    def _from_searches(params, first, last, limit):
        """Čo už našlo hľadanie s rovnakým zadaním, netreba načítavať znova."""
        out, base = {}, _base(params)
        for s in db.list_searches():
            p = s["params"]
            if p["nights"] > params["nights"] or p.get("nights_to", p["nights"]) < params["nights_to"] or _base(p) != base:
                continue
            for f in db.get_flights(s["id"]):
                stay = (date.fromisoformat(f["ret"]) - date.fromisoformat(f["dep"])).days
                if (f["source"] == "kiwi" and f["fetched_at"] > limit and first.isoformat() <= f["dep"] <= last.isoformat()
                        and params["nights"] <= stay <= params["nights_to"] and kiwi.usual(f)):
                    out[f["dep"]] = min(f["price"], out.get(f["dep"], f["price"]))
        return out

    def _next(self):
        with self.lock:
            if not self.tasks:
                return None
            if time.time() - self.asked > FORGET:
                self.tasks.clear()
                self.plan = None  # po otvorení kalendára sa pokračuje tam, kde sa skončilo
                return None
            self.busy += 1
            return self.plan, self.params, self.tasks.popleft()

    def _run(self):
        while True:
            job = self._next()
            if job is None:
                self.wake.wait(5)
                self.wake.clear()
                continue
            plan, params, task = job
            try:
                self.load(plan[0], params, *task)
                failed = None
            except kiwi.KiwiError as e:
                failed = str(e)
            except Exception as e:  # chyba kalendára nesmie zhodiť appku
                failed = "unexpected|%s" % e
            with self.lock:
                self.busy -= 1
                if plan == self.plan:
                    self.errors = self.errors + 1 if failed else 0
                    if self.errors >= 4:
                        self.tasks.clear()
                        self.error = failed

    @staticmethod
    def load(key, params, kind, first, last):
        origins = ",".join(",".join(sorted(places.codes_of(p["kiwi"]))) for p in [params["origin"]] + params.get("nearby", []))
        if len(params.get("nearby", [])) == 0:
            origins = params["origin"]["kiwi"]
        if kind == "quick":
            flights = kiwi.quick(params, origins, first, last)
        else:
            back = lambda n: (first + timedelta(n)).isoformat()
            flights = kiwi.fetch_kinds(params, origins, first.isoformat(), back(params["nights"]), back(params["nights_to"]), both=False)
        prices = {}
        for f in flights:
            dep = f["out_dep"][:10]
            if kiwi.usual(f) and first.isoformat() <= dep <= last.isoformat():
                prices[dep] = min(f["price"], prices.get(dep, f["price"]))
        if kind == "exact":
            prices.setdefault(first.isoformat(), None)  # v tento deň nič neletí
        db.save_day_prices(key, prices, exact=kind == "exact")
