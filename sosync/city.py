"""Neerpur: the fictional, flood-prone city every scenario takes place in.

The city is fixed (so the map, wards and landmarks are the same in every run). It is a 48 x 30 grid of
100 m cells around the Neeru river and the Periya Eri lake. Anything here is made up; no real place,
person or phone number is used.

Locations people give in messages come in three precisions, as they do in real floods:
- an address ("No. 14, 3rd Cross, Kamala Nagar") points at one cell;
- a landmark ("behind Murugan Temple") points within ~300 m, and some names exist twice in the city;
- a ward name alone ("somewhere in Kamala Nagar") is far too vague to send a boat to.
"""
import math
import re
from dataclasses import dataclass, field

W, H = 48, 30
CELL_M = 100
SIM_START = 6 * 60  # minutes after midnight; t = 0 is 06:00
SEARCH_RADIUS = 3   # cells a boat crew searches around the point it was sent to (~300 m)


def clock(t: float) -> str:
    """Simulation minutes -> 'HH:MM'."""
    m = int(SIM_START + t)
    return f"{(m // 60) % 24:02d}:{m % 60:02d}"


# --- terrain ----------------------------------------------------------------------------

def _noise(x: float, y: float) -> float:
    v = math.sin(x * 0.73 + y * 1.37) * 0.5 + math.sin(x * 0.29 - y * 0.61 + 1.3) * 0.7 + math.sin(x * 1.9 + y * 0.4) * 0.25
    return v * 0.22


def river_y(x: float) -> float:
    return 14.5 + 3.2 * math.sin(x / 6.5) - 0.04 * x


LAKE = (6, 25, 2.6)  # centre x, centre y, radius (cells)


def _elevation(x: int, y: int) -> float:
    """Metres above the river's normal level. Negative = permanent water."""
    ry = river_y(x)
    d = abs(y - ry)
    if d < 0.9:
        return -1.5
    e = (d - 0.9) * (0.62 if y < ry else 0.40) + _noise(x, y)
    lake_d = math.hypot(x - LAKE[0], y - LAKE[1])
    if lake_d < LAKE[2]:
        return -1.0
    if lake_d < 9:
        e = min(e, 0.25 * (lake_d - LAKE[2]) + 0.3 + _noise(x, y))
    e += max(0, x - 33) * 0.10 + max(0, 6 - y) * 0.18  # Hill Top rises to the north-east
    return round(e, 2)


ELEVATION = [[_elevation(x, y) for x in range(W)] for y in range(H)]


def is_water_body(x: int, y: int) -> bool:
    return ELEVATION[y][x] < 0


def depth(x: int, y: int, level: float) -> float:
    return max(0.0, level - ELEVATION[y][x])


def dist(a: tuple[float, float], b: tuple[float, float]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


# --- wards ---------------------------------------------------------------------------------

@dataclass(frozen=True)
class Ward:
    code: str
    name: str
    rect: tuple[int, int, int, int]  # x0, y0, x1, y1 inclusive
    aliases: tuple[str, ...] = ()

    @property
    def centre(self) -> tuple[int, int]:
        x0, y0, x1, y1 = self.rect
        return ((x0 + x1) // 2, (y0 + y1) // 2)


# Order matters: the first ward whose rectangle holds a cell owns it.
WARDS = [
    Ward("GP", "Gandhi Puram", (0, 0, 14, 8), ("gandhipuram", "gandhi nagar")),
    Ward("PN", "Periyar Nagar", (15, 0, 31, 8), ("periyar",)),
    Ward("HT", "Hill Top", (32, 0, 47, 6), ("hilltop", "hill side")),
    Ward("RN", "Rail Nagar", (32, 7, 47, 12), ("railway colony", "rail colony")),
    Ward("OT", "Old Town", (0, 9, 15, 17), ("oldtown", "purana shehar", "pazhaya ooru")),
    Ward("MA", "Market Area", (16, 9, 31, 17), ("market", "bazaar area")),
    Ward("MK", "Meenavar Kuppam", (32, 13, 47, 18), ("kuppam", "fishermen colony", "meenavar colony")),
    Ward("LV", "Lake View", (0, 18, 12, 29), ("lakeview", "eri side", "lake side")),
    Ward("KN", "Kamala Nagar", (13, 18, 26, 29), ("kamalanagar", "kamla nagar")),
    Ward("AC", "Anna Colony", (27, 18, 47, 29), ("annacolony", "anna nagar")),
]
WARD_BY_CODE = {w.code: w for w in WARDS}


def ward_of(x: int, y: int) -> Ward:
    for w in WARDS:
        x0, y0, x1, y1 = w.rect
        if x0 <= x <= x1 and y0 <= y <= y1:
            return w
    return WARDS[-1]


# --- landmarks ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Landmark:
    id: str
    name: str
    icon: str
    x: int
    y: int
    aliases: tuple[str, ...] = ()
    role: str = ""  # "camp", "base", "hospital", "helipad" or ""

    @property
    def ward(self) -> Ward:
        return ward_of(self.x, self.y)

    @property
    def names(self) -> tuple[str, ...]:
        return (self.name,) + self.aliases


LANDMARKS = [
    Landmark("L01", "Govt Higher Secondary School", "⛺", 40, 2, ("govt school", "ghss", "relief camp 1", "hill top school"), "camp"),
    Landmark("L02", "Neerpur General Hospital", "🏥", 44, 4, ("general hospital", "govt hospital", "gh"), "hospital"),
    Landmark("L03", "Fire Station", "🚒", 24, 2, ("fire office", "ndrf camp"), "base"),
    Landmark("L04", "Gandhi Puram Community Hall", "⛺", 6, 3, ("community hall", "relief camp 2"), "camp"),
    Landmark("L05", "Sri Lakshmi Kalyana Mandapam", "⛺", 40, 26, ("lakshmi mandapam", "kalyana mandapam", "marriage hall", "relief camp 3"), "camp"),
    Landmark("L06", "Sri Lakshmi School", "🏫", 30, 20, ("lakshmi school", "lakshmi matric school")),
    Landmark("L07", "Murugan Temple", "🛕", 18, 20, ("murugan kovil", "murugan mandir")),
    Landmark("L08", "Murugan Temple", "🛕", 4, 11, ("murugan kovil", "murugan mandir")),
    Landmark("L09", "Blue Water Tank", "💧", 34, 21, ("blue tank", "water tank")),
    Landmark("L10", "Overhead Water Tank", "💧", 27, 7, ("overhead tank", "water tank", "oht")),
    Landmark("L11", "Old Bus Stand", "🚌", 10, 12, ("bus stand",)),
    Landmark("L12", "New Bus Stand", "🚌", 40, 9, ("bus stand",)),
    Landmark("L13", "Jama Masjid", "🕌", 19, 11, ("big mosque", "masjid", "mosque")),
    Landmark("L14", "St. Mary's Church", "⛪", 38, 17, ("st marys church", "mary church", "church")),
    Landmark("L15", "Fish Market", "🐟", 43, 17, ("meen market", "machli market")),
    Landmark("L16", "Lake View Park", "🌳", 10, 21, ("lake park",)),
    Landmark("L17", "Periya Eri Bund", "🌊", 9, 26, ("eri bund", "lake bund", "bund")),
    Landmark("L18", "Ration Shop No. 4", "🏪", 22, 22, ("ration shop 4", "ration shop", "pds shop")),
    Landmark("L19", "Ration Shop No. 9", "🏪", 3, 20, ("ration shop 9", "ration shop", "pds shop")),
    Landmark("L20", "Railway Station", "🚉", 44, 10, ("station",)),
    Landmark("L21", "Sangam Theatre", "🎬", 27, 16, ("sangam talkies", "theatre", "cinema hall")),
    Landmark("L22", "Ganesh Temple", "🛕", 28, 23, ("pillaiyar kovil", "vinayagar kovil", "ganesh mandir", "ganapathi temple")),
    Landmark("L23", "Hanuman Mandir", "🛕", 10, 7, ("hanuman temple", "anjaneyar kovil")),
    Landmark("L24", "Big Bazaar Junction", "🛒", 22, 17, ("big bazaar", "bazaar junction")),
    Landmark("L25", "Kamala Nagar Bus Stop", "🚏", 15, 24, ("kn bus stop", "bus stop")),
    Landmark("L26", "Anna Colony Post Office", "📮", 37, 20, ("post office",)),
    Landmark("L27", "Petrol Bunk", "⛽", 24, 19, ("petrol pump", "hp bunk", "bunk")),
    Landmark("L28", "Petrol Bunk", "⛽", 13, 10, ("petrol pump", "indian oil bunk", "bunk")),
    Landmark("L29", "Primary Health Centre", "🏥", 4, 28, ("phc", "health centre", "clinic")),
    Landmark("L30", "Fishermen Community Hall", "🏛", 33, 16, ("kuppam hall", "fishermen hall")),
    Landmark("L31", "Old Town Market", "🥬", 7, 14, ("vegetable market", "sandhai", "sabzi mandi")),
    Landmark("L32", "Neeru River Bridge", "🌉", 24, 12, ("river bridge", "neeru bridge", "bridge")),
    Landmark("L33", "Anna Statue", "🗿", 32, 24, ("anna silai", "statue")),
    Landmark("L34", "Kamala Nagar Park", "🌳", 20, 26, ("kn park", "park")),
    Landmark("L35", "Railway Quarters", "🏘", 35, 8, ("quarters",)),
]
LANDMARK_BY_ID = {lm.id: lm for lm in LANDMARKS}
CAMPS = [lm for lm in LANDMARKS if lm.role == "camp"]
BASE = next(lm for lm in LANDMARKS if lm.role == "base")
HELIPAD = LANDMARK_BY_ID["L01"]


def nearest_camp(x: float, y: float) -> Landmark:
    return min(CAMPS, key=lambda c: dist((x, y), (c.x, c.y)))


def landmarks_near(x: int, y: int, radius: float) -> list[Landmark]:
    return sorted((lm for lm in LANDMARKS if not lm.role and dist((x, y), (lm.x, lm.y)) <= radius),
                  key=lambda lm: dist((x, y), (lm.x, lm.y)))


def is_ambiguous(lm: Landmark) -> bool:
    """True when another landmark has the same name (two Murugan Temples, two Petrol Bunks...)."""
    return sum(1 for other in LANDMARKS if other.name == lm.name) > 1


# --- addresses ---------------------------------------------------------------------------

ORDINAL = {1: "1st", 2: "2nd", 3: "3rd"}


def ordinal(n: int) -> str:
    return ORDINAL.get(n, f"{n}th")


def address_of(x: int, y: int, odd: bool = True) -> tuple[int, int, Ward]:
    """(house number, cross street number, ward) for a cell."""
    w = ward_of(x, y)
    x0, y0, _, _ = w.rect
    cross = max(1, (y - y0 - 1) // 2 + 1 + (1 if (y - y0 - 1) % 2 else 0))
    house = 2 * (x - x0) + (1 if odd else 2)
    return house, cross, w


def address_cell(ward: Ward, cross: int, house: int) -> tuple[int, int]:
    x0, y0, x1, y1 = ward.rect
    return (min(x1, max(x0, x0 + (house - 1) // 2)), min(y1, max(y0, y0 + 1 + 2 * (cross - 1))))


def address_text(x: int, y: int, odd: bool = True) -> str:
    house, cross, w = address_of(x, y, odd)
    return f"No. {house}, {ordinal(cross)} Cross, {w.name}"


# --- places (what the gazetteer tool returns) ------------------------------------------------

@dataclass
class Place:
    id: str           # A-KN-3-14 (address), L07 (landmark), W-KN (whole ward)
    label: str
    precision: str    # "exact" | "landmark" | "area"
    x: int
    y: int
    ward: str
    note: str = ""
    score: float = field(default=0.0, repr=False)

    def public(self) -> dict:
        d = {"id": self.id, "label": self.label, "precision": self.precision, "x": self.x, "y": self.y, "ward": self.ward}
        if self.note:
            d["note"] = self.note
        return d


def place(place_id: str) -> Place | None:
    """Look a place up by the id the gazetteer gave it."""
    place_id = (place_id or "").strip()
    if place_id in LANDMARK_BY_ID:
        lm = LANDMARK_BY_ID[place_id]
        return Place(lm.id, f"{lm.name}, {lm.ward.name}", "landmark", lm.x, lm.y, lm.ward.name,
                     "another place has this name" if is_ambiguous(lm) else "")
    if (m := re.fullmatch(r"A-([A-Z]{2})-(\d+)-(\d+)", place_id)) and m.group(1) in WARD_BY_CODE:
        w = WARD_BY_CODE[m.group(1)]
        cross, house = int(m.group(2)), int(m.group(3))
        x, y = address_cell(w, cross, house)
        return Place(place_id, f"No. {house}, {ordinal(cross)} Cross, {w.name}", "exact", x, y, w.name)
    if (m := re.fullmatch(r"W-([A-Z]{2})", place_id)) and m.group(1) in WARD_BY_CODE:
        w = WARD_BY_CODE[m.group(1)]
        return Place(place_id, f"Somewhere in {w.name} (whole ward)", "area", *w.centre, w.name,
                     "too vague to send a boat; ask for a landmark or address")
    return None


def _norm(text: str) -> str:
    text = text.lower().replace("’", "'").replace("'", "")
    return " " + re.sub(r"[^a-z0-9]+", " ", text).strip() + " "


def _contains(norm_text: str, phrase: str) -> bool:
    return _norm(phrase) in norm_text


def wards_in(text: str) -> list[Ward]:
    t = _norm(text)
    return [w for w in WARDS if any(_contains(t, n) for n in (w.name,) + w.aliases)]


_ADDRESS = re.compile(r"(?:(?:no|house|door no|h no|ghar no|veedu)\s*\.?\s*)?(?<=\s)(\d{1,3})\s*,?\s*(\d)\s*"
                      r"(?:st|nd|rd|th|aam)?\s*cross"
                      r"(?:\s*,?\s*([a-z ]{3,30}))?")


def search(text: str, ward_hint: str = "") -> list[Place]:
    """The gazetteer: every place a free-text location could mean, best first.

    Returns several landmarks when a name is ambiguous, so the caller can see it needs to ask.
    """
    t = _norm(text)
    hint_wards = wards_in(f"{text} {ward_hint}")
    out: list[Place] = []
    if (m := _ADDRESS.search(t)):
        house, cross = int(m.group(1)), int(m.group(2))
        tail_wards = wards_in(m.group(3) or "") or hint_wards
        if tail_wards:
            w = tail_wards[0]
            p = place(f"A-{w.code}-{cross}-{house}")
            p.score = 100
            out.append(p)
    scored = []
    for lm in LANDMARKS:
        best = max((len(n) for n in lm.names if _contains(t, n)), default=0)
        if not best:
            continue
        if hint_wards:
            best += 20 if lm.ward in hint_wards else -8
        scored.append((best, lm))
    if scored:
        top = max(s for s, _ in scored)
        for s, lm in sorted(scored, key=lambda p: -p[0]):
            if s >= top - 3 and s > 0:
                p = place(lm.id)
                p.score = s
                out.append(p)
    for w in hint_wards:
        if not any(p.ward == w.name for p in out):
            p = place(f"W-{w.code}")
            p.score = 1
            out.append(p)
    return out[:5]


# --- for the map --------------------------------------------------------------------------

def city_json() -> dict:
    return {
        "w": W, "h": H, "cell_m": CELL_M,
        "elevation": ELEVATION,
        "wards": [{"code": w.code, "name": w.name, "rect": w.rect, "centre": w.centre} for w in WARDS],
        "landmarks": [{"id": lm.id, "name": lm.name, "icon": lm.icon, "x": lm.x, "y": lm.y, "role": lm.role,
                       "ward": lm.ward.name} for lm in LANDMARKS],
        "river": [[x, round(river_y(x), 2)] for x in range(W)],
        "lake": LAKE,
    }
