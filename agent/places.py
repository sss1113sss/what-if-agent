"""Coordinates for map scenes. A script can also give any place directly: Name@lat,lon"""
import re

PLACES = {
    # Central Asia
    "samarkand": (39.654, 66.975), "bukhara": (39.775, 64.428), "tashkent": (41.311, 69.279),
    "otrar": (42.852, 68.303), "khiva": (41.378, 60.364), "urgench": (42.333, 59.150),
    "merv": (37.662, 62.193), "herat": (34.352, 62.204), "balkh": (36.758, 66.898),
    "kabul": (34.555, 69.207), "andijan": (40.783, 72.344), "fergana": (40.386, 71.786),
    "kokand": (40.529, 70.943), "kashgar": (39.470, 75.990), "turpan": (42.951, 89.189),
    "hami": (42.818, 93.515), "almaty": (43.238, 76.889), "shahrisabz": (39.057, 66.834),
    "termez": (37.224, 67.278), "nishapur": (36.213, 58.796), "mashhad": (36.297, 59.606),
    "karakorum": (47.200, 102.817), "sarai": (47.000, 47.000),
    # China
    "beijing": (39.904, 116.407), "nanjing": (32.060, 118.797), "xian": (34.341, 108.940),
    "jiayuguan": (39.802, 98.290), "dunhuang": (40.142, 94.662), "lanzhou": (36.061, 103.834),
    "suzhou": (31.299, 120.585), "guangzhou": (23.129, 113.264), "kaifeng": (34.797, 114.308),
    # South Asia
    "delhi": (28.614, 77.209), "agra": (27.177, 78.008), "panipat": (29.391, 76.968),
    "lahore": (31.520, 74.359), "multan": (30.157, 71.524), "calicut": (11.259, 75.780),
    # Middle East and Caucasus
    "baghdad": (33.315, 44.366), "damascus": (33.513, 36.292), "aleppo": (36.202, 37.134),
    "tabriz": (38.080, 46.292), "isfahan": (32.654, 51.668), "shiraz": (29.592, 52.584),
    "tehran": (35.689, 51.389), "hormuz": (27.097, 56.452), "tbilisi": (41.716, 44.783),
    "mecca": (21.389, 39.858), "cairo": (30.044, 31.236), "jerusalem": (31.768, 35.214),
    # Anatolia and Europe
    "ankara": (39.933, 32.860), "constantinople": (41.008, 28.978), "istanbul": (41.008, 28.978),
    "bursa": (40.188, 29.061), "vienna": (48.208, 16.374), "buda": (47.498, 19.040),
    "budapest": (47.498, 19.040), "legnica": (51.207, 16.155), "krakow": (50.065, 19.945),
    "kyiv": (50.450, 30.523), "kiev": (50.450, 30.523), "moscow": (55.756, 37.617),
    "venice": (45.441, 12.316), "genoa": (44.405, 8.946), "rome": (41.903, 12.496),
    "paris": (48.857, 2.352), "london": (51.507, -0.128), "brussels": (50.850, 4.352),
    "waterloo": (50.714, 4.399), "berlin": (52.520, 13.405), "madrid": (40.417, -3.704),
    "seville": (37.389, -5.984), "lisbon": (38.722, -9.139), "athens": (37.984, 23.728),
    "alexandria": (31.200, 29.919), "elba": (42.777, 10.245), "saint helena": (-15.965, -5.708),
    # Elsewhere
    "malindi": (-3.219, 40.117), "mogadishu": (2.047, 45.318), "malacca": (2.196, 102.250),
}


def split_marks(text):
    """'Delhi, Old Fort@42.1,68.3, Herat' -> ['Delhi', 'Old Fort@42.1,68.3', 'Herat']:
    a comma inside coordinates is not a separator."""
    out = []
    for part in (text or "").split(","):
        part = part.strip()
        if not part:
            continue
        if out and "@" in out[-1] and "," not in out[-1].split("@", 1)[1] and re.fullmatch(r"-?\d+(\.\d+)?", part):
            out[-1] += "," + part
        else:
            out.append(part)
    return out


def lookup(token):
    """'Otrar' or 'Old Fort@42.1,68.3' -> (name, lat, lon)."""
    token = token.strip()
    if "@" in token:
        name, coords = token.split("@", 1)
        nums = re.findall(r"-?\d+(?:\.\d+)?", coords)
        if len(nums) != 2:
            raise ValueError(f"Неверные координаты в «{token}». Напишите так: Name@широта,долгота")
        lat, lon = float(nums[0]), float(nums[1])
        return name.strip(), lat, lon
    key = token.lower().replace("’", "'").strip()
    if key not in PLACES:
        raise KeyError(f"Нет координат для «{token}». Напишите так: {token}@широта,долгота")
    lat, lon = PLACES[key]
    return token, lat, lon
