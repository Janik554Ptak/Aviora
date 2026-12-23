"""Našepkávač miest: krajiny, mestá s viacerými letiskami a jednotlivé letiská."""
import unicodedata

import airportsdata

# Skyscanner kód je overený otvorením stránky. None = použije sa letisko z najlepšieho letu.
METROS = [
    # názov, názov pre Kiwi, krajina, kód Skyscannera, letiská
    ("Tokio", "Tokyo", "JP", "tyoa", "HND NRT"),
    ("Osaka", "Osaka", "JP", "osaa", "KIX ITM UKB"),
    ("Londýn", "London", "GB", "lond", "LHR LGW STN LTN LCY SEN"),
    ("Paríž", "Paris", "FR", "pari", "CDG ORY BVA"),
    ("New York", "New York", "US", "nyca", "JFK EWR LGA"),
    ("Miláno", "Milan", "IT", "mila", "MXP LIN BGY"),
    ("Rím", "Rome", "IT", "rome", "FCO CIA"),
    ("Soul", "Seoul", "KR", "sela", "ICN GMP"),
    ("Bangkok", "Bangkok", "TH", "bkkt", "BKK DMK"),
    ("Istanbul", "Istanbul", "TR", None, "IST SAW"),
    ("Peking", "Beijing", "CN", None, "PEK PKX"),
    ("Šanghaj", "Shanghai", "CN", None, "PVG SHA"),
    ("Dubaj", "Dubai", "AE", None, "DXB DWC"),
    ("Brusel", "Brussels", "BE", None, "BRU CRL"),
    ("Štokholm", "Stockholm", "SE", None, "ARN NYO BMA"),
    ("Oslo", "Oslo", "NO", None, "OSL TRF"),
    ("Varšava", "Warsaw", "PL", None, "WAW WMI"),
    ("Chicago", "Chicago", "US", None, "ORD MDW"),
    ("Washington", "Washington", "US", None, "IAD DCA BWI"),
    ("Toronto", "Toronto", "CA", None, "YYZ YTZ"),
    ("Buenos Aires", "Buenos Aires", "AR", None, "EZE AEP"),
    ("São Paulo", "Sao Paulo", "BR", None, "GRU CGH VCP"),
    ("Rio de Janeiro", "Rio de Janeiro", "BR", None, "GIG SDU"),
    ("Jakarta", "Jakarta", "ID", None, "CGK HLP"),
    ("Kuala Lumpur", "Kuala Lumpur", "MY", None, "KUL SZB"),
    ("Tchaj-pej", "Taipei", "TW", None, "TPE TSA"),
]

# Slovenské názvy miest, ktoré sa líšia od anglických.
CITY_SK = {
    "VIE": "Viedeň", "PRG": "Praha", "BUD": "Budapešť", "KSC": "Košice", "TAT": "Poprad", "KRK": "Krakov",
    "KTW": "Katovice", "MUC": "Mníchov", "FRA": "Frankfurt", "BER": "Berlín", "HAM": "Hamburg", "CGN": "Kolín",
    "ZRH": "Zürich", "GVA": "Ženeva", "CPH": "Kodaň", "ATH": "Atény", "SKG": "Solún", "LIS": "Lisabon",
    "VCE": "Benátky", "NAP": "Neapol", "FLR": "Florencia", "BLQ": "Bologna", "OTP": "Bukurešť", "SOF": "Sofia",
    "BEG": "Belehrad", "ZAG": "Záhreb", "LJU": "Ľubľana", "SPU": "Split", "DBV": "Dubrovník", "KEF": "Reykjavík",
    "HEL": "Helsinki", "CAI": "Káhira", "TLV": "Tel Aviv", "DEL": "Dillí", "BOM": "Bombaj", "SIN": "Singapur",
    "HKG": "Hongkong", "SGN": "Hočiminovo Mesto", "HAN": "Hanoj", "DPS": "Bali (Denpasar)", "KTM": "Káthmandu",
    "MLE": "Malé (Maldivy)", "CMB": "Kolombo", "HAV": "Havana", "MEX": "Mexiko", "LAX": "Los Angeles",
    "SFO": "San Francisco", "CPT": "Kapské Mesto", "ZNZ": "Zanzibar", "LCA": "Larnaka", "PFO": "Pafos",
    "KBP": "Kyjev", "RIX": "Riga", "TLL": "Tallinn", "VNO": "Vilnius", "GDN": "Gdansk", "WRO": "Vroclav",
    "BRQ": "Brno", "OKA": "Okinawa", "CTS": "Sapporo", "FUK": "Fukuoka", "NGO": "Nagoja", "PMI": "Malorka",
    "AUH": "Abú Zabí", "DOH": "Dauha", "TFS": "Tenerife juh", "TFN": "Tenerife sever", "LPA": "Gran Canaria",
}
BIG = set("BTS VIE BUD PRG KSC MAD BCN AGP ALC VLC SVQ PMI IBZ OPO DUB EDI MAN AMS MUC FRA BER DUS HAM ZRH GVA CPH HEL ATH "
          "HER RHO CFU SKG LIS FCO VCE NAP CTA PMO LCA AYT DOH AUH TLV CAI HRG RMF SSH TUN CMN RAK NBO JNB CPT ADD DEL BOM MLE "
          "CMB SIN HKG SGN HAN DPS MNL CTS FUK NGO OKA PUS SYD MEL BNE PER AKL LAX SFO SEA LAS MIA BOS DFW ATL DEN YVR YUL CUN "
          "MEX HAV PUJ BOG LIM SCL KEF KTM TBS EVN MLA TFS LPA FNC".split())

COUNTRIES = {
    "SK": "Slovensko", "CZ": "Česko", "AT": "Rakúsko", "HU": "Maďarsko", "PL": "Poľsko", "UA": "Ukrajina", "DE": "Nemecko",
    "CH": "Švajčiarsko", "SI": "Slovinsko", "HR": "Chorvátsko", "RS": "Srbsko", "BA": "Bosna a Hercegovina", "ME": "Čierna Hora",
    "MK": "Severné Macedónsko", "AL": "Albánsko", "XK": "Kosovo", "GR": "Grécko", "BG": "Bulharsko", "RO": "Rumunsko", "MD": "Moldavsko",
    "TR": "Turecko", "CY": "Cyprus", "MT": "Malta", "IT": "Taliansko", "FR": "Francúzsko", "ES": "Španielsko", "PT": "Portugalsko",
    "GB": "Spojené kráľovstvo", "IE": "Írsko", "BE": "Belgicko", "NL": "Holandsko", "LU": "Luxembursko", "DK": "Dánsko", "NO": "Nórsko",
    "SE": "Švédsko", "FI": "Fínsko", "IS": "Island", "EE": "Estónsko", "LV": "Lotyšsko", "LT": "Litva", "GE": "Gruzínsko", "AM": "Arménsko",
    "AZ": "Azerbajdžan", "KZ": "Kazachstan", "UZ": "Uzbekistan", "KG": "Kirgizsko", "TJ": "Tadžikistan", "MN": "Mongolsko",
    "IL": "Izrael", "JO": "Jordánsko", "LB": "Libanon", "SA": "Saudská Arábia", "AE": "Spojené arabské emiráty", "QA": "Katar",
    "BH": "Bahrajn", "KW": "Kuvajt", "OM": "Omán", "EG": "Egypt", "TN": "Tunisko", "MA": "Maroko", "DZ": "Alžírsko", "SN": "Senegal",
    "CV": "Kapverdy", "GH": "Ghana", "NG": "Nigéria", "ET": "Etiópia", "KE": "Keňa", "TZ": "Tanzánia", "UG": "Uganda", "RW": "Rwanda",
    "ZM": "Zambia", "ZW": "Zimbabwe", "BW": "Botswana", "NA": "Namíbia", "ZA": "Južná Afrika", "MG": "Madagaskar", "MU": "Maurícius",
    "SC": "Seychely", "RE": "Réunion", "IN": "India", "NP": "Nepál", "LK": "Srí Lanka", "MV": "Maldivy", "BD": "Bangladéš", "PK": "Pakistan",
    "TH": "Thajsko", "VN": "Vietnam", "KH": "Kambodža", "LA": "Laos", "MM": "Mjanmarsko", "MY": "Malajzia", "SG": "Singapur", "ID": "Indonézia",
    "PH": "Filipíny", "BN": "Brunej", "CN": "Čína", "HK": "Hongkong", "MO": "Macao", "TW": "Taiwan", "KR": "Južná Kórea", "JP": "Japonsko",
    "AU": "Austrália", "NZ": "Nový Zéland", "FJ": "Fidži", "PF": "Francúzska Polynézia", "US": "Spojené štáty (USA)", "CA": "Kanada",
    "MX": "Mexiko", "CU": "Kuba", "DO": "Dominikánska republika", "JM": "Jamajka", "BS": "Bahamy", "BB": "Barbados", "PR": "Portoriko",
    "GT": "Guatemala", "BZ": "Belize", "HN": "Honduras", "SV": "Salvádor", "NI": "Nikaragua", "CR": "Kostarika", "PA": "Panama",
    "CO": "Kolumbia", "VE": "Venezuela", "EC": "Ekvádor", "PE": "Peru", "BO": "Bolívia", "BR": "Brazília", "PY": "Paraguaj", "UY": "Uruguaj",
    "AR": "Argentína", "CL": "Čile", "GL": "Grónsko", "FO": "Faerské ostrovy",
}


def plain(text):
    text = unicodedata.normalize("NFKD", text.lower())
    return "".join(c for c in text if not unicodedata.combining(c)).strip()


def _build():
    entries, metro_of = [], {}
    for code, name in COUNTRIES.items():
        entries.append(({"type": "country", "label": name, "detail": "krajina, všetky letiská", "kiwi": code, "sky": None},
                        [plain(name)], 0))
    for name, english, country, sky, codes in METROS:
        codes = codes.split()
        metro_of.update({c: (name, sky) for c in codes})
        entries.append(({"type": "city", "label": name, "detail": "%s, všetky letiská (%s)" % (COUNTRIES.get(country, country), ", ".join(codes)),
                         "kiwi": english, "sky": sky}, [plain(name), plain(english)], 0))
    for code, a in airportsdata.load("IATA").items():
        if not a["city"] or not a["name"]:
            continue
        city = CITY_SK.get(code) or (metro_of[code][0] if code in metro_of else a["city"])
        known = code in BIG or code in CITY_SK or code in metro_of
        entries.append(({"type": "airport", "label": "%s (%s)" % (city, code),
                         "detail": "%s, %s" % (a["name"], COUNTRIES.get(a["country"], a["country"])), "kiwi": code, "sky": code.lower()},
                        [plain(city), plain(a["city"]), plain(a["name"]), code.lower()], 1 if known else 3))
    return entries, metro_of


ENTRIES, METRO_OF = _build()


def find(query, limit=8):
    q = plain(query)
    if len(q) < 2:
        return []
    hits = []
    for place, names, weight in ENTRIES:
        if len(q) == 3 and place["type"] == "airport" and names[-1] == q:
            score = -1 if weight == 1 else 1.6  # presný kód, malé letiská až za známymi mestami
        elif q in names:
            score = weight
        elif any(n.startswith(q) for n in names):
            score = weight + 0.5
        elif len(q) >= 3 and any((" " + q) in n for n in names):
            score = weight + 1.5
        else:
            continue
        hits.append((score, len(place["label"]), place["label"], place))
    hits.sort(key=lambda h: h[:3])
    return [h[3] for h in hits[:limit]]


def same_city(a, b):
    """Či dve letiská patria k rovnakému mestu. Pri neznámom letisku sa rozdiel nepredpokladá."""
    return not a or not b or a == b or (a in METRO_OF and METRO_OF[a] == METRO_OF.get(b))


def sky_code(place, airport):
    """Kód pre adresu Skyscannera. Pri krajine sa berie mesto letiska z najlepšieho letu."""
    if place.get("sky"):
        return place["sky"]
    if not airport:
        return None
    metro = METRO_OF.get(airport)
    return metro[1] if metro and metro[1] else airport.lower()
