"""Vyhľadávač miest: krajiny, oblasti, mestá s viacerými letiskami a jednotlivé letiská.

Letiská sú v airports.json (len tie s pravidelnými letmi). Názvy a počty cestujúcich sú z Wikidata,
zoznam letísk z OurAirports, oboje sú voľne použiteľné údaje. Kam sa z letiska lieta (reach.json), je z Eurostatu za rok 2024. Poradie v našepkávači určuje zhoda s textom,
veľkosť letiska a pri odlete aj blízkosť k človeku.

Mená krajín a miest v ďalších jazykoch sú v names.json (Unicode CLDR a Wikidata). Hľadať sa dá vždy aj po slovensky a po anglicky.
"""
import json
import math
import os
import re
import unicodedata
from collections import Counter
from difflib import SequenceMatcher

from languages import texts
from places.country_names import COUNTRIES, COUNTRIES_EN

# Skyscanner kód mesta je overený otvorením stránky. None = použije sa letisko konkrétneho letu.
METROS = [
    # názov, názov pre Kiwi, krajina, kód Skyscannera, letiská s krátkym menom
    ("Tokio", "Tokyo", "JP", "tyoa", "HND Haneda, NRT Narita"),
    ("Osaka", "Osaka", "JP", "osaa", "KIX Kansai, ITM Itami, UKB Kobe"),
    ("Londýn", "London", "GB", "lond", "LHR Heathrow, LGW Gatwick, STN Stansted, LTN Luton, LCY City, SEN Southend"),
    ("Paríž", "Paris", "FR", "pari", "CDG Charles de Gaulle, ORY Orly, BVA Beauvais"),
    ("New York", "New York", "US", "nyca", "JFK Kennedy, EWR Newark, LGA LaGuardia"),
    ("Miláno", "Milan", "IT", "mila", "MXP Malpensa, LIN Linate, BGY Bergamo"),
    ("Rím", "Rome", "IT", "rome", "FCO Fiumicino, CIA Ciampino"),
    ("Soul", "Seoul", "KR", "sela", "ICN Incheon, GMP Gimpo"),
    ("Bangkok", "Bangkok", "TH", "bkkt", "BKK Suvarnabhumi, DMK Don Mueang"),
    ("Istanbul", "Istanbul", "TR", None, "IST, SAW Sabiha Gökçen"),
    ("Peking", "Beijing", "CN", None, "PEK Capital, PKX Daxing"),
    ("Šanghaj", "Shanghai", "CN", None, "PVG Pudong, SHA Hongqiao"),
    ("Dubaj", "Dubai", "AE", None, "DXB, DWC Al Maktoum"),
    ("Brusel", "Brussels", "BE", None, "BRU Zaventem, CRL Charleroi"),
    ("Štokholm", "Stockholm", "SE", None, "ARN Arlanda, NYO Skavsta, BMA Bromma"),
    ("Oslo", "Oslo", "NO", None, "OSL Gardermoen, TRF Torp"),
    ("Varšava", "Warsaw", "PL", None, "WAW Chopin, WMI Modlin"),
    ("Chicago", "Chicago", "US", None, "ORD O'Hare, MDW Midway"),
    ("Washington", "Washington", "US", None, "IAD Dulles, DCA Reagan, BWI Baltimore"),
    ("Toronto", "Toronto", "CA", None, "YYZ Pearson, YTZ Billy Bishop"),
    ("Buenos Aires", "Buenos Aires", "AR", None, "EZE Ezeiza, AEP Aeroparque"),
    ("São Paulo", "Sao Paulo", "BR", None, "GRU Guarulhos, CGH Congonhas, VCP Viracopos"),
    ("Rio de Janeiro", "Rio de Janeiro", "BR", None, "GIG Galeão, SDU Santos Dumont"),
    ("Jakarta", "Jakarta", "ID", None, "CGK Soekarno-Hatta, HLP Halim"),
    ("Kuala Lumpur", "Kuala Lumpur", "MY", None, "KUL, SZB Subang"),
    ("Tchaj-pej", "Taipei", "TW", None, "TPE Taoyuan, TSA Songshan"),
    ("Moskva", "Moscow", "RU", None, "SVO Šeremeťjevo, DME Domodedovo, VKO Vnukovo, ZIA Žukovskij"),
]
REGIONS = [
    # názov, anglický názov (rozumie mu aj Kiwi, kde nie je hviezdička), krajina, letiská
    ("Kréta", "Crete", "GR", "HER CHQ JSH"),
    ("Sicília", "Sicily", "IT", "CTA PMO TPS CIY"),
    ("Sardínia", "Sardinia", "IT", "CAG OLB AHO"),
    ("Korzika", "Corsica*", "FR", "AJA BIA FSC CLY"),
    ("Kanárske ostrovy", "Canary Islands", "ES", "TFS TFN LPA ACE FUE SPC"),
    ("Tenerife", "Tenerife*", "ES", "TFS TFN"),
    ("Baleáry", "Balearic Islands*", "ES", "PMI IBZ MAH"),
    ("Andalúzia", "Andalusia*", "ES", "AGP SVQ GRX XRY LEI"),
    ("Toskánsko", "Tuscany*", "IT", "PSA FLR"),
    ("Apúlia", "Apulia*", "IT", "BRI BDS"),
    ("Dalmácia", "Dalmatia*", "HR", "SPU ZAD DBV"),
    ("Azory", "Azores*", "PT", "PDL TER HOR"),
    ("Anglicko", "England*", "GB", "LHR LGW STN LTN LCY SEN MAN BHX BRS LPL NCL LBA EMA"),
    ("Škótsko", "Scotland*", "GB", "EDI GLA PIK ABZ INV"),
    ("Havaj", "Hawaii*", "US", "HNL OGG KOA LIH"),
    ("Florida", "Florida*", "US", "MIA FLL MCO TPA PBI RSW JAX"),
    ("Kalifornia", "California*", "US", "LAX SFO SAN SJC OAK SMF BUR SNA ONT LGB"),
]

# Názvy, ktoré sa v slovenčine alebo v bežnej reči líšia od údajov z Wikidata.
CITY_SK = {
    "FRA": "Frankfurt", "CGN": "Kolín nad Rýnom", "SKG": "Solún", "KEF": "Reykjavík", "DEL": "Dillí", "DPS": "Bali Denpasar",
    "MLE": "Maldivy Malé", "OKA": "Okinawa", "CTS": "Sapporo", "PMI": "Malorka", "TFS": "Tenerife juh", "TFN": "Tenerife sever",
    "LPA": "Gran Canaria", "ACE": "Lanzarote", "FUE": "Fuerteventura", "FNC": "Madeira Funchal", "ZNZ": "Zanzibar", "DFW": "Dallas",
    "GOI": "Goa", "GOX": "Goa Mopa", "NCE": "Nice", "GDN": "Gdansk", "WRO": "Vroclav", "KLU": "Klagenfurt", "HRG": "Hurghada", "RMF": "Marsa Alam",
    "SSH": "Šarm aš-Šajch", "CFU": "Korfu", "RHO": "Rodos", "KGS": "Kos", "HER": "Kréta Heraklion", "CHQ": "Kréta Chania", "USM": "Ko Samui",
    "HKT": "Phuket", "KBV": "Krabi", "PQC": "Phu Quoc", "MRU": "Maurícius", "SEZ": "Seychely Mahé", "PUJ": "Punta Cana", "MLA": "Malta",
    "XCR": "Paríž Vatry", "IBR": "Ibaraki", "HHN": "Frankfurt Hahn", "NRN": "Weeze",
}
CITY_EN = {
    "FRA": "Frankfurt", "KEF": "Reykjavik", "DEL": "Delhi", "DPS": "Bali Denpasar", "MLE": "Maldives Malé", "OKA": "Okinawa", "CTS": "Sapporo",
    "PMI": "Mallorca", "TFS": "Tenerife South", "TFN": "Tenerife North", "LPA": "Gran Canaria", "ACE": "Lanzarote", "FUE": "Fuerteventura",
    "FNC": "Madeira Funchal", "ZNZ": "Zanzibar", "DFW": "Dallas", "GOI": "Goa", "GOX": "Goa Mopa", "KRK": "Krakow", "KLU": "Klagenfurt",
    "HRG": "Hurghada", "RMF": "Marsa Alam", "SSH": "Sharm El Sheikh", "CFU": "Corfu", "RHO": "Rhodes", "KGS": "Kos", "HER": "Crete Heraklion",
    "CHQ": "Crete Chania", "USM": "Koh Samui", "HKT": "Phuket", "KBV": "Krabi", "PQC": "Phu Quoc", "MRU": "Mauritius", "SEZ": "Seychelles Mahé",
    "PUJ": "Punta Cana", "MLA": "Malta", "XCR": "Paris Vatry", "IBR": "Ibaraki", "HHN": "Frankfurt Hahn", "NRN": "Weeze",
}
for _code, _sk, _en in (  # Wikidata tu uvádza iné mesto alebo oblasť, než ľudia hľadajú
        ("OAK", "Oakland", ""), ("NLU", "Mexiko Felipe Ángeles", "Mexico City Felipe Ángeles"), ("CEB", "Cebu", ""), ("COV", "Adana", ""), ("CWB", "Curitiba", ""),
        ("MRV", "Minerálne Vody", "Mineralnye Vody"), ("PBH", "Paro", ""), ("BGW", "Bagdad", "Baghdad"), ("SXM", "Sint Maarten", ""), ("SNN", "Shannon", ""),
        ("UBP", "Ubon Ratchathani", ""), ("KMQ", "Kanazawa", ""), ("SBW", "Sibu", ""), ("TSR", "Temešvár", "Timisoara"), ("BWN", "Bandar Seri Begawan", ""),
        ("SLL", "Salalah", ""), ("ANU", "Antigua", ""), ("HLD", "Hailar", ""), ("IXZ", "Port Blair", ""), ("PHF", "Newport News", ""), ("RDM", "Redmond", ""),
        ("IPC", "Veľkonočný ostrov", "Easter Island"), ("EVE", "Harstad Narvik", ""), ("ROR", "Palau", ""), ("FSC", "Figari", ""), ("CRK", "Manila Clark", ""),
        ("SPX", "Káhira Sphinx", "Cairo Sphinx"), ("RAK", "Marrákeš", "Marrakesh"), ("LIH", "Kauai", ""), ("ECN", "Severný Cyprus Ercan", "Northern Cyprus Ercan"),
        ("BDA", "Bermudy", "Bermuda"), ("SFB", "Orlando Sanford", ""), ("DAL", "Dallas Love Field", ""), ("HOU", "Houston Hobby", ""), ("BBU", "Bukurešť Băneasa", "Bucharest Băneasa"),
        ("PIK", "Glasgow Prestwick", ""), ("BHD", "Belfast City", ""), ("CTU", "Čcheng-tu Shuangliu", "Chengdu Shuangliu"), ("WIL", "Nairobi Wilson", ""), ("HLA", "Johannesburg Lanseria", "")):
    CITY_SK[_code], CITY_EN[_code] = _sk, _en or _sk

ALIASES = {  # ďalšie zaužívané mená: kód krajiny, anglický názov mesta alebo kód letiska
    "US": "usa, amerika, america, spojene staty americke, united states of america", "GB": "uk, velka britania, great britain, britania",
    "CZ": "ceska republika, czech republic, cechy", "NL": "nizozemsko, holland", "AE": "emiraty, uae, sae, emirates", "KR": "korea, juzna korea",
    "TR": "turkiye", "MM": "barma, burma", "CV": "kapverdske ostrovy", "FO": "faroe", "London": "lon", "New York": "nyc, ny", "Tokyo": "tyo",
    "Paris": "par", "Milan": "mil", "Rome": "rom, roma", "Osaka": "osa", "Seoul": "sel", "Stockholm": "sto", "Washington": "was", "Chicago": "chi",
    "Beijing": "bjs", "Istanbul": "carihrad, konstantinopol", "BTS": "blava", "VIE": "schwechat", "RAK": "marakes", "PMI": "mallorca, palma",
    "HRG": "egypt hurgada, hurgada", "SGN": "saigon", "CGN": "koln, cologne",
}
HOME = {"SK": 1.0, "AT": .5, "CZ": .5, "HU": .4, "PL": .3}  # pri odlete sa uprednostnia letiská v okolí
ANYWHERE = (  # „Kamkoľvek“: text s názvom, názov pre Kiwi, iné mená
    ("p_anywhere", "anywhere", "kamkolvek, anywhere, hocikam, hockam, vsade, svet, everywhere, world"),
    ("p_europe", "Europe", "kamkolvek v europe, anywhere in europe, europa, europe"),
)
EUROPE = set("AL AT BA BE BG CH CY CZ DE DK EE ES FI FO FR GB GI GR HR HU IE IS IT LT LU LV MD ME MK MT NL NO PL PT RO RS SE SI SK XK".split())
CLOSE = 500  # odlet do toľkých kilometrov od človeka sa ešte porovnáva s letiskami v jeho okolí
WORLD = 8e6  # „Kamkoľvek“ prejde krajiny s aspoň toľkými cestujúcimi za rok
COUNTRY_SIZE = 7.6  # krajina je v poradí ako letisko so 40 miliónmi cestujúcich
ENGLISH = {}  # letisko -> (anglický názov mesta, názov aj s letiskom), podľa nich sa hľadajú zastávky
_ISOLATE = {"ł": "l", "ø": "o", "đ": "d", "ð": "d", "þ": "th", "æ": "ae", "œ": "oe", "ß": "ss", "ı": "i", "’": "'"}


def plain(text):
    """Malé písmená bez diakritiky a s jednoduchými medzerami, napr. „Kuala-Lumpur“ aj „kuala lumpur“."""
    text = "".join(_ISOLATE.get(c, c) for c in unicodedata.normalize("NFKD", text.lower()) if not unicodedata.combining(c))
    return re.sub(r"[\s\-–,/()]+", " ", text).strip()


def _names(*texts):
    return [n for n in dict.fromkeys(plain(t) for t in texts if t) if n]


class Entry:
    """Miesto a to, podľa čoho sa hľadá: main sú názvy, alias iné jazyky a skratky, other názov letiska."""
    def __init__(self, place, main, alias, other, size, country, codes):
        self.place, self.other = place, other
        self.main = _names(*main)
        self.alias = [a for a in alias if a not in self.main]
        self.size, self.country, self.codes = size, country, codes
        self.accented = [n.lower() for n in main if n]


def _build(lang):
    """Všetky miesta s menami v jazyku lang."""
    words = texts.load(lang)
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "names.json"), encoding="utf-8") as f:
        names = json.load(f).get(lang, {"countries": {}, "cities": {}})
    land = lambda code: COUNTRIES.get(code, code) if lang == "sk" else names["countries"].get(code) or COUNTRIES_EN.get(code, code)
    local = lambda sk, en: sk if lang == "sk" else names["cities"].get(en, en)

    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "airports.json"), encoding="utf-8") as f:
        rows = {r[0]: r for r in json.load(f)}
    entries, metro_of, short = [], {}, {}
    size = lambda codes: math.log10(sum(rows[c][8] for c in codes if c in rows) or 1000)
    alias = lambda key: [a.strip() for a in ALIASES.get(key, "").split(",")]

    for key, kiwi, other in ANYWHERE:
        entries.append(Entry({"type": "anywhere", "kiwi": kiwi, "sky": None, "label": words[key], "detail": words[key + "_sub"]},
                             [words[key]], _names(*other.split(",")), [], COUNTRY_SIZE + .1, None, frozenset()))
    for code, name in COUNTRIES.items():
        english = COUNTRIES_EN[code]
        codes = frozenset(r[0] for r in rows.values() if r[1] == code)
        entries.append(Entry({"type": "country", "kiwi": code, "sky": None, "label": land(code), "detail": words["p_country"]},
                             [land(code), name, english], _names(*alias(code)), [], COUNTRY_SIZE if len(codes) > 2 else size(codes) - .2, code, codes))
    for name, english, country, codes in REGIONS:
        codes = [c for c in codes.split() if c in rows]
        kiwi = ",".join(codes) if english.endswith("*") else english
        english = english.rstrip("*")
        entries.append(Entry({"type": "region", "kiwi": kiwi, "sky": None, "label": local(name, english), "detail": "%s, %s (%s)" % (land(country), words["p_all"], ", ".join(codes))},
                             [local(name, english), name, english], [], [], size(codes) + .3, country, frozenset(codes)))
    for name, english, country, sky, parts in METROS:
        codes = []
        for part in parts.split(", "):
            code, _, nick = part.partition(" ")
            codes.append(code)
            metro_of[code], short[code] = (name, sky, english), nick
        entries.append(Entry({"type": "city", "kiwi": english, "sky": sky, "label": local(name, english), "detail": "%s, %s (%s)" % (land(country), words["p_all"], ", ".join(codes))},
                             [local(name, english), name, english], _names(*alias(english), *(rows[codes[0]][9] if codes[0] in rows else [])), [], size(codes) + .3, country, frozenset(codes)))
    for code, country, sk, en, airport_sk, airport_en, lat, lon, pax, other in rows.values():
        metro = metro_of.get(code)
        city, english = (metro[0], metro[2]) if metro else (CITY_SK.get(code, sk), CITY_EN.get(code, en))
        nick = " " + short[code] if short.get(code) and short[code] != city else ""
        ENGLISH[code] = (english, english + nick)
        entries.append(Entry({"type": "airport", "kiwi": code, "sky": code.lower(), "label": "%s%s (%s)" % (local(city, english), nick, code),
                              "detail": "%s, %s" % (lang == "sk" and airport_sk or airport_en, land(country))},
                             [local(city, english) + nick, city + nick, english + nick, sk, en], _names(*other, *alias(code), city + " " + code, english + " " + code), _names(airport_sk, airport_en, nick), math.log10(pax), country, frozenset([code])))
    return entries, metro_of, {code: (r[6], r[7], r[8]) for code, r in rows.items()}


def use(lang):
    """Prepne mená miest do iného jazyka."""
    global LANG, ENTRIES, METRO_OF, WHERE, BY_KEY
    if lang != LANG:
        LANG, (ENTRIES, METRO_OF, WHERE) = lang, _build(lang)
        BY_KEY = {(e.place["type"], e.place["kiwi"]): e for e in ENTRIES}


LANG = None
use("sk")


def known(place):
    """Úplný záznam miesta podľa typu a kódu, alebo None."""
    key = (place.get("type"), place.get("kiwi")) if isinstance(place, dict) else (None, None)
    entry = BY_KEY.get(key) if all(isinstance(k, str) for k in key) else None
    return entry.place if entry else None


def codes_of(kiwi):
    """Letiská miesta podľa jeho kódu pre Kiwi."""
    return next((BY_KEY[(kind, kiwi)].codes for kind in ("airport", "city", "region", "country") if (kind, kiwi) in BY_KEY), frozenset())


def listed(names):
    """Viac miest do jednej otázky pre Kiwi: letiská miest a oblastí, krajina ostáva pod svojím kódom, dlhý zoznam jej letísk Kiwi odmietne."""
    return ",".join(k if ("country", k) in BY_KEY else ",".join(sorted(codes_of(k))) for k in names)


def overlap(a, b):
    """Či je jedno miesto celé v druhom (Tokio a Tokio Haneda). Let vnútri krajiny je v poriadku."""
    a, b = BY_KEY[(a["type"], a["kiwi"])], BY_KEY[(b["type"], b["kiwi"])]
    if a is b:
        return True
    if not a.codes or not b.codes:  # Kamkoľvek
        return False
    return "country" not in (a.place["type"], b.place["type"]) and (a.codes <= b.codes or b.codes <= a.codes)


def _match(entry, q, typed):
    """Sila zhody, alebo None. Zhoda na začiatku názvu je viac než slovo uprostred či názov letiska."""
    if q in entry.main:
        score = 3.5
    elif q in entry.alias:
        score = 3
    elif len(q) == 3 and entry.place["type"] == "airport" and entry.place["kiwi"].lower() == q:
        score = 2.6
    elif any(n.startswith(q) for n in entry.main):
        score = 2
    elif len(q) >= 3 and (any((" " + q) in n for n in entry.main) or any(n.startswith(q) for n in entry.alias)):
        score = 1
    elif len(q) >= 3 and any(n.startswith(q) or (" " + q) in n for n in entry.other):
        score = 0
    else:
        return None
    # „koš“ s dĺžňom alebo mäkčeňom musí sedieť presne, preto Košice predbehnú ostrov Kos.
    if typed != q and any(n.startswith(typed) for n in entry.accented):
        score += 2
    return score


def _closeness(entry, you):
    """0 až 1, čím bližšie k človeku. Kým sa jeho miesto nevie, uprednostní sa okolie Slovenska."""
    if not you:
        return HOME.get(entry.country, 0)
    where = [WHERE[c] for c in entry.codes if c in WHERE] if entry.place["type"] in ("airport", "city") else []
    return max([0] + [1 - _far(you, w) / 600 for w in where])


def find(query, origin=False, limit=8, you=None):
    """Miesta zoradené podľa toho, čo človek najskôr myslel. weak = iba vzdialená zhoda alebo preklep. you: približné miesto človeka."""
    q, typed = plain(query), " ".join(query.lower().split())
    if not q:  # prázdne pole „Kam“ ponúkne hľadanie bez cieľa
        return [] if origin else [dict(e.place, weak=True, child=False) for e in ENTRIES if e.place["type"] == "anywhere"]
    entries = [e for e in ENTRIES if not (origin and e.place["type"] == "anywhere")]
    hits = []
    for e in entries:
        score = _match(e, q, typed)
        if score is not None:
            hits.append((score + e.size + _closeness(e, you) * (2.5 if origin else 1), score, e))
    if not hits and len(q) >= 4:  # preklep, napríklad „barcelna“
        for e in entries:
            ratio = max(SequenceMatcher(None, q, n).ratio() if abs(len(n) - len(q)) < 4 and n[0] == q[0] else 0 for n in e.main + e.alias)
            if ratio >= .75:
                hits.append((ratio * 10 + e.size, 0, e))
    hits.sort(key=lambda h: (-h[0], h[2].place["label"]))
    out, seen = [], set()
    for _, score, e in hits:
        if len(out) >= limit:
            break
        group = [e]
        if e.place["type"] in ("city", "region") and len(e.codes) < 7:  # letiská mesta idú hneď pod ním
            group += sorted((x for x in ENTRIES if x.place["type"] == "airport" and x.codes <= e.codes), key=lambda x: -x.size)
        for x in group:
            key = (x.place["type"], x.place["kiwi"])
            if key not in seen:
                seen.add(key)
                out.append(dict(x.place, weak=score < 1, child=x is not e))
    return out[:limit]


def _far(a, b):
    """Vzdialenosť dvoch miest v kilometroch."""
    x = math.radians((a[1] - b[1] + 180) % 360 - 180) * math.cos(math.radians((a[0] + b[0]) / 2))
    return 6371 * math.hypot(x, math.radians(a[0] - b[0]))


def distance(a, b):
    """Kilometre vzdušnou čiarou medzi dvoma bodmi (šírka, dĺžka)."""
    return _far(a, b)


def airport(code):
    """Poloha letiska a názvy, podľa ktorých sa hľadajú zastávky. Neznáme letisko: None."""
    if code not in WHERE:
        return None
    city, name = ENGLISH[code]
    return {"code": code, "city": city, "name": name, "at": list(WHERE[code][:2])}


def main_airport(kiwi):
    """Najväčšie letisko miesta."""
    return max((c for c in codes_of(kiwi) if c in WHERE), key=lambda c: WHERE[c][2], default=None)


def _load_reach():
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "reach.json"), encoding="utf-8") as f:
        return {code: frozenset(to.split()) for code, to in json.load(f).items()}


REACH = _load_reach()  # letisko -> kam sa z neho lieta priamo
OFTEN = [code for code, _ in Counter(c for to in REACH.values() for c in sorted(to)).most_common()]  # najčastejšie ciele
REPORTED = set("AT BE BG CH CY DE DK EE GR ES FI FR HR HU IE IS IT LT LU LV MT NL NO PL PT RO RS SE SI SK TR".split())  # inde sú známe len trasy do týchto krajín, počet miest by klamal
AROUND_KM, FADE, AT_HOME = 300, 150, 30  # ako ďaleko sa hľadá, ako rýchlo klesá cena vzdialenosti a letisko, ktoré sa neskryje nikdy


def goes_to(code):
    """Miesta, kam sa z letiska lieta. Kde ich nepoznáme, odhadnú sa z počtu cestujúcich: Viedeň má 33 miliónov a asi 140 miest."""
    guess = max(1, round(4.6 * (WHERE[code][2] / 1e6) ** .95 + 3))
    return REACH[code] if len(REACH.get(code, ())) >= guess / 3 else frozenset(OFTEN[:guess])


def around(here, skip=(), limit=5, km=AROUND_KM):
    """Letiská v okolí bodu, najužitočnejšie prvé.

    Najprv sa vezmú všetky do km. Potom sa vyberá po jednom to, ktoré k už vybraným pridá najviac miest, kam sa dá letieť priamo. Miesto má tým menšiu váhu, čím je letisko ďalej,
    preto sa blízke malé letisko nestratí a dve rovnaké vedľa seba sa neponúknu."""
    far = {code: _far(here, w[:2]) for code, w in WHERE.items() if code not in skip}
    left = {code: (goes_to(code), math.exp(-d / FADE)) for code, d in far.items() if d <= km}
    out, best = [], {}
    while left and len(out) < limit:
        gain = {code: sum(max(0, near - best.get(c, 0)) for c in to) for code, (to, near) in left.items()}
        code = max(gain, key=lambda c: (gain[c], -far[c]))
        if gain[code] < .5 and out:
            break
        to, near = left.pop(code)
        best.update({c: max(near, best.get(c, 0)) for c in to})
        out.append(code)
    home = min((c for c in far if far[c] <= AT_HOME), key=far.get, default=None)
    if home and home not in out:
        out = out[:limit - 1] + [home]
    count = lambda code: len(REACH[code]) if code in REACH and BY_KEY[("airport", code)].country in REPORTED else None
    return [dict(BY_KEY[("airport", code)].place, km=round(far[code]), reach=count(code)) for code in out]


def near_you(you, skip=(), limit=5):
    """Letiská v okolí človeka. Kde do 300 km nie je nič, hľadá sa ďalej. Vzdialenosť je iba približná, preto sa zaokrúhli na desiatky."""
    found = []
    for km in (AROUND_KM, 600, 1500):
        found = around(you, skip, limit, km)
        if any(len(goes_to(p["kiwi"])) >= 5 for p in found):  # jediné letisko s dvomi linkami nestačí
            break
    return [dict(p, km=max(10, round(p["km"], -1)), you=True) for p in found]


def nearby(place, you=None):
    """Ďalšie letiská na porovnanie. Kto letí odniekiaľ z okolia, dostane letiská v okolí seba, inak v okolí miesta odletu."""
    codes = BY_KEY[(place["type"], place["kiwi"])].codes
    here = next((WHERE[c] for c in sorted(codes) if c in WHERE), None)
    if place["type"] not in ("airport", "city") or here is None:
        return []
    return near_you(you, codes) if you and _far(you, here) <= CLOSE else around(here, codes)


def spot(place):
    """Poloha a veľkosť najväčšieho letiska miesta."""
    known_codes = [c for c in BY_KEY[(place["type"], place["kiwi"])].codes if c in WHERE]
    return WHERE[max(known_codes, key=lambda c: WHERE[c][2])] if known_codes else None


def countries(dest, origin):
    """Krajiny, ktoré prejde hľadanie „Kamkoľvek“, od najbližšej. Krajina odletu sa vynechá."""
    home, here, out = BY_KEY[(origin["type"], origin["kiwi"])].country, spot(origin), []
    for e in ENTRIES:
        if e.place["type"] != "country" or e.country == home or not spot(e.place):
            continue
        if e.country in EUROPE or dest["kiwi"] != "Europe" and sum(WHERE[c][2] for c in e.codes) >= WORLD:
            lat, lon, _ = spot(e.place)
            across = math.cos(math.radians(lat - here[0])) - math.cos(math.radians(lat)) * math.cos(math.radians(here[0])) * (1 - math.cos(math.radians(lon - here[1])))
            out.append((-across, e.country))
    return [code for _, code in sorted(out)]


def of_airport(code):
    """Miesto na nové hľadanie podľa letiska: mesto s viacerými letiskami alebo samotné letisko. Pri neznámom None."""
    entry = BY_KEY.get(("city", METRO_OF[code][2])) if code in METRO_OF else BY_KEY.get(("airport", code))
    land = BY_KEY.get(("country", entry.country)) if entry else None
    return entry and dict(entry.place, country=land.place["label"] if land else "")


def arrives_later(origin, dest):
    """1, ak sa pri lete na východ zvyčajne pristáva až na druhý deň, inak 0."""
    a, b = spot(origin), spot(dest)
    return int(bool(a and b) and 45 < (b[1] - a[1] + 360) % 360 < 200)


def same_city(a, b):
    """Či dve letiská patria k rovnakému mestu. Pri neznámom letisku sa rozdiel nepredpokladá."""
    return not a or not b or a == b or (a in METRO_OF and METRO_OF[a] == METRO_OF.get(b))


def sky_code(place, airport):
    """Kód pre adresu Skyscannera. Pri krajine a oblasti sa berie mesto letiska z konkrétneho letu."""
    if place.get("sky"):
        return place["sky"]
    if not airport:
        return None
    metro = METRO_OF.get(airport)
    return metro[1] if metro and metro[1] else airport.lower()
