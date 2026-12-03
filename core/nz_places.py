"""Built-in gazetteer of Aotearoa New Zealand places (approximate centre points).

Used for manual location search, the AI parser and as the geocoding fallback
when no Google Maps key is configured. Opportunities may be at ANY NZ address;
this list only helps people describe where they are.
"""
# name, region, lat, lng, kind
PLACES = [
    ("Auckland", "Auckland", -36.8485, 174.7633, "city"),
    ("Auckland CBD", "Auckland", -36.8485, 174.7633, "suburb"),
    ("Ponsonby", "Auckland", -36.8547, 174.7444, "suburb"),
    ("Mount Albert", "Auckland", -36.8840, 174.7190, "suburb"),
    ("Manukau", "Auckland", -36.9928, 174.8799, "suburb"),
    ("North Shore", "Auckland", -36.8000, 174.7500, "suburb"),
    ("Takapuna", "Auckland", -36.7880, 174.7720, "suburb"),
    ("Henderson", "Auckland", -36.8790, 174.6310, "suburb"),
    ("Wellington", "Wellington", -41.2865, 174.7762, "city"),
    ("Te Aro", "Wellington", -41.2950, 174.7740, "suburb"),
    ("Kelburn", "Wellington", -41.2860, 174.7650, "suburb"),
    ("Newtown", "Wellington", -41.3120, 174.7790, "suburb"),
    ("Karori", "Wellington", -41.2850, 174.7380, "suburb"),
    ("Island Bay", "Wellington", -41.3420, 174.7700, "suburb"),
    ("Miramar", "Wellington", -41.3150, 174.8160, "suburb"),
    ("Johnsonville", "Wellington", -41.2230, 174.8050, "suburb"),
    ("Petone", "Wellington", -41.2270, 174.8710, "suburb"),
    ("Lower Hutt", "Wellington", -41.2092, 174.9080, "city"),
    ("Upper Hutt", "Wellington", -41.1244, 175.0708, "city"),
    ("Porirua", "Wellington", -41.1339, 174.8400, "city"),
    ("Paraparaumu", "Wellington", -40.9147, 175.0083, "city"),
    ("Christchurch", "Canterbury", -43.5321, 172.6362, "city"),
    ("Riccarton", "Canterbury", -43.5300, 172.5950, "suburb"),
    ("Sumner", "Canterbury", -43.5680, 172.7590, "suburb"),
    ("Rolleston", "Canterbury", -43.5960, 172.3830, "city"),
    ("Hamilton", "Waikato", -37.7870, 175.2793, "city"),
    ("Tauranga", "Bay of Plenty", -37.6878, 176.1651, "city"),
    ("Mount Maunganui", "Bay of Plenty", -37.6410, 176.1860, "suburb"),
    ("Rotorua", "Bay of Plenty", -38.1368, 176.2497, "city"),
    ("Dunedin", "Otago", -45.8788, 170.5028, "city"),
    ("Queenstown", "Otago", -45.0312, 168.6626, "city"),
    ("Napier", "Hawke's Bay", -39.4928, 176.9120, "city"),
    ("Hastings", "Hawke's Bay", -39.6381, 176.8492, "city"),
    ("Palmerston North", "Manawatū-Whanganui", -40.3523, 175.6082, "city"),
    ("Whanganui", "Manawatū-Whanganui", -39.9301, 175.0479, "city"),
    ("New Plymouth", "Taranaki", -39.0556, 174.0752, "city"),
    ("Nelson", "Nelson", -41.2706, 173.2840, "city"),
    ("Blenheim", "Marlborough", -41.5134, 173.9612, "city"),
    ("Invercargill", "Southland", -46.4132, 168.3538, "city"),
    ("Whangārei", "Northland", -35.7251, 174.3237, "city"),
    ("Gisborne", "Gisborne", -38.6623, 178.0176, "city"),
    ("Timaru", "Canterbury", -44.3970, 171.2550, "city"),
    ("Masterton", "Wellington", -40.9597, 175.6575, "city"),
]

CITIES = sorted({p[0] for p in PLACES if p[4] == "city"})
REGIONS = sorted({p[1] for p in PLACES})

ALIASES = {"whangarei": "Whangārei", "akl": "Auckland", "wgtn": "Wellington", "welly": "Wellington",
           "chch": "Christchurch", "the hutt": "Lower Hutt", "hutt": "Lower Hutt", "mt maunganui": "Mount Maunganui",
           "palmy": "Palmerston North", "cbd": "Wellington"}


def _norm(s):
    return (s or "").strip().lower().replace("ā", "a").replace("ū", "u")


def lookup(name):
    """Return {'name','region','lat','lng'} for a known place, or None."""
    n = _norm(name)
    if not n:
        return None
    n = _norm(ALIASES.get(n, n))
    for p in PLACES:
        if _norm(p[0]) == n:
            return {"name": p[0], "region": p[1], "lat": p[2], "lng": p[3]}
    return None


def find_in_text(text):
    """Find the most specific known place mentioned in free text (longest name wins)."""
    t = " " + _norm(text) + " "
    best = None
    for alias, target in ALIASES.items():
        if f" {alias} " in t and (best is None or len(alias) > len(best[0])):
            best = (alias, target)
    for p in PLACES:
        n = _norm(p[0])
        if f" {n} " in t.replace(",", " ").replace(".", " ") and (best is None or len(n) > len(best[0])):
            best = (n, p[0])
    return lookup(best[1]) if best else None


def nearest(lat, lng):
    from .geo import haversine_km

    return min(PLACES, key=lambda p: haversine_km(lat, lng, p[2], p[3]))[0]
