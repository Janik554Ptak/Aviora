"""Rozdelenie skupiny: či niekoľko menších skupín v tie isté dni nepoletí lacnejšie než všetci jedným letom.

Aerolínia predá skupine všetky miesta za cenu toho najdrahšieho. Keď sú za nižšiu cenu už len tri miesta, päťčlenná skupina ich neuvidí, trojica áno.
Kombinácií je veľa (8 ľudí sa dá rozdeliť 21 spôsobmi), cena však závisí iba od toho, koľko ľudí letí spolu. Zistí sa preto, čo lacné letí pre jedného a pre dvoch, a najlacnejšia kombinácia sa z toho dopočíta.
Najprv sa predpokladá, že lacný let dostanú aj ostatní, a Kiwi to potvrdí alebo vyvráti otázkou na presné hodiny. Takto sa pýta len na to, čo by naozaj ušetrilo.

Začína sa celou skupinou. Kiwi jej totiž lacný let občas zamlčí, hoci ho predáva: na bežnú otázku pre 5 ľudí povedalo 3553 eur, na presné hodiny 2807 eur.
Jednému človeku zas niektoré aerolínie nepredajú cenu, ktorú má už dvojica, preto nestačí pýtať sa iba na jedného.

Časti skupiny nikdy nesedia v tom istom lietadle: po kúpe prvej by druhá mohla zdražieť a úspora by nebola istá.
"""
import logging
import math
import threading
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import date, datetime, timedelta

from database import db
from flights import kiwi
from places import places

HOURS = (0, 2, 3, 24)  # o koľko hodín sa môžu odlety líšiť, tam aj späť. 0: skupina sa nedelí, 24: stačí ten istý deň
MOST = 8               # väčšia skupina sa nedelí, otázok by bolo priveľa
LEAST, SHARE = 10, .02  # každá ďalšia časť musí ušetriť aspoň toľko eur a takú časť ceny, inak za dva nákupy nestojí
TOP = 5                # toľko najlacnejších dní sa skúsi po každom hľadaní
MORE = 5               # a najviac toľko ďalších, v ktorých jeden človek letí najlacnejšie
PARTS = 8              # na toľko častí sa rozdelí celé obdobie, keď sa hľadajú ďalšie dni
FINER = .005           # o takú časť musí byť let pre všetkých lacnejší, aby sa overoval
TRIES = 14             # toľko otázok na presné hodiny sa najviac minie na jeden deň
EACH = 4               # toľko otázok stojí priemerne jeden deň (vlastné meranie)
AT_ONCE = 3            # toľko dní sa skúša naraz


def people(params):
    """Koľko ľudí potrebuje sedadlo. Dieťa do 2 rokov letí na kolenách, ostatné deti stoja na Kiwi takmer toľko čo dospelý."""
    return params["adults"] + params["children"]


def wanted(params):
    return bool(params.get("split")) and params["adults"] > 1 and not kiwi.places_search(params)


def questions(days):
    """Odhad, koľko otázok bude stáť delenie po hľadaní s toľkými dňami odletu."""
    return EACH * min(days, TOP + MORE) + (2 * min(PARTS, -(-days // kiwi.WEEK)) if days > TOP else 0)


def compose(params, sizes):
    """Kto letí v ktorej časti. V každej je dospelý a nie viac detí do 2 rokov než dospelých. None: toľko dospelých skupina nemá."""
    spare, parts = params["adults"] - len(sizes), [dict(adults=1, children=size - 1, infants=0) for size in sizes]
    if spare < 0:
        return None
    for _ in range(spare):  # ďalší dospelý ide tam, kde je najviac detí
        most = max(parts, key=lambda p: p["children"])
        most["adults"], most["children"] = most["adults"] + 1, most["children"] - 1
    for _ in range(params["infants"]):
        most = max(parts, key=lambda p: p["adults"] - p["infants"])
        most["infants"] += 1
    ages = list(params.get("child_ages") or [8] * params["children"])
    for p in parts:
        p["child_ages"], ages = ages[:p["children"]], ages[p["children"]:]
    return parts


def _key(f):
    return tuple(f.get(k) for k in db.FLIGHT_KEY)


def _who(part):
    return part["adults"], part["children"], part["infants"]


def _hour(at):
    return datetime.fromisoformat(at).timestamp() / 3600


class Day:
    """Jeden termín z jedného miesta odletu. solve() vráti najlacnejšie rozdelenie, alebo None. V better je let pre celú skupinu, ak sa našiel lacnejší."""

    def __init__(self, params, dep, ret, origin, lowest):
        self.params, self.dep, self.ret, self.origin = params, dep, ret, origin
        self.people, self.hours = people(params), params["split"]
        self.all = {k: params[k] for k in ("adults", "children", "infants")}
        self.whole, self.better = lowest, None  # najnižšia cena pre všetkých spolu
        self.flights = {}               # let -> jeho údaje
        self.prices = {}                # let -> {počet ľudí: cena na osobu}
        self.offers = {}                # (let, zloženie) -> let s cenou a odkazom presne pre také zloženie
        self.gone = {}                  # let -> počty ľudí, ktorým sa nepredáva
        self.asked = 0

    @property
    def step(self):
        return max(LEAST, SHARE * self.whole)

    def ask(self, who, **more):
        """Lety pre také zloženie skupiny. Vráti, či ich Kiwi vymenovalo všetky."""
        self.asked += 1
        answer = kiwi._patiently(lambda: kiwi.search(dict(self.params, **who), self.origin, self.dep, self.ret, **more))
        size = who["adults"] + who["children"]
        for f in answer:
            if not kiwi.counts(self.params, f):
                continue
            key, each = _key(f), f["price"] / size
            self.flights.setdefault(key, dict(f, out=_hour(f["out_dep"]), back=_hour(f["in_dep"]) if f.get("in_dep") else 0, rides=set(f.get("rides") or [])))
            old = self.offers.get((key, _who(who)))
            if old is None or f["price"] < old["price"]:
                self.offers[key, _who(who)] = f
            known = self.prices.setdefault(key, {})
            known[size] = min(each, known.get(size, each))
            if size == self.people and f["price"] < self.whole:
                self.whole, self.better = f["price"], f
        return len(answer) < kiwi.FULL

    def each(self, key, size):
        """Cena na osobu, keď spolu letí toľko ľudí. None: toľkým sa nepredáva.

        Čo Kiwi ešte nepovedalo, sa odhadne tou najnižšou cenou, aká je možná: toľko, čo platí menšia skupina, a nie viac než väčšia."""
        prices = self.prices[key]
        if size in prices:
            return prices[size]
        if any(n == size or 1 < n < size for n in self.gone.get(key, ())):
            return None
        return min(max((p for n, p in prices.items() if n < size), default=math.inf), min((p for n, p in prices.items() if n > size), default=math.inf))

    def best(self):
        """Najlacnejšia možnosť podľa známych a odhadnutých cien: (cena, časti), časť je (počet ľudí, let). Každá ďalšia časť musí ušetriť aspoň step.

        Prejde každú kombináciu, no opustí ju, len čo je jasné, že lacnejšia než doteraz najlepšia byť nemôže."""
        offers = {n: sorted((each, key) for key in self.prices if (each := self.each(key, n)) is not None) for n in range(1, self.people + 1)}
        low, found, step = min((o[0][0] for o in offers.values() if o), default=math.inf), [self.whole, None], self.step

        def fits(key, others):
            a = self.flights[key]
            return all(key[4:] == other[4:] and abs(a["out"] - b["out"]) <= self.hours and abs(a["back"] - b["back"]) <= self.hours and not self.together(key, other)
                       for other in others for b in [self.flights[other]])

        def go(left, parts, cost):
            if not left:
                who = compose(self.params, [size for size, _ in parts])
                if who:
                    cost = sum(self.offers[key, _who(w)]["price"] if (key, _who(w)) in self.offers else size * self.each(key, size) for (size, key), w in zip(parts, who))
                    if cost + step * (len(parts) - 1) < found[0]:
                        found[:] = [cost + step * (len(parts) - 1), (cost, parts)]
                return
            for size in range(min(left, parts[-1][0] if parts else self.people), 0, -1):  # časti idú od najväčšej, inak by sa každá kombinácia skúšala viackrát
                rest = left - size
                for each, key in offers[size]:
                    if cost + size * each + rest * low + step * (len(parts) + (rest > 0)) >= found[0]:
                        break
                    if size == self.people and self.people not in self.prices[key] and size * each > self.whole * (1 - FINER):
                        break
                    if fits(key, [k for _, k in parts]):
                        go(rest, parts + [(size, key)], cost + size * each)
        go(self.people, [], 0)
        return found[1]

    def together(self, a, b):
        """Či sa obe časti stretnú v niektorom lietadle."""
        one, two = self.flights[a]["rides"], self.flights[b]["rides"]
        return bool(one & two) or a[:2] == b[:2] or a[2:4] == b[2:4] and a[2] is not None

    def exact(self, key, who):
        """Predá sa ten istý let presne takej skupine? Otázka na hodinu odletu tam aj späť, na ňu Kiwi nič nezamlčí."""
        size, more = who["adults"] + who["children"], {}
        for name, at in (("dtime", key[0]), ("ret_dtime", key[2])):
            if at:
                hour = int(at[11:13])
                more.update({name + "_from": hour}, **({name + "_to": hour + 1} if hour < 23 else {}))  # hodinu 24 Kiwi nepozná
        complete = self.ask(dict(who), **more)
        same = lambda k: all((a or "")[:13] == (b or "")[:13] for a, b in ((k[0], key[0]), (k[2], key[2])))
        for k in self.prices:  # povedalo zároveň o všetkých letoch tej hodiny
            if (k == key or complete and same(k)) and (k, _who(who)) not in self.offers:
                self.gone.setdefault(k, set()).add(size)

    def unsure(self, best):
        """Na čo sa ešte treba opýtať, aby možnosť platila: (let, zloženie skupiny). None: všetko už Kiwi potvrdilo."""
        for (size, key), who in zip(best[1], compose(self.params, [size for size, _ in best[1]])):
            if (key, _who(who)) in self.offers:
                continue
            if size == self.people or self.people in self.prices[key] or self.people in self.gone.get(key, ()):
                least = max((n for n in self.prices[key] if n < size), default=size)
                half = (least + size + 1) // 2  # najväčšia skupina, ktorej sa let ešte predá, sa hľadá polením
                return key, who if size == self.people or size in self.prices[key] or half == size else dict(adults=half, children=0, infants=0)
            return key, self.all  # najprv, či ten istý let nedostanú všetci
        return None

    def solve(self):
        few = [n for n in (1, 2) if n < self.people]
        for n in few:
            self.ask(dict(adults=n, children=0, infants=0), price_to=math.floor(n * self.whole * (1 - FINER) / self.people))
        if not self.prices:
            return None
        self.ask(self.all)
        low = min(p for known in self.prices.values() for p in known.values())
        for n in few:  # k lacnému letu sa hodí aj drahší v tom istom čase, ak spolu ešte ušetria
            top = self.whole - self.step - (self.people - n) * low
            if top > n * self.whole / self.people:
                self.ask(dict(adults=n, children=0, infants=0), price_to=math.floor(top), price_from=math.floor(n * self.whole * (1 - FINER) / self.people))
        for _ in range(TRIES):
            best = self.best()
            if best is None:
                return None
            ask = self.unsure(best)
            if ask is None:
                return self.view(best) if len(best[1]) > 1 else None
            self.exact(*ask)
        return None

    def view(self, best):
        out = []
        for (_, key), who in zip(best[1], compose(self.params, [size for size, _ in best[1]])):
            f = self.offers[key, _who(who)]
            out.append(dict(who, price=f["price"], flight={k: f.get(k) for k in ("price",) + db.FLIGHT_COLS}))
        return best[0], out


# ---------- ktoré dni sa skúsia ----------
def lows(search_id, params):
    """Najnižšia presná cena každého termínu: (odlet, návrat, miesto odletu) -> cena."""
    out = {}
    for f in db.get_flights(search_id):
        key = (f["dep"], f["ret"], f["origin"])
        if f["source"] == "kiwi" and not f["rough"] and f["dep"] > db.today() and kiwi.counts(params, f):
            out[key] = min(f["price"], out.get(key, f["price"]))
    return out


def cheapest(params, prices):
    """Najlacnejšie dni odletu, z každého jeden termín. Pri presných dátumoch každé miesto odletu."""
    order = sorted(prices, key=lambda key: (prices[key], key))
    if params.get("exact"):
        return order
    first = {}
    for key in order:
        first.setdefault(key[0], key)
    return list(first.values())[:TOP]


def others(params, prices, taken, each):
    """Ďalšie dni, v ktorých by skupina mohla letieť lacnejšie než v piaty najlacnejší deň.

    Stačí sa opýtať na jedného a na dvoch, vždy na celý týždeň naraz: kde neletia dosť lacno ani oni, tam sa skúšať netreba. each vykoná otázky, naraz aj po sebe."""
    days = sorted({date.fromisoformat(key[0]) for key in prices})
    if len({key[0] for key in taken}) >= len(days):
        return []
    limit, count = max(prices[key] for key in taken), (days[-1] - days[0]).days + 1
    origins = ",".join(",".join(sorted(places.codes_of(p["kiwi"]))) for p in [params["origin"]] + params.get("nearby", []))
    size = max(kiwi.WEEK, -(-count // PARTS))
    parts = [(a, min(a + timedelta(size - 1), days[-1])) for a in (days[0] + timedelta(i) for i in range(0, count, size)) if any(a <= d < a + timedelta(size) for d in days)]
    parts, found = [(n, a, b) for a, b in parts for n in (1, 2) if n < people(params)], {}
    ask = lambda n, a, b: kiwi._patiently(lambda: kiwi.quick(dict(params, adults=n, children=0, infants=0), origins, a, b, price_to=math.floor(n * limit / people(params))))
    for (n, _, _), answer in zip(parts, each(lambda part: ask(*part), parts)):
        for f in kiwi.with_days(params, [f for f in answer if kiwi.counts(params, f)]):
            key, least = (f["dep"], f["ret"], f["origin"]), f["price"] / n * people(params)
            if key in prices and least + max(LEAST, SHARE * prices[key]) < prices[key] and least < found.get(f["dep"], (math.inf,))[0]:
                found[f["dep"]] = (least, key)
    done = {key[0] for key in taken}
    return [key for _, key in sorted(v for d, v in found.items() if d not in done)][:MORE]


# ---------- práca na pozadí ----------
active = set()  # (hľadanie, termín), ktoré si človek vyžiadal tlačidlom a práve sa skúšajú


def try_day(search_id, params, key, lowest, reserve, stopped):
    """Skúsi rozdeliť skupinu v jednom termíne a výsledok uloží. Vráti chybu, ak sa to nepodarilo."""
    kiwi.how.reserve, kiwi.how.later, kiwi.how.stopped = reserve, True, stopped
    day = Day(params, *key, lowest)
    try:
        best = day.solve()
    except kiwi.KiwiError as e:
        db.save_split(search_id, key, "error")
        return e
    except kiwi.Stopped:
        return None  # termín ostáva na pokračovanie
    if day.better:  # let pre celú skupinu, ktorý Kiwi predtým zamlčalo
        db.save_lower(search_id, key[0], key[2], [dict(day.better, dep=key[0], ret=key[1])])
    db.save_split(search_id, key, "ok" if best else "none", day.whole, *(best or (None, None)))
    return None


def after_search(search_id, params, between):
    """Po hľadaní: najprv najlacnejšie dni, potom dni, v ktorých by rozdelenie mohlo ušetriť ešte viac. between sa volá medzi otázkami."""
    alive = lambda: db.get_status(search_id) == "running"
    prices, failed = lows(search_id, params), 0
    if not prices:
        return
    pool = ThreadPoolExecutor(AT_ONCE)

    def work():
        nonlocal failed
        waiting, running = [k for k in db.waiting_splits(search_id) if k in prices], set()
        while (waiting or running) and alive() and failed < 3:
            between()
            while waiting and len(running) < AT_ONCE:
                key = waiting.pop(0)
                running.add(pool.submit(try_day, search_id, params, key, prices[key], kiwi.RESERVE, lambda: not alive()))
            finished, running = wait(running, timeout=.5, return_when=FIRST_COMPLETED)
            for f in finished:
                failed = failed + 1 if f.result() else 0

    def ask(question, parts):
        def quietly(part):
            kiwi.how.reserve, kiwi.how.later, kiwi.how.stopped = kiwi.RESERVE, True, lambda: not alive()
            try:
                return question(part)
            except (kiwi.KiwiError, kiwi.Stopped):
                return []  # ďalšie dni sú iba navyše, najlacnejšie sa už skúsili
        return pool.map(quietly, parts)
    try:
        first = cheapest(params, prices)
        db.add_splits(search_id, first)
        work()
        if alive() and not failed and not params.get("exact"):
            db.add_splits(search_id, others(params, prices, first, ask))
            work()
        if alive():
            db.drop_splits(search_id, "pending")  # keď Kiwi prestalo odpovedať
    finally:
        pool.shutdown(wait=False, cancel_futures=True)


def now(search_id, params, key):
    """Tlačidlo pri jednom termíne. Vráti False, keď sa už skúša alebo termín presnú cenu nemá."""
    lowest = lows(search_id, params).get(key)
    if lowest is None or (search_id, key) in active:
        return False
    active.add((search_id, key))

    def run():
        try:
            try_day(search_id, params, key, lowest, 0, lambda: db.get_status(search_id) is None)
        except Exception:
            logging.exception("Skupinu sa nepodarilo rozdeliť")
            db.save_split(search_id, key, "error")
        finally:
            active.discard((search_id, key))
    threading.Thread(target=run, daemon=True, name="split").start()
    return True
