"""Orientačné ceny do kalendára, v ktorom sa vyberá obdobie.

Najprv idú naraz otázky na celé týždne a hneď po nich na dni, ktoré v odpovediach chýbali, takže farbu má čo najskôr každý deň.
Až keď je kalendár plný, potichu sa presne overia najlacnejšie dni. Všetko je z Kiwi, rovnako ako výsledky hľadania, takže farby a výsledky k sebe sedia.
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
OLD_DAYS = 14      # dovtedy sa ukážu bledšie, kým príde čerstvá
WEEK = 7           # toľko dní odletu naraz berie jedna otázka
AT_ONCE = 8        # týždne dvoch mesiacov idú naraz (vlastné meranie: 61 dní za 2 až 4 sekundy)
RETRY = 20         # po toľkých sekundách sa skúsia znova dni, ktoré sa nepodarilo načítať
BETTER = 10        # toľko najlacnejších dní sa nakoniec overí presne, farba sa tým pri meraní nezmenila nikdy
RESERVE = 14       # toľko zásoby otázok nechá presné overovanie farbám ďalšieho mesiaca a hľadaniu
FORGET = 12        # keď sa kalendár toľko sekúnd nepýta, je zavretý a načítavanie sa zastaví
LOOK_AGAIN = 30    # po koľkých sekundách sa znova pozrie, čo našli hľadania
BASE = ("adults", "children", "infants", "cabin", "max_stops")


def trip_key(params):
    origins = sorted(p["kiwi"] for p in [params["origin"]] + params.get("nearby", []))
    return [origins, params["dest"]["kiwi"], kiwi.kinds(params)] + [params.get(k) for k in BASE] + [bool(params.get(k)) for k in ("self_transfer", "oneway")] + [params.get("bags") or []]


def _ago(**time_back):
    return (datetime.now() - timedelta(**time_back)).isoformat()


class DayPrices:
    def __init__(self):
        self.lock = threading.Condition()
        self.plan = self.params = None  # čo sa práve načítava: (kľúč, dni, či stačí odhad)
        self.tasks = deque()            # čo treba na vyfarbenie: (druh otázky, dni)
        self.doing = []                 # rozrobené: (plán, úloha)
        self.better = None              # najlacnejšie dni na presné overenie, None: kalendár ešte nie je plný
        self.open = False
        self.errors, self.failed, self.error = 0, None, None
        self.asked = self.built = 0
        self.searched = (None, 0, {})   # čo našli hľadania, prejsť ich všetky pri každej otázke by trvalo

    def start(self):
        for i in range(AT_ONCE):
            threading.Thread(target=self._run, daemon=True, name="calendar-%d" % i).start()

    def view(self, params, first, last, back=None, light=False, open=True):
        """Známe ceny v období, počet dní, ktoré ešte nemajú farbu (left), a počet dní, ktoré sa už iba overujú (better).

        back je zvolený deň odletu: ceny sú potom za celú cestu podľa dňa návratu. light stačí odhad, aby zásoba otázok ostala hľadaniu.
        open False: kalendár je zavretý, vopred sa načítajú iba celé týždne."""
        first = max(first, (back or date.today()) + timedelta(1))
        key = json.dumps([trip_key(params), params["nights"], params["nights_to"]] + ([back.isoformat()] if back else []))
        params = dict(params, back=back.isoformat() if back else None, light=light)
        wanted = [first + timedelta(i) for i in range((last - first).days + 1)]
        wanted = [d for d in wanted if not params.get("days") or d.weekday() in params["days"]]
        plan, now, limit = (key, tuple(wanted), light), time.time(), _ago(hours=FRESH_HOURS)
        found = {} if back else self._searched(plan, params, first, last, limit)
        with self.lock:
            other = plan != self.plan
            if other:
                self.plan, self.params, self.better = plan, params, None  # iný mesiac nečaká na dni predošlého
                self.tasks.clear()
                self.errors, self.failed, self.error = 0, None, None
            opened = open and not self.open or now - self.asked > FORGET
            self.open, self.asked = open, now
            days = db.day_prices(key, first.isoformat(), last.isoformat(), limit)
            for dep, price in found.items():
                if not days.get(dep, {}).get("exact") and (price["exact"] or days.get(dep, {}).get("price") is None):
                    days[dep] = price
            missing = [d for d in wanted if d.isoformat() not in days]
            waiting = self._waiting()
            if missing and (other or opened or not waiting and now - self.built > RETRY):  # aj znova to, čo zlyhalo či medzitým zostarlo
                self.tasks.extend(self._tasks(wanted, set(missing) - waiting, open))
                self.built = now
                if self.tasks:
                    self.errors, self.failed, self.error = 0, None, None
            if open and not light and not back and not missing and self.better is None:
                priced = sorted((d for d in wanted if days[d.isoformat()]["price"] is not None), key=lambda d: days[d.isoformat()]["price"])
                self.better = deque(d for d in priced[:BETTER] if not days[d.isoformat()]["exact"])
            left, better = len(self._waiting()), len(self.better or ()) + sum(p == plan and task[0] == "better" for p, task in self.doing)
            error = self.error
            self.lock.notify_all()
        for dep, price in (db.day_prices(key, first.isoformat(), last.isoformat(), _ago(days=OLD_DAYS)) if missing else {}).items():
            if dep not in days and price["price"] is not None:
                days[dep] = {"price": price["price"], "exact": 0, "old": 1}
        return {"days": days, "left": left, "better": better, "error": error}

    def _waiting(self):
        """Dni zobrazeného kalendára, na ktorých farbu sa ešte čaká."""
        tasks = list(self.tasks) + [task for plan, task in self.doing if plan == self.plan and task[0] != "better"]
        return {d for _, days in tasks for d in days}

    @staticmethod
    def _tasks(wanted, missing, open=True):
        """Jedna otázka na každý týždeň, v ktorom niečo chýba. Zavretý kalendár sa pýta iba na úplne prázdne týždne."""
        for i in range(0, len(wanted), WEEK):
            week = wanted[i:i + WEEK]
            days = [d for d in week if d in missing]
            if days and (open or len(days) == len(week)):
                yield "quick", days

    def _searched(self, plan, *args):
        if self.searched[0] != plan or time.time() - self.searched[1] > LOOK_AGAIN:
            self.searched = (plan, time.time(), self._from_searches(*args))
        return self.searched[2]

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
    def _reserve(params, kind, days):
        """Koľko zásoby otázok nechať iným. Celé týždne idú hneď, farbu z nich dostane každý deň.

        Po výbere presných dátumov (light) sa zvyčajne hneď hľadá, preto dopĺňanie chýbajúcich čísel nechá hľadaniu dosť na prvé letenky."""
        if kind == "better" or params["back"] and (days[0] - date.fromisoformat(params["back"])).days > 35:
            return RESERVE
        if params["light"]:
            return 2 * kiwi.RESERVE if len(days) < WEEK else 0
        return kiwi.RESERVE if kind == "exact" else 0

    def stop(self):
        """Začalo sa hľadanie, kalendár mu uvoľní miesto."""
        with self.lock:
            self.asked, self.searched = 0, (None, 0, {})

    def _next(self):
        """Ďalšia úloha. Presné overovanie začne, až keď na farbu nečaká žiadny deň."""
        with self.lock:
            if not self.tasks and not self.better:
                return None
            if time.time() - self.asked > FORGET:
                self.tasks.clear()
                self.plan = self.better = None  # po otvorení kalendára sa pokračuje tam, kde sa skončilo
                return None
            if self.tasks:
                task = self.tasks.popleft()
            elif self.open and not self._waiting():
                task = "better", [self.better.popleft()]
            else:
                return None
            self.doing.append((self.plan, task))
            return self.plan, self.params, task

    def _left(self, plan):
        """Kalendár už ukazuje niečo iné alebo je zavretý, na túto cenu netreba čakať."""
        return plan != self.plan or time.time() - self.asked > FORGET

    def _run(self):
        while True:
            with self.lock:
                job = self._next()
                if job is None:
                    self.lock.wait(5)
                    continue
            self._do(*job)

    def _do(self, plan, params, task):
        kiwi.how.at_once = kiwi.AT_ONCE if task[0] == "better" else AT_ONCE
        kiwi.how.reserve, kiwi.how.stopped = self._reserve(params, *task), lambda: self._left(plan)
        more, failed = [], None
        try:
            more = self.load(plan[0], params, *task)
        except kiwi.Stopped:
            pass
        except kiwi.KiwiError as e:
            failed = str(e)
        except Exception as e:  # chyba kalendára nesmie zhodiť appku
            failed = "unexpected|%s" % e
        with self.lock:
            self.doing.remove((plan, task))
            if plan == self.plan:
                self._done(task[0], more, failed)
            self.lock.notify_all()

    def _done(self, kind, more, failed):
        if kind == "better":
            if failed and self.better:
                self.better.clear()  # farby už sú, overovanie sa potichu vzdá
            return
        if self.open:
            self.tasks.extend(more)
        self.errors = self.errors + 1 if failed else 0
        self.failed = failed or self.failed
        if self.errors >= 4:
            self.tasks.clear()
        if self.failed and not self._waiting():
            self.error = self.failed

    @staticmethod
    def load(key, params, kind, days):
        """Uloží ceny dní a vráti úlohy pre tie, ktoré Kiwi v odpovedi neprezradilo, lebo ich vytlačili lacnejšie."""
        origins = ",".join(",".join(sorted(places.codes_of(p["kiwi"]))) for p in [params["origin"]] + params.get("nearby", []))
        if len(params.get("nearby", [])) == 0:
            origins = params["origin"]["kiwi"]
        going, first, last, exact = params.get("back"), days[0], days[-1], kind != "quick"
        some = [] if len(days) > (last - first).days else sorted({d.weekday() for d in days})  # medzi dňami sú medzery
        if going and exact:
            flights = kiwi.fetch_kinds(params, origins, going, first.isoformat(), both=False)
        elif going:
            flights = kiwi._patiently(lambda: kiwi.search(params, origins, going, first.isoformat(), last.isoformat(), **({"ret_fly_days": kiwi.fly_days(some)} if some else {})))
        elif exact:
            back = lambda n: (first + timedelta(n)).isoformat()
            flights = kiwi.fetch_kinds(params, origins, first.isoformat(), back(params["nights"]), back(params["nights_to"]), both=False)
        else:
            flights = kiwi._patiently(lambda: kiwi.quick(dict(params, days=some), origins, first, last, whole=True))
        full, prices, asked = len(flights) >= kiwi.FULL, {}, {d.isoformat() for d in days}
        for f in flights:
            day = f["in_dep" if going else "out_dep"][:10]
            if day in asked and kiwi.usual(f) and (going or exact or kiwi.stays(params, f)) and not (kiwi.kinds(params) == "via" and kiwi.is_direct(f)):
                prices[day] = min(f["price"], prices.get(day, f["price"]))
        missing = [d for d in days if d.isoformat() not in prices]
        if exact or not full:
            prices.update({d.isoformat(): None for d in missing})  # v tieto dni nič neletí
            missing = []
        db.save_day_prices(key, prices, exact=exact)
        if len(missing) == len(days):  # ďalšia rovnaká otázka by nepomohla
            return [("exact", [d]) for d in missing]
        if missing and (missing[-1] - missing[0]).days >= WEEK:  # pri vybraných dňoch odletu by deň v týždni neurčil jediný dátum
            half = (len(missing) + 1) // 2
            return [("quick", part) for part in (missing[:half], missing[half:]) if part]
        return [("quick", missing)] if missing else []
