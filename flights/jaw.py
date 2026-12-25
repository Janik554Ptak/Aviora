"""Rozbitý let: tam do jedného mesta a späť z iného, alebo návrat na iné letisko, než z ktorého sa odletelo. Je to stále jeden nákup na jeden odkaz.

Kiwi dostane v jednej otázke všetky miesta odletu a všetky mestá v cieli. Ktoré s ktorým má spojiť, sa mu povedať nedá, preto sa z odpovede vyberie iba to, čo sedí.
Medzi rozbitými letmi môžu byť aj bežné, keď je ich plná odpoveď, pokračuje sa od ceny, ktorou skončila.
Bežné ceny sa takto nehľadajú, tie už sú. Pri „iba keď ušetrí“ sa pýta rovno na lety lacnejšie než ten najlacnejší bežný.
"""
import math

from flights import kiwi
from places import places

MODES = ("", "save", "any")  # save: iba keď ušetrí, any: človek sa chce vrátiť z iného mesta, aj keby to bolo drahšie
MOST = 2                # toľko ďalších miest na cestu späť sa dá pridať
ASKS = 8                # toľko otázok smie najviac stáť jeden deň odletu
LEAST, SHARE = 10, .02  # o toľko eur a takú časť ceny musí byť rozbitý let lacnejší, inak cestovanie navyše nestojí za to
PAGES = 4               # toľko odpovedí po sebe sa najviac prezrie, kým sa rozbitý let nájde
PAIRS = 4               # toľko rôznych dvojíc miest ostane z jedného dňa odletu
EACH = {"save": 1.6, "any": 2.4}  # toľko otázok stojí priemerne jeden deň odletu (vlastné meranie)
WIDE = ("country", "region")  # v krajine a oblasti sa dá priletieť do jedného mesta a odletieť z druhého


def homes(params):
    return [params["origin"]] + params.get("nearby", [])


def goals(params):
    return [params["dest"]] + params.get("back_from", [])


def elsewhere(params):
    """Či sa dá späť letieť z iného mesta."""
    return len(goals(params)) > 1 or params["dest"]["type"] in WIDE


def possible(params):
    """Či je čo rozbiť: aspoň dve miesta odletu alebo dve mestá v cieli."""
    return elsewhere(params) or len(homes(params)) > 1 or params["origin"]["type"] in WIDE


def wanted(params):
    return bool(params.get("jaw")) and not params.get("oneway") and not kiwi.places_search(params) and possible(params)


def each(params):
    return EACH.get(params["jaw"], 0)


def _codes(chosen):
    return frozenset().union(*(places.codes_of(p["kiwi"]) for p in chosen))


def _text(chosen):
    return places.listed(p["kiwi"] for p in chosen)


def fits(params, f):
    """Či je to rozbitý let, aký človek chce: z jeho miest odletu a späť na ne, a do cieľa vedie aspoň jedna z oboch ciest."""
    home, goal, target = _codes(homes(params)), _codes(goals(params)), _codes([params["dest"]])
    if not f.get("in_from") or not (f["out_from"] in home and f["in_to"] in home and f["out_to"] in goal and f["in_from"] in goal and (f["out_to"] in target or f["in_from"] in target)):
        return False
    if kiwi.usual(f) or params["jaw"] == "any" and places.same_city(f["out_to"], f["in_from"]):
        return False
    return not (kiwi.kinds(params) == "via" and kiwi.is_direct(f))


def pair(f):
    """Dvojica miest, podľa ktorej sa rozbité lety jedného dňa líšia."""
    city = lambda code: places.METRO_OF.get(code, (code,))[0]
    return tuple(city(f[k]) for k in ("out_from", "out_to", "in_from", "in_to"))


def route(f):
    return "|".join(pair(f))


def _under(ask, right, top):
    """Najlacnejšie vyhovujúce lety do ceny top. Všetko ostatné, čo sa pri tom našlo, ide do druhého zoznamu. Tretí údaj: Kiwi neposlalo vôbec nič."""
    price, others = None, []
    for _ in range(PAGES):
        answer = ask(**dict({"price_to": top} if top is not None else {}, **({"price_from": price} if price else {})))
        found = [f for f in answer if right(f) and (top is None or f["price"] <= top)]
        others += [f for f in answer if f not in found]
        if found or not answer or not kiwi.full(answer):
            return found, others, not answer and price is None
        last = int(max(f["price"] for f in answer))
        price = last if price is None or last > price else price + 1
        if top is not None and price > top:
            break
    return [], others, False


def _lowest(params, start, goal, dep, ret, ret_to, right, top=None):
    """Lety, ktoré vyhovujú funkcii right, najlacnejšie prvé. Kiwi lacnejší let niekedy prizná, až keď cena dostane strop, preto sa pýta, kým pod ním niečo je."""
    found, others, blank, asked = [], [], False, []

    def ask(**more):
        if len(asked) >= ASKS:
            return []
        asked.append(more)
        return kiwi._patiently(lambda: kiwi.search(params, start, dep, ret, ret_to, dest=goal, **more))
    for _ in range(kiwi.LOWER):
        if top is not None and top < 1:
            break
        new, rest, nothing = _under(ask, right, top)
        others, blank = others + rest, blank or nothing and top is None
        if not new:
            break
        found, top = kiwi.merge(found, new), math.ceil(min(f["price"] for f in new)) - 1
    return found, others, blank


def find(params, dep, ret, ret_to, whole):
    """Rozbité lety jedného dňa odletu, z každej dvojice miest najlacnejší. S ret_to platí otázka pre všetky dĺžky pobytu naraz. whole: najnižšia cena bežného letu v ten deň.

    Vráti (rozbité lety, bežné lety lacnejšie než whole, či Kiwi neposlalo nič, hoci cena nemala strop)."""
    top = math.floor(whole - max(LEAST, SHARE * whole)) if params["jaw"] == "save" and whole else None
    found, others, blank = _lowest(params, _text(homes(params)), _text(goals(params)), dep, ret, ret_to, lambda f: fits(params, f), top)
    best = {}
    for f in found:  # sú zoradené od najlacnejšieho
        best.setdefault(pair(f), f)
    target = _codes([params["dest"]])
    return list(best.values())[:PAIRS], [f for f in others if whole and f["price"] < whole and kiwi.counts(params, f) and f["out_to"] in target], blank


# ---------- jeden uložený rozbitý let ----------
def again(params, saved, dep, ret):
    """Lety medzi tými istými mestami a v tie isté dni ako uložený let, najlacnejšie prvé."""
    names = lambda *codes: places.listed(sorted({(places.of_airport(c) or {"kiwi": c})["kiwi"] for c in codes}))
    right = lambda f: bool(f.get("in_from")) and pair(f) == pair(saved) and not (kiwi.kinds(params) == "via" and kiwi.is_direct(f))
    return _lowest(params, names(saved["out_from"], saved["in_to"]), names(saved["out_to"], saved["in_from"]), dep, ret, None, right)[0]
