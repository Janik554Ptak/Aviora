"""Orientačné ceny do kalendára, v ktorom sa vyberá obdobie.

Najprv idú naraz otázky na celé týždne a hneď po nich na dni, ktoré v odpovediach chýbali, od najbližších, takže prvý zobrazený mesiac je hotový najskôr.
Keď je kalendár plný a deň odletu už je vybraný, potichu sa pripravia aj návraty, ktoré ešte nevidno, aby ďalší mesiac nemusel čakať.
Až potom sa presne overia všetky dni od najlacnejších a pri tých najlacnejších sa skúsi, či Kiwi nezamlčalo ešte nižšiu cenu.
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
OLD_DAYS = 14      # dovtedy sa ukážu bledšie, kým príde čerstvá
WEEK = 7           # toľko dní odletu naraz berie jedna otázka
AT_ONCE = 8        # týždne dvoch mesiacov idú naraz (vlastné meranie: 61 dní za 2 až 4 sekundy)
RETRY = 20         # po toľkých sekundách sa skúsia znova dni, ktoré sa nepodarilo načítať
CHECKS = ("better", "lower")  # druhy otázok, ktoré cenu iba spresňujú: presná cena dňa a druhá kontrola, či nie je niečo lacnejšie
QUIET = CHECKS + ("ahead",)   # čo sa robí potichu, keď už farby sú; ahead sú ceny návratov, ktoré kalendár ešte neukazuje
AHEAD = 61         # na toľko dní po odlete sa pripravia ceny návratov
SOLD = 360         # ďalej dopredu aerolínie letenky zvyčajne nepredávajú
LOWER = 10         # pri toľkých najlacnejších dňoch sa robí druhá kontrola
GIVE_UP = 3        # po toľkých neúspechoch za sebou sa spresňovanie vzdá
RESERVE = kiwi.BURST - 3  # presné overovanie berie iba to, čo by zo zásoby otázok pretieklo, aby farby po výbere dňa, ďalší mesiac aj hľadanie mali z čoho ísť hneď
BACK = 3           # toľko nechajú hľadaniu farby dní návratu. Človek na ne čaká, a prvým letenkám toľko stačí
FORGET = 12        # keď sa kalendár toľko sekúnd nepýta, je zavretý a načítavanie sa zastaví
GAPS = .5          # taká časť dní zvyčajne chýba v odpovedi na celý týždeň
GOT = 3, 2         # koľko dní prinesie koľko otázok na chýbajúce dni, spresní sa počas načítavania
BUSY = 3           # toľko sekúnd od poslednej otázky okna sa počíta, že na farby niekto čaká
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
        self.better = deque()           # čo spresniť, keď už má farbu každý deň: (druh otázky, [deň], známa cena)
        self.ahead, self.prepared = deque(), False  # návraty mimo zobrazených mesiacov a či sa už zisťovalo, ktoré chýbajú
        self.tried, self.missed = set(), 0  # čo sa už spresňovalo a koľkokrát za sebou to nevyšlo
        self.open = False
        self.errors, self.failed, self.error = 0, None, None
        self.asked = self.built = self.left = 0
        self.got = GOT
        self.searched = (None, 0, {})   # čo našli hľadania, prejsť ich všetky pri každej otázke by trvalo

    def start(self):
        for i in range(AT_ONCE):
            threading.Thread(target=self._run, daemon=True, name="calendar-%d" % i).start()

    def view(self, params, first, last, back=None, light=False, open=True):
        """Známe ceny v období, počet dní, ktoré ešte nemajú farbu (left, o koľko sekúnd ju asi budú mať je left_s), počet dní, ktoré sa už iba overujú (better), a počet dní, ktoré sa chystajú dopredu (ahead).

        back je zvolený deň odletu: ceny sú potom za celú cestu podľa dňa návratu. light: vyberajú sa presné dátumy, hneď po výbere sa hľadá, preto treba nechať zásobu otázok.
        open False: kalendár je zavretý, vopred sa načítajú iba celé týždne."""
        first = max(first, (back or date.today()) + timedelta(1))
        key = json.dumps([trip_key(params), params["nights"], params["nights_to"]] + ([back.isoformat()] if back else []))
        wanted = [first + timedelta(i) for i in range((last - first).days + 1)]
        wanted = [d for d in wanted if not params.get("days") or d.weekday() in params["days"]]
        near = max((d for d in wanted if (d.year, d.month) == (wanted[0].year, wanted[0].month)), default=None)
        after = last + timedelta(1)
        after = (after.replace(day=1) + timedelta(31)).replace(day=1) - timedelta(1)
        params = dict(params, back=back.isoformat() if back else None, light=light, near=near, after=after)  # near je posledný deň prvého zobrazeného mesiaca, after posledný deň mesiaca za zobrazenými
        plan, now, limit = (key, tuple(wanted), light), time.time(), _ago(hours=FRESH_HOURS)
        found = {} if back else self._searched(plan, params, first, last, limit)
        with self.lock:
            other = plan != self.plan
            if other:
                self.plan, self.params = plan, params  # iný mesiac nečaká na dni predošlého
                self._forget()
                self.errors, self.failed, self.error, self.got = 0, None, None, GOT
            opened = open and not self.open or now - self.asked > FORGET
            self.open, self.asked = open, now
            if other or opened:
                self.tried, self.missed, self.prepared = set(), 0, False
            days = db.day_prices(key, first.isoformat(), last.isoformat(), limit)
            for dep, price in found.items():
                known = days.get(dep, {"price": None, "exact": 0})
                if price["exact"] > known["exact"] or not known["exact"] and known["price"] is None:
                    days[dep] = price
            missing = [d for d in wanted if d.isoformat() not in days]
            waiting = self._waiting()
            if missing and (other or opened or not waiting and now - self.built > RETRY):  # aj znova to, čo zlyhalo či medzitým zostarlo
                self._add(self._tasks(wanted, set(missing) - waiting, open))
                self.built = now
                if self.tasks:
                    self.errors, self.failed, self.error = 0, None, None
            if back and open and not missing and not self.prepared:
                self.ahead, self.prepared = deque(self._further(key, back, first, last, limit)), True
            checking = [task for p, task in self.doing if p == plan and task[0] in CHECKS]
            better = 0
            if open and not missing and self.missed < GIVE_UP:
                exact, lower = self._checks(wanted, days)
                if not self.better and not checking:
                    self.better.extend(exact or lower)  # najprv presná cena každého dňa, z nej je jasné, ktoré dni sú naozaj najlacnejšie
                better = len(self.better) + len(checking) + (len(lower) if exact or any(task[0] == "better" for task in checking) else 0)
            self.left = left = len(self._waiting())
            ahead = sum(len(task[1]) for task in [*self.ahead, *(task for p, task in self.doing if p == plan and task[0] == "ahead")])
            left_s, error = self._seconds(wanted[-1]) if left else 0, self.error
            self.lock.notify_all()
        for dep, price in (db.day_prices(key, first.isoformat(), last.isoformat(), _ago(days=OLD_DAYS)) if missing else {}).items():
            if dep not in days and price["price"] is not None:
                days[dep] = {"price": price["price"], "exact": 0, "old": 1}
        return {"days": days, "left": left, "left_s": left_s, "better": better, "ahead": ahead, "error": error}

    def busy(self):
        """Či niekto práve čaká na farby. Bez zámku, pýta sa na to spoločná vstupenka."""
        return self.left > 0 and time.time() - self.asked < BUSY

    def _checks(self, wanted, days):
        """Čo ešte spresniť, od najlacnejších dní: presné ceny a druhá kontrola najlacnejších."""
        of = lambda d: days[d.isoformat()]
        priced = sorted((d for d in wanted if of(d)["price"] is not None), key=lambda d: of(d)["price"])
        todo = lambda kind, some: [(kind, [d], of(d)["price"]) for d in some if (kind, d) not in self.tried]
        return todo("better", [d for d in priced if not of(d)["exact"]]), todo("lower", [d for d in priced[:LOWER] if of(d)["exact"] < 2])

    def _started(self):
        """Rozrobené otázky na farby zobrazeného kalendára."""
        return [task for plan, task in self.doing if plan == self.plan and task[0] not in QUIET]

    def _forget(self):
        for queue in (self.tasks, self.ahead, self.better):
            queue.clear()

    def _waiting(self):
        """Dni zobrazeného kalendára, na ktorých farbu sa ešte čaká."""
        return {d for task in [*self.tasks, *self._started()] for d in task[1]}

    def _add(self, tasks):
        """Celé týždne idú prvé, aby bolo rýchlo vidno aspoň niečo. Potom chýbajúce dni od najbližších."""
        self.tasks = deque(sorted([*self.tasks, *tasks], key=lambda task: (len(task[1]) < WEEK, task[1][0])))

    def _too_soon(self, days):
        """Chýbajúce dni ďalšieho mesiaca počkajú na prvý mesiac, ak zásoba otázok nevystačí na oba."""
        near = self.params["near"]
        first = 0 if len(days) >= WEEK or days[0] <= near else sum(task[1][0] <= near for task in self._started())
        return first > 0 and kiwi.gate.spare() < self._reserve(self.params, "quick", days) + 2 * first  # z odpovede zvyčajne vznikne ešte jedna otázka

    def _seconds(self, last):
        """Odhad, o koľko sekúnd bude mať farbu každý deň: zo zásoby hneď, ostatné otázky stálym tempom. Odoslané otázky už zo zásoby ubudli."""
        sizes = [len(task[1]) for task in [*self.tasks, *self._started()]]
        weeks = [n for n in sizes if n >= WEEK]
        missing = GAPS * sum(weeks) + sum(n for n in sizes if n < WEEK)
        questions = max(len(sizes), len(weeks) + missing * self.got[1] / self.got[0])
        return round(max(2, (questions - kiwi.gate.inside - kiwi.gate.spare() + self._reserve(self.params, "quick", [last])) * kiwi.gate.pace))

    @staticmethod
    def _tasks(wanted, missing, open=True):
        """Jedna otázka na každý týždeň, v ktorom niečo chýba. Zavretý kalendár sa pýta iba na úplne prázdne týždne."""
        for i in range(0, len(wanted), WEEK):
            week = wanted[i:i + WEEK]
            days = [d for d in week if d in missing]
            if days and (open or len(days) == len(week)):
                yield "quick", days

    def _further(self, key, back, first, last, limit):
        """Otázky na návraty po odlete, ktoré sú pred zobrazenými dňami alebo za nimi a ešte nemajú cenu."""
        days = [d for d in (back + timedelta(i + 1) for i in range(AHEAD)) if d <= date.today() + timedelta(SOLD)]
        known = db.day_prices(key, days[0].isoformat(), days[-1].isoformat(), limit) if days else {}
        for part in ([d for d in days if d < first], [d for d in days if d > last]):
            for _, some in self._tasks(part, {d for d in part if d.isoformat() not in known}):
                yield "ahead", some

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
            unfinished, whole = db.unfinished_days(s["id"]), (p["nights"], p.get("nights_to", p["nights"])) == (params["nights"], params["nights_to"])
            checked = db.checked_days(s["id"]) if whole else ()  # pri iných dĺžkach pobytu platila druhá kontrola inej cene
            for f in db.get_flights(s["id"]):
                stay = (date.fromisoformat(f["ret"]) - date.fromisoformat(f["dep"])).days
                if (f["source"] == "kiwi" and f["fetched_at"] > limit and first.isoformat() <= f["dep"] <= last.isoformat()
                        and params["nights"] <= stay <= params["nights_to"] and kiwi.usual(f)):
                    exact, old = 0 if f["rough"] or f["dep"] in unfinished else 1 + (f["dep"] in checked), out.get(f["dep"])
                    if old is None or (exact, -f["price"]) > (old["exact"], -old["price"]):
                        out[f["dep"]] = {"price": f["price"], "exact": exact}
        return out

    @staticmethod
    def _reserve(params, kind, days, price=None):
        """Koľko zásoby otázok nechať iným. Celé týždne idú hneď, farbu z nich dostane každý deň.

        Po výbere presných dátumov (light) sa zvyčajne hneď hľadá, preto dopĺňanie chýbajúcich čísel nechá hľadaniu dosť na prvé letenky."""
        if kind in QUIET:  # na ďalší mesiac môže človek každú chvíľu kliknúť, ostatné má dosť času
            return 2 * kiwi.RESERVE if kind == "ahead" and days[0] <= params["after"] else RESERVE
        if params["back"]:
            return 0 if len(days) >= WEEK and (days[0] - date.fromisoformat(params["back"])).days <= 35 else BACK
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
            if not self.tasks and not self.ahead and not self.better:
                return None
            if time.time() - self.asked > FORGET:
                self._forget()
                self.plan = None  # po otvorení kalendára sa pokračuje tam, kde sa skončilo
                return None
            if self.tasks:
                if self._too_soon(self.tasks[0][1]):
                    return None
                task = self.tasks.popleft()
            elif self.open and not self._waiting() and self.ahead:
                task = self.ahead.popleft()
            elif self.open and self.better and not self._waiting() and not any(task[0] == "ahead" for _, task in self.doing):
                task = self.better.popleft()
                self.tried.add((task[0], task[1][0]))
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
        kiwi.how.at_once = kiwi.AT_ONCE if task[0] in QUIET else AT_ONCE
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
                self._done(*task[:2], more, failed)
            self.lock.notify_all()

    def _done(self, kind, days, more, failed):
        if kind == "ahead":
            if failed:
                self.ahead.clear()  # dopredu sa to nepodarilo, ceny sa načítajú, keď ten mesiac niekto otvorí
            elif self.prepared:
                more = [("ahead", some) for kind, some in more if kind == "quick"]
                self.ahead = deque(sorted([*self.ahead, *more], key=lambda task: task[1][0]))  # najbližší mesiac má byť celý skôr, než sa začne ďalší
            return
        if kind in CHECKS:
            self.missed = self.missed + 1 if failed else 0
            if self.missed >= GIVE_UP:
                self.better.clear()  # farby už sú, overovanie sa potichu vzdá
            return
        if len(days) < WEEK and not failed:
            self.got = self.got[0] + len(days) - sum(len(rest) for _, rest in more), self.got[1] + 1
        if self.open:
            self._add(more)
        self.errors = self.errors + 1 if failed else 0
        self.failed = failed or self.failed
        if self.errors >= 4:
            self.tasks.clear()
        if self.failed and not self._waiting():
            self.error = self.failed

    @staticmethod
    def load(key, params, kind, days, price=None):
        """Uloží ceny dní a vráti úlohy pre tie, ktoré Kiwi v odpovedi neprezradilo, lebo ich vytlačili lacnejšie. price je známa cena dňa, druhá kontrola (lower) sa ju snaží podliezť."""
        origins = ",".join(",".join(sorted(places.codes_of(p["kiwi"]))) for p in [params["origin"]] + params.get("nearby", []))
        if len(params.get("nearby", [])) == 0:
            origins = params["origin"]["kiwi"]
        going, first, last, exact = params.get("back"), days[0], days[-1], kind not in ("quick", "ahead")
        some = [] if len(days) > (last - first).days else sorted({d.weekday() for d in days})  # medzi dňami sú medzery
        back = lambda n: (first + timedelta(n)).isoformat()
        if kind == "lower":
            when = (going, first.isoformat(), None) if going else (first.isoformat(), back(params["nights"]), back(params["nights_to"]))
            found = kiwi.fetch_lower(params, origins, *when, price)
            db.save_day_prices(key, {first.isoformat(): min([price] + [f["price"] for f in found])}, exact=2)
            return []
        if going and exact:
            flights = kiwi.fetch_kinds(params, origins, going, first.isoformat(), both=False)
        elif going:
            flights = kiwi._patiently(lambda: kiwi.search(params, origins, going, first.isoformat(), last.isoformat(), **({"ret_fly_days": kiwi.fly_days(some)} if some else {})))
        elif exact:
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
