"""Orientačné ceny do kalendára, v ktorom sa vyberá obdobie.

Najprv idú rýchle požiadavky na celé týždne (farby sú hneď), potom na trojice dní, v ktorých niečo chýba, a nakoniec presná cena každého dňa.
Všetko je z Kiwi, rovnako ako výsledky hľadania, takže farby a výsledky k sebe sedia.
"""
import json
import threading
import time
from collections import deque
from datetime import date, datetime, timedelta

from database import db
from flights import kiwi
from places import places

FRESH_HOURS = 48   # staršie ceny sa načítajú znova
WINDOWS = (7, 3)   # toľko dní odletu naraz berú rýchle požiadavky
RETRY = 20         # po toľkých sekundách sa skúsia znova dni, ktoré sa nepodarilo načítať
RESERVE = 14       # toľko zásoby požiadaviek nechajú presné ceny rýchlym farbám ďalšieho mesiaca
FORGET = 12        # keď sa kalendár toľko sekúnd nepýta, je zavretý a načítavanie sa zastaví
BASE = ("adults", "children", "infants", "cabin", "max_stops")


def trip_key(params):
    origins = sorted(p["kiwi"] for p in [params["origin"]] + params.get("nearby", []))
    return [origins, params["dest"]["kiwi"], kiwi.kinds(params)] + [params.get(k) for k in BASE] + [bool(params.get(k)) for k in ("self_transfer", "oneway")] + [params.get("bags") or []]


class DayPrices:
    def __init__(self):
        self.lock = threading.Lock()
        self.wake = threading.Event()
        self.plan = None      # čo sa práve načítava: (kľúč, prvý deň, posledný deň)
        self.params = None
        self.tasks = deque()
        self.busy = self.errors = 0
        self.error = None
        self.asked = self.built = 0

    def start(self):
        for i in range(kiwi.AT_ONCE):
            threading.Thread(target=self._run, daemon=True, name="calendar-%d" % i).start()

    def view(self, params, first, last, back=None, light=False):
        """Známe ceny v období a počet dní, ktoré ešte chýbajú. Chýbajúce sa začnú načítavať.

        back je zvolený deň odletu: ceny sú potom za celú cestu podľa dňa návratu. light stačí odhad, aby zásoba otázok ostala hľadaniu."""
        first = max(first, (back or date.today()) + timedelta(1))
        key = json.dumps([trip_key(params), params["nights"], params["nights_to"]] + ([back.isoformat()] if back else []))
        params = dict(params, back=back.isoformat() if back else None, light=light)
        limit = (datetime.now() - timedelta(hours=FRESH_HOURS)).isoformat()
        days = db.day_prices(key, first.isoformat(), last.isoformat(), limit)
        for dep, found in ({} if back else self._from_searches(params, first, last, limit)).items():
            if not days.get(dep, {}).get("exact") and (found["exact"] or dep not in days):
                days[dep] = found
        wanted = [first + timedelta(i) for i in range((last - first).days + 1)]
        wanted = [d for d in wanted if not params.get("days") or d.weekday() in params["days"]]
        plan = (key, tuple(wanted), light)
        with self.lock:
            self.asked = time.time()
            other = plan != self.plan
            if other:
                self.plan, self.params, self.errors, self.error = plan, params, 0, None
            if other or not self.tasks and not self.busy and time.time() - self.built > RETRY:  # iný mesiac nečaká na dni predošlého
                # Prvé načítanie, alebo znova to, čo zlyhalo či medzitým zostarlo.
                self.tasks, self.built = deque(self._tasks(wanted, days, bool(back), light)), time.time()
                if self.tasks:
                    self.errors, self.error = 0, None
            left, error = len(self.tasks) + self.busy, self.error
        self.wake.set()
        return {"days": days, "left": left, "error": error}

    @staticmethod
    def _tasks(every, days, back=False, light=False):
        for size in WINDOWS[:1] if back else WINDOWS:
            for i in range(0, len(every), size):
                group = every[i:i + size]
                if any(d.isoformat() not in days for d in group) and (size == WINDOWS[-1] or len(group) > WINDOWS[-1]):
                    yield "quick", group[0], group[-1]
        for d in every if back or not light else ():
            if d.isoformat() not in days if back else not days.get(d.isoformat(), {}).get("exact"):
                yield "exact", d, d

    @staticmethod
    def _from_searches(params, first, last, limit):
        """Čo už našlo hľadanie s rovnakým zadaním, netreba načítavať znova. Rýchly prechod hľadania dá iba odhad."""
        out, base = {}, trip_key(params)
        for s in db.list_searches():
            p = s["params"]
            if p["nights"] > params["nights"] or p.get("nights_to", p["nights"]) < params["nights_to"] or trip_key(p) != base:
                continue
            unfinished = db.unfinished_days(s["id"])
            for f in db.get_flights(s["id"]):
                stay = (date.fromisoformat(f["ret"]) - date.fromisoformat(f["dep"])).days
                if (f["source"] == "kiwi" and f["fetched_at"] > limit and first.isoformat() <= f["dep"] <= last.isoformat()
                        and params["nights"] <= stay <= params["nights_to"] and kiwi.usual(f)):
                    exact, old = int(not f["rough"] and f["dep"] not in unfinished), out.get(f["dep"])
                    if old is None or (exact, -f["price"]) > (old["exact"], -old["price"]):
                        out[f["dep"]] = {"price": f["price"], "exact": exact}
        return out

    @staticmethod
    def _reserve(params, kind, first, last):
        """Koľko zásoby otázok nechať iným. Pri presných dátumoch idú hneď iba celé týždne a návraty do piatich týždňov, zvyšok počká."""
        if not params["light"]:
            return RESERVE if kind == "exact" else 0
        soon = not params["back"] or (first - date.fromisoformat(params["back"])).days <= 35
        return 0 if soon and (last - first).days >= WINDOWS[-1] else kiwi.BURST - 2

    def stop(self):
        """Začalo sa hľadanie, kalendár mu uvoľní miesto."""
        with self.lock:
            self.asked = 0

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

    def _left(self, plan):
        """Kalendár už ukazuje niečo iné alebo je zavretý, na túto cenu netreba čakať."""
        return plan != self.plan or time.time() - self.asked > FORGET

    @staticmethod
    def _known(plan, kind, first, last, back=None):
        """Dni, ktoré už doplnila odpoveď na celý týždeň, sa nežiadajú znova."""
        if not back and (kind != "quick" or (last - first).days >= WINDOWS[-1]):
            return False
        limit = (datetime.now() - timedelta(hours=FRESH_HOURS)).isoformat()
        found = db.day_prices(plan[0], first.isoformat(), last.isoformat(), limit)
        return all(d.isoformat() in found for d in plan[1] if first <= d <= last)

    def _run(self):
        while True:
            job = self._next()
            if job is None:
                self.wake.wait(5)
                self.wake.clear()
                continue
            plan, params, task = job
            kiwi.how.reserve, kiwi.how.stopped = self._reserve(params, *task), lambda: self._left(plan)
            try:
                if not self._known(plan, *task, back=params.get("back")):
                    self.load(plan[0], params, *task)
                failed = None
            except kiwi.Stopped:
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
        going = params.get("back")
        if going:
            flights = kiwi.fetch_kinds(params, origins, going, first.isoformat(), last.isoformat(), both=False)
        elif kind == "quick":
            flights = kiwi._patiently(lambda: kiwi.quick(params, origins, first, last))
        else:
            back = lambda n: (first + timedelta(n)).isoformat()
            flights = kiwi.fetch_kinds(params, origins, first.isoformat(), back(params["nights"]), back(params["nights_to"]), both=False)
        prices = {}
        for f in flights:
            dep = f["in_dep" if going else "out_dep"][:10]
            if kiwi.usual(f) and first.isoformat() <= dep <= last.isoformat():
                prices[dep] = min(f["price"], prices.get(dep, f["price"]))
        if kind == "exact":
            prices.setdefault(first.isoformat(), None)  # v tento deň nič neletí
        db.save_day_prices(key, prices, exact=kind == "exact")
