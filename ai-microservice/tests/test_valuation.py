"""BIR zonal valuation: lookups, legal floor, macro indexing, and fallbacks.
The pre-deploy checks in scripts/validate_valuation.py run here too."""

import math
from datetime import date

import pytest

import pricing
import reference
import validate_valuation as v


@pytest.fixture(autouse=True)
def real_index():
    reference.use_bir_index(reference.BIR_DB)
    yield
    reference.use_bir_index(reference.BIR_DB)


@pytest.mark.parametrize("check", v.CHECKS, ids=lambda c: c.__name__)
def test_predeploy_check(check):
    check()


@pytest.mark.parametrize(
    "do_str, year",
    [("DO 064-2022", 2022), ("DO 002-2022", 2022), ("D.O. No. 39-2007", 2007), ("DO 1999", 1999), ("", None), (None, None), ("DO 064", None)],
)
def test_parse_do_year(do_str, year):
    assert reference.parse_do_year(do_str) == year


@pytest.mark.parametrize(
    "name, key",
    [("City of Butuan", "butuan"), ("Butuan City", "butuan"), ("AGAO (DISTRICT 1)", "agao"), ("Agusan Peque�o", "agusan pequeno"),
     ("POBLACION 1-12 (continuation)", "poblacion 1 12"), ("A. Curato Street", "a curato st"), ("Brgy. Ambago", "ambago")],
)
def test_norm_place(name, key):
    assert reference.norm_place(name) == key


@pytest.mark.parametrize(
    "land_class, expected",
    [("RR", ("RR", "residential")), ("cr", ("CR", "commercial")), ("A14", ("A14", "agricultural")), ("I", ("I", "industrial")),
     ("commercial", (None, "commercial")), (None, (None, "residential")), ("GP", ("GP", "other"))],
)
def test_land_group_for(land_class, expected):
    assert reference.land_group_for(land_class) == expected


def test_unknown_class_falls_back_to_land_group():
    hit = reference.bir_index().lookup("Butuan", None, land_class="RR9")
    assert hit["class_fallback"] and hit["land_group"] == "residential" and hit["classification"] is None


def test_street_tier():
    hit = reference.bir_index().lookup("Cabadbaran", "Poblacion 3", street="A. Curato Street", land_class="CR")
    assert hit["tier"] == "street" and hit["value"] > 0


def test_compound_uses_most_precise_period():
    series = {"2024": 10.0, "2025-Q1": 0.0, "2025-Q2": 0.0, "2025-Q3": 0.0, "2025-Q4": 0.0}
    assert pricing.compound(series, date(2025, 1, 1), date(2026, 1, 1)) == pytest.approx(1.0)
    assert pricing.compound(series, date(2024, 1, 1), date(2025, 1, 1)) == pytest.approx(1.10)
    # Past the data, the latest period's rate carries on
    assert pricing.compound(series, date(2026, 1, 1), date(2027, 1, 1)) == pytest.approx(1.0)
    assert pricing.compound(series, date(2026, 1, 1), date(2025, 1, 1)) == 1.0


def test_m_econ_is_clamped():
    _, m_econ = pricing.macro_multipliers("Caraga", 2022, date(2026, 12, 26))
    assert pricing.M_ECON_LIMITS[0] <= m_econ <= pricing.M_ECON_LIMITS[1]


def test_multipliers_compose_to_p50():
    r = pricing.estimate_price(v.TYPICAL_SITE, *v.BUTUAN, True, municipality="Butuan", barangay="Ambago", today=v.TODAY)
    m = r["multipliers"]
    expected = r["bir_zonal_floor"] * m["m_time"] * m["m_econ"] * m["m_gap"] * m["m_site"]
    assert r["p50"] == pytest.approx(expected, abs=10)
    assert m["m_gap_range"] == list(pricing.GAP_RANGES["provincial"])


def test_urban_commercial_gap():
    r = pricing.estimate_price(v.TYPICAL_SITE, *v.BUTUAN, True, municipality="Butuan", barangay="Agao", land_class="commercial", today=v.TODAY)
    assert r["multipliers"]["m_gap_kind"] == "urban_commercial"
    lo, hi = pricing.GAP_RANGES["urban_commercial"]
    assert r["multipliers"]["m_gap"] == pytest.approx(math.sqrt(lo * hi), abs=1e-3)


def test_confidence_score_deductions():
    today = date(2026, 12, 26)
    assert pricing.confidence_score("street", 2026, True, 0, today) == 100
    assert pricing.confidence_score("street", 2010, True, 0, today) == 55  # DO age capped at -45
    assert pricing.confidence_score("street", 2010, False, 0, today) == 55  # unparseable year
    assert pricing.confidence_score("municipality", 2026, True, 0, today, class_fallback=True) == 75
    assert pricing.confidence_score("static_fallback", None, False, 100, today) == 0
    # Older Department Orders and coarser matches never score higher
    assert pricing.confidence_score("zone_label", 2022, True, 20, today) < pricing.confidence_score("barangay", 2022, True, 20, today)


def test_mad_rejects_outlier_but_keeps_closest():
    def ref(price):
        return reference.RefLocality("x", "p", "r", 0, 0, "town", price, price)

    neigh = [(ref(5000), 1.0), (ref(5200), 2.0), (ref(4800), 2.0), (ref(5100), 3.0), (ref(400000), 3.0)]
    assert math.exp(pricing._weighted_log(neigh, "price_mid")) < 6000
    # The closest one stays even when it's the odd one out
    neigh[0] = (ref(400000), 0.5)
    neigh[4] = (ref(5000), 3.0)
    assert math.exp(pricing._weighted_log(neigh, "price_mid")) > 10000
