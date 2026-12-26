"""Location-aware price and growth model.

When the place has a BIR zonal value (data/bir_zonal.sqlite), the price is a
macro-indexed zonal valuation:

    p50 = Z_BIR(t0) x M_time x M_econ x M_gap x M_site, never below Z_BIR(t0)

1. Z_BIR(t0): the zonal value for the street, barangay or BIR zone, or
   municipality, and land class, from a Department Order dated t0. It is the
   legal floor: neither the estimate nor p10 goes below it.
2. M_time: compounds t0 to today with 60% BSP RPPI, 30% PSA CPI, and 10% PSA
   construction materials prices (data/macro_indices.json).
3. M_econ: 70% regional GRDP growth, 30% national GDP growth, against trend,
   clamped to 0.90 to 1.25.
4. M_gap: zonal values trail the market. p10, p50, and p90 use the low,
   middle, and high end of a configurable range (GAP_RANGES).
5. M_site: roads and amenities against what's typical there (-25%/+30%).

Without a zonal value, price works like a comparable-sales estimate:
1. Take the five reference localities closest to the point and average their
   prices in log space, weighted by inverse squared distance, after dropping
   any whose price is far out of line with the others (MAD outlier rejection).
2. The farther the point is from the nearest town center, the more the
   estimate falls toward a rural floor.
3. Adjust for the site: better roads and closer amenities than typical for
   that distance raise the price, worse ones lower it (bounded to -25%/+30%).

Growth is a weighted score of infrastructure, the regional economy,
population growth, access, hazard, and news tone.
"""

import logging
import math
import statistics
from datetime import date

from reference import LOCALITIES, RefLocality, bir_index, find_region, load_macro, nearest

log = logging.getLogger(__name__)

# What a lot at the center of each tier usually has
TIER_TYPICAL = {
    "cbd": {"infrastructure_score": 9.5, "proximity_to_mall": 1.0, "proximity_to_school": 0.8, "proximity_to_hospital": 1.5, "distance_to_amenities": 1.5},
    "metro": {"infrastructure_score": 8.5, "proximity_to_mall": 2.0, "proximity_to_school": 1.0, "proximity_to_hospital": 2.5, "distance_to_amenities": 2.0},
    "city": {"infrastructure_score": 7.0, "proximity_to_mall": 3.0, "proximity_to_school": 1.5, "proximity_to_hospital": 3.0, "distance_to_amenities": 2.5},
    "town": {"infrastructure_score": 5.5, "proximity_to_mall": 8.0, "proximity_to_school": 2.0, "proximity_to_hospital": 8.0, "distance_to_amenities": 3.0},
}
# Slider limits in the web app (frontend/src/lib/presets.ts)
LIMITS = {"infrastructure_score": 10, "proximity_to_mall": 30, "proximity_to_school": 20, "proximity_to_hospital": 30, "distance_to_amenities": 30}

RURAL_LOW, RURAL_HIGH = 300.0, 2500.0
RURAL_MID = math.sqrt(RURAL_LOW * RURAL_HIGH)
# Floor for the center of a town that has no reference price of its own
TOWN_LOW, TOWN_HIGH = 1500.0, 6000.0
TOWN_MID = math.sqrt(TOWN_LOW * TOWN_HIGH)

# Log-price change per unit above what's typical
SITE_WEIGHTS = {
    "infrastructure_score": 0.06,
    "proximity_to_mall": -0.015,
    "proximity_to_school": -0.02,
    "proximity_to_hospital": -0.01,
    "distance_to_amenities": -0.02,
}


def baseline_for(tier: str, km_from_ref: float, is_center: bool) -> tuple[str, float]:
    """Tier and distance to judge a point against. A town center far from any
    reference locality is its own center, not an empty lot in between."""
    if is_center and km_from_ref > 5:
        return "town", 0.0
    return tier, km_from_ref


def typical_factors(tier: str, km_from_center: float) -> dict:
    """Expected site factors for a lot `km_from_center` away from a reference locality."""
    t = TIER_TYPICAL.get(tier, TIER_TYPICAL["town"])
    d = max(0.0, km_from_center)
    est = {
        "infrastructure_score": max(1.5, t["infrastructure_score"] - 0.25 * d),
        "proximity_to_mall": t["proximity_to_mall"] + 0.8 * d,
        "proximity_to_school": min(6.0, t["proximity_to_school"] + 0.1 * d),
        "proximity_to_hospital": t["proximity_to_hospital"] + 0.8 * d,
        "distance_to_amenities": t["distance_to_amenities"] + 0.8 * d,
    }
    return {k: round(min(LIMITS[k], v), 1) for k, v in est.items()}


# A reference price more than this many scaled MADs from the neighbors' median is left out
MAD_K = 3.0


def _weighted_log(neigh: list[tuple[RefLocality, float]], attr: str) -> float:
    values = [math.log(getattr(r, attr)) for r, _ in neigh]
    keep = list(range(len(neigh)))
    if len(values) >= 3:
        med = statistics.median(values)
        mad = statistics.median(abs(v - med) for v in values) * 1.4826
        if mad > 0:
            # The closest locality always stays: the point may really be in an outlier town
            keep = [i for i, v in enumerate(values) if i == 0 or abs(v - med) <= MAD_K * mad]
    weights = [1 / (neigh[i][1] + 3) ** 2 for i in keep]
    return sum(w * values[i] for w, i in zip(weights, keep)) / sum(weights)


def _site_multiplier(factors: dict, typical: dict) -> float:
    m = sum(w * (factors.get(k, typical[k]) - typical[k]) for k, w in SITE_WEIGHTS.items())
    return min(1.3, max(0.75, math.exp(m)))


def _comparables(factors: dict, lat: float | None, lon: float | None, measured: bool, is_center: bool) -> tuple[dict, float, float | None]:
    """Price from reference_prices.csv. Returns the price, the site multiplier,
    and the distance to the closest reference locality (None without a point)."""
    if lat is None or lon is None:
        # No location: national town-tier median, adjusted for the site
        towns = sorted(r.price_mid for r in LOCALITIES if r.tier == "town")
        mid = towns[len(towns) // 2]
        mult = _site_multiplier(factors, typical_factors("town", 0))
        price = {
            "price": round(mid * mult, -1),
            "low": round(mid * 0.6 * mult, -1),
            "high": round(mid * 1.6 * mult, -1),
            "confidence": "low",
            "comps": [],
        }
        return price, mult, None

    neigh = nearest(lat, lon, 5)
    closest, d0 = neigh[0]
    log_mid, log_low, log_high = (_weighted_log(neigh, a) for a in ("price_mid", "price_low", "price_high"))

    # Fall toward the rural floor beyond 4 km from the closest town center
    keep = max(0.1, math.exp(-max(0.0, d0 - 4) / 18))

    floor_low, floor_mid, floor_high = (TOWN_LOW, TOWN_MID, TOWN_HIGH) if is_center else (RURAL_LOW, RURAL_MID, RURAL_HIGH)

    def blend(log_value: float, floor: float) -> float:
        return math.exp(math.log(floor) + (log_value - math.log(floor)) * keep)

    mult = _site_multiplier(factors, typical_factors(*baseline_for(closest.tier, d0, is_center)))
    price, low, high = (blend(log_mid, floor_mid) * mult, blend(log_low, floor_low) * mult, blend(log_high, floor_high) * mult)

    confidence = "high" if d0 <= 8 and measured else "medium" if d0 <= 25 else "low"
    comps = [
        {
            "name": r.locality,
            "province": r.province,
            "lat": r.lat,
            "lon": r.lon,
            "distance_km": round(d, 1),
            "price_low": r.price_low,
            "price_high": r.price_high,
        }
        for r, d in neigh
    ]
    price = {"price": round(price, -1), "low": round(low, -1), "high": round(high, -1), "confidence": confidence, "comps": comps}
    return price, mult, d0


# Zonal-to-market gap: BIR zonal values trail what land sells for. p10, p50, and
# p90 use the low end, the geometric middle, and the high end of the range.
GAP_RANGES = {
    "urban_commercial": (1.35, 1.90),
    "provincial": (1.20, 1.55),
}
# Economic momentum: each point of blended growth above trend adds this many
# percent, clamped to M_ECON_LIMITS
ECON_TREND, ECON_ELASTICITY = 5.0, 2.0
M_ECON_LIMITS = (0.90, 1.25)
# Confidence score deductions (from 100)
DO_AGE_PER_YEAR, DO_AGE_MAX = 5, 45
TIER_DEDUCTION = {"street": 0, "barangay": 5, "zone_label": 10, "municipality": 20, "static_fallback": 25}
CLASS_FALLBACK_DEDUCTION, TIER_MAX = 5, 25
# Per km past 8 km from the closest reference locality: (per km, cap)
DISTANCE_DEDUCTION = {"bir": (0.5, 15), "static": (1.0, 30)}


def _rate(series: dict, year: int, month: int) -> float:
    """Year-on-year percent for a month: the month, then its quarter, then its
    year. Before or after the data, the earliest or latest period's."""
    for key in (f"{year}-{month:02d}", f"{year}-Q{(month - 1) // 3 + 1}", str(year)):
        if isinstance(series.get(key), (int, float)):
            return float(series[key])
    periods = sorted(k for k, v in series.items() if k[:4].isdigit() and isinstance(v, (int, float)))
    if not periods:
        return 0.0
    return float(series[periods[-1] if str(year) > periods[-1][:4] else periods[0]])


def compound(series: dict, start: date, end: date) -> float:
    """Growth factor from start to end, a month at a time"""
    if end <= start:
        return 1.0
    log_growth = 0.0
    y, m = start.year, start.month
    while (y, m) < (end.year, end.month):
        log_growth += math.log1p(_rate(series, y, m) / 100) / 12
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return math.exp(log_growth)


def _series(block: dict, region: str | None, default: str) -> dict:
    found = block.get(region) if region else None
    return found if isinstance(found, dict) else block.get(default, {})


def macro_multipliers(region: str | None, do_year: int, today: date) -> tuple[float, float]:
    """(M_time, M_econ). A Department Order takes effect during its year, so t0 is July 1."""
    macro = load_macro()
    if macro is None:
        return 1.0, 1.0
    t0 = date(do_year, 7, 1)
    w = macro.get("weights", {}).get("time", {"rppi": 0.6, "cpi": 0.3, "cmpi": 0.1})
    rppi = macro["rppi"].get("NCR" if region == "Metro Manila" else "AONCR", {})
    log_time = (
        w["rppi"] * math.log(compound(rppi, t0, today))
        + w["cpi"] * math.log(compound(_series(macro["cpi"], region, "national"), t0, today))
        + w["cmpi"] * math.log(compound(_series(macro["cmpi"], region, "national"), t0, today))
    )
    we = macro.get("weights", {}).get("econ", {"regional": 0.7, "national": 0.3})
    gdp_years = sorted(k for k, v in macro["gdp_growth"].items() if k.isdigit() and isinstance(v, (int, float)))
    national = macro["gdp_growth"][gdp_years[-1]] if gdp_years else ECON_TREND
    regional = macro["grdp_growth"].get(region, national) if region else national
    growth = we["regional"] * regional + we["national"] * national
    m_econ = min(M_ECON_LIMITS[1], max(M_ECON_LIMITS[0], 1 + ECON_ELASTICITY * (growth - ECON_TREND) / 100))
    return math.exp(log_time), m_econ


def confidence_score(tier: str, do_year: int | None, do_year_parsed: bool, d0: float | None, today: date, class_fallback: bool = False) -> int:
    """0 to 100: how recent the Department Order is, how exact the match, how far the comparables"""
    if do_year is None or not do_year_parsed:
        age = DO_AGE_MAX
    else:
        age = min(DO_AGE_MAX, DO_AGE_PER_YEAR * max(0, today.year - do_year))
    precision = min(TIER_MAX, TIER_DEDUCTION[tier] + (CLASS_FALLBACK_DEDUCTION if class_fallback else 0))
    per_km, cap = DISTANCE_DEDUCTION["static" if tier == "static_fallback" else "bir"]
    distance = cap if d0 is None else min(cap, per_km * max(0.0, d0 - 8))
    return int(round(max(0.0, 100 - age - precision - distance)))


def _ceil10(x: float) -> float:
    return math.ceil(x / 10) * 10


def estimate_price(
    factors: dict,
    lat: float | None,
    lon: float | None,
    measured: bool,
    is_center: bool = False,
    *,
    municipality: str | None = None,
    barangay: str | None = None,
    street: str | None = None,
    province: str | None = None,
    land_class: str | None = None,
    today: date | None = None,
) -> dict:
    today = today or date.today()
    base, m_site, d0 = _comparables(factors, lat, lon, measured, is_center)

    zonal = None
    if municipality:
        try:
            zonal = bir_index().lookup(municipality, barangay, street, province, land_class)
        except Exception as e:  # a bad index must never fail the request
            log.warning(f"BIR lookup failed for {municipality}: {e}")

    if zonal is None:
        return {
            **base,
            "p10": base["low"],
            "p50": base["price"],
            "p90": base["high"],
            "bir_zonal_floor": None,
            "bir_do_ref": None,
            "bir_do_year": None,
            "bir_match_tier": "static_fallback",
            "bir_match": None,
            "multipliers": {"m_time": None, "m_econ": None, "m_gap": None, "m_site": round(m_site, 3)},
            "confidence_score": confidence_score("static_fallback", None, False, d0, today),
            "method": "comparables-v2",
        }

    z = zonal["value"]
    region = find_region(zonal["region"])
    region_name = region.name if region else None
    m_time, m_econ = macro_multipliers(region_name, zonal["do_year"], today)

    closest = nearest(lat, lon, 1)[0][0] if d0 is not None else None
    urban = zonal["is_city"] or (closest is not None and closest.tier in ("cbd", "metro", "city") and d0 <= 8)
    gap_kind = "urban_commercial" if zonal["land_group"] == "commercial" and urban else "provincial"
    gap_lo, gap_hi = GAP_RANGES[gap_kind]
    gap_mid = math.sqrt(gap_lo * gap_hi)

    # m_site from _comparables already compares the site with a typical lot at that distance
    core = z * m_time * m_econ * m_site
    floor = _ceil10(z)
    p10, p50, p90 = (max(floor, round(core * g, -1)) for g in (gap_lo, gap_mid, gap_hi))
    score = confidence_score(zonal["tier"], zonal["do_year"], zonal["do_year_parsed"], d0, today, zonal["class_fallback"])

    return {
        "price": p50,
        "low": p10,
        "high": p90,
        "confidence": "high" if score >= 70 else "medium" if score >= 45 else "low",
        "comps": base["comps"],
        "p10": p10,
        "p50": p50,
        "p90": p90,
        "bir_zonal_floor": z,
        "bir_do_ref": zonal["do_ref"],
        "bir_do_year": zonal["do_year"],
        "bir_match_tier": zonal["tier"],
        "bir_match": {
            "municipality": zonal["municipality"],
            "province": zonal["province"],
            "area": zonal["area"],
            "classification": zonal["classification"],
            "land_group": zonal["land_group"],
            "rows": zonal["rows"],
            "rdo": zonal["rdo"],
            "source_url": zonal["source_url"],
        },
        "multipliers": {
            "m_time": round(m_time, 4),
            "m_econ": round(m_econ, 4),
            "m_gap": round(gap_mid, 4),
            "m_gap_range": [gap_lo, gap_hi],
            "m_gap_kind": gap_kind,
            "m_site": round(m_site, 4),
        },
        "confidence_score": score,
        "method": "bir-zonal-macro-v1",
    }


def growth_score(factors: dict, news_sentiment: str = "neutral") -> float:
    score = (
        20
        + factors["infrastructure_score"] * 3
        + factors["gdp_growth"] * 3
        + factors["population_growth"] * 4
        - factors["typhoon_risk"] * 2
    )
    if factors["proximity_to_mall"] < 3:
        score += 6
    if factors["proximity_to_school"] < 2:
        score += 3
    if factors["proximity_to_hospital"] < 3:
        score += 3
    if factors["distance_to_amenities"] < 3:
        score += 3
    score += {"positive": 5, "negative": -5}.get(news_sentiment, 0)
    return round(max(0.0, min(100.0, score)), 1)


def category(score: float) -> str:
    if score > 80:
        return "A+ (Prime Investment)"
    if score > 60:
        return "A to B+ (High Growth)"
    if score > 40:
        return "B to C (Moderate Growth)"
    return "C- (High Risk)"


def flood_adjusted_risk(regional_typhoon: float, elevation_m: float | None) -> float:
    """Regional typhoon exposure, raised for low ground where flooding is likelier."""
    risk = regional_typhoon
    if elevation_m is not None:
        if elevation_m < 5:
            risk += 1.5
        elif elevation_m < 15:
            risk += 0.75
        elif elevation_m > 300:
            risk -= 0.5
    return round(max(0.0, min(10.0, risk)), 1)
