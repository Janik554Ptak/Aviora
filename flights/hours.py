"""Presné hodiny: či Kiwi skupine nezamlčalo nižšiu cenu.

Na bežnú otázku pre 5 ľudí povedalo 3553 eur, na tie isté dni a presné hodiny odletu 2807 eur. Strop ceny, s ktorým ide druhá kontrola, tu nepomôže.
Na ktoré hodiny sa pýtať, prezradí jeden a dvaja cestujúci: tým Kiwi lacný let ukáže. Väčšie skupiny už nič navyše neprezradili a jednému človeku Kiwi nezamlčalo nič (vlastné meranie).
"""
import math

from flights import kiwi

FINER = .005  # o takú časť musí byť let pre jedného lacnejší, aby sa naň pýtalo pre všetkých
TRIES = 4     # na toľko hodín sa najviac opýta po každej nápovede
EACH = 1.5, 3  # toľko otázok má priemerne jeden deň pre dvoch a pre viacerých (vlastné meranie)


def wanted(params):
    return bool(params.get("hours")) and kiwi.seats(params) > 1 and not kiwi.places_search(params)


def each(params):
    return EACH[kiwi.seats(params) > 2]


def lower(params, origin, dep, ret, ret_to, price):
    """Lety pre celú skupinu lacnejšie než price. S ret_to platí nápoveda pre všetky dĺžky pobytu naraz."""
    people, found, asked = kiwi.seats(params), [], set()
    for few in (1, 2):
        top = math.floor(few * price * (1 - FINER) / people)
        if few >= people or top < 1:
            break
        offers = kiwi.fetch(dict(params, adults=few, children=0, infants=0, child_ages=[]), origin, dep, ret, ret_to, price_to=top)
        tries = 0
        for f in sorted((f for f in offers if kiwi.counts(params, f)), key=lambda f: f["price"]):
            if tries >= TRIES or f["price"] / few * people > price * (1 - FINER):  # cena medzitým mohla klesnúť
                break
            days, when = (f["out_dep"][:10], (f.get("in_dep") or f["out_dep"])[:10]), kiwi.at_hours(f)
            if (days, str(when)) in asked:
                continue
            asked.add((days, str(when)))
            tries += 1
            cheaper = [g for g in kiwi.fetch(params, origin, *days, **when) if kiwi.counts(params, g) and g["price"] < price]
            if cheaper:
                found, price = kiwi.merge(found, cheaper), kiwi.lowest(params, cheaper)
    return found