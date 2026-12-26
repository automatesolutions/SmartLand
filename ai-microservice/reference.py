"""Reference data shipped with the service: indicative land prices per locality
and regional figures (CSV), BIR zonal values (SQLite, built by
scripts/build_bir_index.py), and the macro indices that bring zonal values up
to date (JSON). All live in data/ so they can be corrected without touching
code. See README.md for where the numbers come from."""

import csv
import json
import logging
import math
import os
import re
import sqlite3
import statistics
import unicodedata
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

DATA_DIR = Path(__file__).parent / "data"
BIR_DB = Path(os.getenv("SMARTLAND_BIR_DB", DATA_DIR / "bir_zonal.sqlite"))
MACRO_FILE = Path(os.getenv("SMARTLAND_MACRO_FILE", DATA_DIR / "macro_indices.json"))
# Year assumed for a Department Order whose number has no readable year. Old on
# purpose, so the confidence score treats it as stale.
DEFAULT_DO_YEAR = 2010

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class RefLocality:
    locality: str
    province: str
    region: str
    lat: float
    lon: float
    tier: str  # cbd | metro | city | town
    price_low: float
    price_high: float

    @property
    def price_mid(self) -> float:
        # Geometric mean: price ranges are skewed, so this sits closer to typical lots
        return math.sqrt(self.price_low * self.price_high)


@dataclass(frozen=True)
class Region:
    name: str
    aliases: tuple[str, ...]
    typhoon_risk: float
    gdp_growth: float
    population_growth: float


def _norm(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    text = re.sub(r"\(.*?\)", " ", text.lower())
    text = re.sub(r"\b(city of|city|municipality of|barangay|brgy\.?)\b", " ", text)
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


def _load_localities() -> list[RefLocality]:
    with open(DATA_DIR / "reference_prices.csv", newline="", encoding="utf-8") as f:
        return [
            RefLocality(
                locality=row["locality"],
                province=row["province"],
                region=row["region"],
                lat=float(row["lat"]),
                lon=float(row["lon"]),
                tier=row["tier"],
                price_low=float(row["price_low"]),
                price_high=float(row["price_high"]),
            )
            for row in csv.DictReader(f)
        ]


def _load_regions() -> list[Region]:
    with open(DATA_DIR / "regions.csv", newline="", encoding="utf-8") as f:
        return [
            Region(
                name=row["region"],
                aliases=tuple(a for a in row["aliases"].split("|") if a),
                typhoon_risk=float(row["typhoon_risk"]),
                gdp_growth=float(row["gdp_growth"]),
                population_growth=float(row["population_growth"]),
            )
            for row in csv.DictReader(f)
        ]


LOCALITIES = _load_localities()
REGIONS = _load_regions()


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (lat1, lon1, lat2, lon2))
    a = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(a))


def nearest(lat: float, lon: float, k: int = 5) -> list[tuple[RefLocality, float]]:
    ranked = sorted(((r, haversine_km(lat, lon, r.lat, r.lon)) for r in LOCALITIES), key=lambda x: x[1])
    return ranked[:k]


def match_locality(query: str) -> RefLocality | None:
    """Offline fallback for geocoding: match the query against the reference list."""
    q = _norm(query)
    if not q:
        return None
    for r in LOCALITIES:
        if _norm(r.locality) == q:
            return r
    # "Lipa, Batangas" or "Sabang, Lipa City": match on any comma-separated part
    for part in (_norm(p) for p in query.split(",")):
        for r in LOCALITIES:
            if part and _norm(r.locality) == part:
                return r
    for r in LOCALITIES:
        name = _norm(r.locality)
        if re.search(rf"\b{re.escape(name)}\b", q):
            return r
    return None


def find_region(name: str | None, lat: float | None = None, lon: float | None = None) -> Region | None:
    if name:
        n = _norm(name)
        for reg in REGIONS:
            if n in (_norm(reg.name), *(_norm(a) for a in reg.aliases)):
                return reg
    if lat is not None and lon is not None:
        # Region of the closest reference locality
        ref, _ = nearest(lat, lon, 1)[0]
        return find_region(ref.region)
    return None


# BIR zonal values ------------------------------------------------------------

_ABBREV = {"street": "st", "avenue": "ave", "road": "rd", "boulevard": "blvd", "pob": "poblacion", "brgy": "", "barangay": "", "continuation": ""}


def norm_place(text: str | None) -> str:
    """Lookup key for a BIR or map name: lowercase, no punctuation or bracketed
    notes, and no leading "city of" or trailing "city", so "City of Cabadbaran",
    "Cabadbaran City", and "cabadbaran" are the same key."""
    if not text:
        return ""
    # The dataset has some Ñ mangled into U+FFFD ("Agusan Peque�o")
    text = unicodedata.normalize("NFKD", text.replace("�", "n")).encode("ascii", "ignore").decode()
    text = re.sub(r"\(.*?\)", " ", text.lower())
    words = [_ABBREV.get(w, w) for w in re.sub(r"[^a-z0-9]+", " ", text).split()]
    key = " ".join(w for w in words if w)
    key = re.sub(r"^(city of|municipality of) ", "", key)
    return re.sub(r" city$", "", key).strip()


def parse_do_year(do_str: str | None) -> int | None:
    """Year of a Department Order such as "DO 064-2022", or None"""
    m = re.search(r"(19|20)\d{2}", do_str or "")
    return int(m.group(0)) if m else None


def land_group_for(land_class: str | None) -> tuple[str | None, str]:
    """(exact BIR classification or None, land group) for what the caller sent:
    a class code such as "RR", "CR", "A14", "I", or a group such as "commercial"."""
    c = (land_class or "residential").strip()
    if c.lower() in ("residential", "commercial", "agricultural", "industrial", "other"):
        return None, c.lower()
    code = c.upper()
    if code.startswith("RR"):
        return code, "residential"
    if code.startswith("CR"):
        return code, "commercial"
    if code == "I":
        return code, "industrial"
    if re.fullmatch(r"A[\d/A]*", code):
        return code, "agricultural"
    return code, "other"


@dataclass(frozen=True)
class ZonalRow:
    province_key: str
    region: str
    province: str
    municipality: str
    is_city: bool
    area_key: str
    area_source: str
    zone_key: str
    area_name: str
    street_key: str
    vicinity_key: str
    classification: str
    land_group: str
    value: float
    do_ref: str | None
    do_year: int
    do_year_parsed: bool
    rdo: str
    source_url: str | None


def _area_matches(key: str, query: str) -> bool:
    """A zone key matches a barangay query exactly, or as a numbered range:
    zone "poblacion 1 12" (POBLACION 1-12) covers "poblacion 5" and "poblacion"."""
    if not key or not query:
        return False
    if key == query:
        return True
    m = re.fullmatch(r"(.+?) (\d+) (\d+)", key)
    if m:
        name, a, b = m.group(1), int(m.group(2)), int(m.group(3))
        if query == name:
            return True
        q = re.fullmatch(rf"{re.escape(name)} (\d+)", query)
        return bool(q) and a <= int(q.group(1)) <= b
    return False


class BirIndex:
    """Read-only view of data/bir_zonal.sqlite. Every failure (missing file,
    corrupt file, bad query) comes back as no match, so pricing falls back to
    reference_prices.csv instead of erroring."""

    def __init__(self, path: Path):
        self.path = path
        self.meta: dict[str, str] = {}
        self._con: sqlite3.Connection | None = None
        self._rows: dict[str, tuple[ZonalRow, ...]] = {}
        if not path.is_file():
            log.warning(f"BIR zonal index not found at {path}; using reference prices only")
            return
        con = None
        try:
            con = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, check_same_thread=False)
            self.meta = dict(con.execute("SELECT key, value FROM meta").fetchall())
            con.execute("SELECT muni_key, value FROM zonal LIMIT 1").fetchall()
            self._con = con
        except sqlite3.Error as e:
            if con is not None:
                con.close()
            self.meta = {}
            log.warning(f"BIR zonal index at {path} is unreadable ({e}); using reference prices only")

    @property
    def available(self) -> bool:
        return self._con is not None

    def close(self):
        if self._con is not None:
            self._con.close()
            self._con = None

    def rows_for(self, muni_key: str) -> tuple[ZonalRow, ...]:
        if not self._con or not muni_key:
            return ()
        if muni_key in self._rows:
            return self._rows[muni_key]
        try:
            cur = self._con.execute(
                "SELECT province_key, region, province, municipality, is_city, area_key, area_source, zone_key,"
                " COALESCE(barangay, zone_label, ''), COALESCE(street_key, ''), COALESCE(vicinity_key, ''),"
                " classification, land_group, value, do_ref, do_year, do_year_parsed, rdo, source_url"
                " FROM zonal WHERE muni_key = ? AND value > 0",
                (muni_key,),
            )
            rows = tuple(ZonalRow(*row[:4], bool(row[4]), *row[5:16], bool(row[16]), *row[17:]) for row in cur)
        except sqlite3.Error as e:
            log.warning(f"BIR zonal lookup failed ({e}); using reference prices")
            return ()
        if len(self._rows) > 256:
            self._rows.clear()
        self._rows[muni_key] = rows
        return rows

    def lookup(
        self,
        municipality: str | None,
        barangay: str | None = None,
        street: str | None = None,
        province: str | None = None,
        land_class: str | None = None,
    ) -> dict | None:
        """The zonal value for a place, from the most precise level that has rows:
        street or vicinity, then barangay (or BIR zone), then the municipality.
        Exact classification first, then the land group. None when nothing matches."""
        rows = self.rows_for(norm_place(municipality))
        if not rows:
            return None
        provinces = {r.province_key for r in rows}
        if len(provinces) > 1:
            # Same town name in two provinces ("San Jose"): only answer when told which
            pk = norm_place(province)
            if pk not in provinces:
                return None
            rows = tuple(r for r in rows if r.province_key == pk)

        cls, group = land_group_for(land_class)

        def by_class(candidates) -> tuple[list[ZonalRow], bool]:
            if cls:
                exact = [r for r in candidates if r.classification == cls]
                if exact:
                    return exact, False
            return [r for r in candidates if r.land_group == group], bool(cls)

        sq = norm_place(street)
        by_brgy, by_zone = [], []
        # Map names like "Agao Pob. (Bgy. 3)" are "Agao" in the BIR sheet
        bq = norm_place(barangay)
        for q in dict.fromkeys((bq, re.sub(r"\s*\bpoblacion\b\s*", " ", bq).strip())):
            if q:
                by_brgy = [r for r in rows if r.area_source == "barangay" and r.area_key == q]
                by_zone = [] if by_brgy else [r for r in rows if _area_matches(r.area_key, q) or _area_matches(r.zone_key, q)]
            if by_brgy or by_zone:
                break
        area_rows = by_brgy or by_zone

        picked, tier, class_fallback = [], None, False
        if sq:
            on_street = [r for r in (area_rows or rows) if sq in (r.street_key, r.vicinity_key)]
            picked, class_fallback = by_class(on_street)
            tier = "street"
        if not picked and area_rows:
            picked, class_fallback = by_class(area_rows)
            tier = "barangay" if by_brgy else "zone_label"
        if not picked:
            picked, class_fallback = by_class(rows)
            tier = "municipality"
        if not picked:
            return None

        (do_ref, do_year, parsed), _ = Counter((r.do_ref, r.do_year, r.do_year_parsed) for r in picked).most_common(1)[0]
        first = picked[0]
        return {
            "value": statistics.median(r.value for r in picked),
            "tier": tier,
            "rows": len(picked),
            "classification": None if class_fallback else cls,
            "land_group": group,
            "class_fallback": class_fallback,
            "do_ref": do_ref,
            "do_year": do_year,
            "do_year_parsed": parsed,
            "municipality": first.municipality,
            "province": first.province,
            "region": first.region,
            "is_city": first.is_city,
            "area": first.area_name if tier != "municipality" else None,
            "rdo": first.rdo,
            "source_url": first.source_url,
        }


_bir: BirIndex | None = None


def bir_index() -> BirIndex:
    global _bir
    if _bir is None:
        _bir = BirIndex(BIR_DB)
    return _bir


def use_bir_index(path: Path) -> BirIndex:
    """Point the service at another index file (tests, the validation script)"""
    global _bir
    if _bir is not None:
        _bir.close()
    _bir = BirIndex(Path(path))
    return _bir


# Macro indices -----------------------------------------------------------------

_macro_cache: dict[Path, dict | None] = {}


def load_macro(path: Path | None = None) -> dict | None:
    """data/macro_indices.json, or None when it's missing or malformed"""
    path = Path(path or MACRO_FILE)
    if path not in _macro_cache:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            for key in ("rppi", "cpi", "cmpi", "grdp_growth", "gdp_growth"):
                if not isinstance(data.get(key), dict):
                    raise ValueError(f"missing {key}")
            _macro_cache[path] = data
        except (OSError, ValueError) as e:
            log.warning(f"Macro indices at {path} unusable ({e}); zonal values won't be brought up to date")
            _macro_cache[path] = None
    return _macro_cache[path]
