"""Pre-deploy checks for the land valuation. deploy.ps1 runs this and stops on failure.

    venv/Scripts/python scripts/validate_valuation.py

Needs only the service's own requirements (no pytest, no pyarrow). The same
checks run under pytest in tests/test_valuation.py.
"""

import ast
import sys
import tempfile
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import pricing  # noqa: E402
import reference  # noqa: E402

TODAY = date(2026, 12, 26)
# A lot worse than typical on every count, so M_site is at its 0.75 minimum
POOR_SITE = {
    "infrastructure_score": 1.0, "typhoon_risk": 5.0, "gdp_growth": 4.9, "population_growth": 1.3,
    "proximity_to_mall": 30.0, "proximity_to_school": 20.0, "proximity_to_hospital": 30.0, "distance_to_amenities": 30.0,
}
TYPICAL_SITE = {**POOR_SITE, "infrastructure_score": 5.5, "proximity_to_mall": 8.0, "proximity_to_school": 2.0, "proximity_to_hospital": 8.0, "distance_to_amenities": 3.0}
CABADBARAN = (9.1236, 125.5345)
BUTUAN = (8.9475, 125.5406)


def _index() -> reference.BirIndex:
    return reference.use_bir_index(reference.BIR_DB)


def check_artifact():
    bir = _index()
    assert bir.available, f"{reference.BIR_DB} is missing or unreadable. Run scripts/build_bir_index.py"
    assert int(bir.meta.get("rows", 0)) > 0, "BIR index has no rows"
    assert reference.load_macro() is not None, f"{reference.MACRO_FILE} is missing or malformed"


def check_cabadbaran_poblacion():
    bir = _index()
    raw = [r for r in bir.rows_for("cabadbaran") if r.zone_key == "poblacion 1 12"]
    assert raw, "No POBLACION 1-12 rows for Cabadbaran"
    assert all(r.area_source == "zone_label" for r in raw), "POBLACION 1-12 rows should be keyed by zone_label (barangay_name is null)"
    for brgy in ("Poblacion 1", "Poblacion 7", "Poblacion 12", "POBLACION 1-12"):
        hit = bir.lookup("Cabadbaran", brgy, land_class="residential")
        assert hit and hit["tier"] == "zone_label" and hit["area"] == "POBLACION 1-12", f"{brgy}: {hit}"
    assert bir.lookup("Cabadbaran", "Poblacion 13")["tier"] == "municipality", "Poblacion 13 is outside the 1-12 zone"


def check_normalization():
    bir = _index()
    names = ("Cabadbaran", "City of Cabadbaran", "Cabadbaran City", "  cabadbaran, ", "CITY OF CABADBARAN")
    assert len({reference.norm_place(n) for n in names}) == 1, "City names don't normalize to one key"
    values = {bir.lookup(n, "Poblacion 3", land_class="commercial")["value"] for n in names}
    assert len(values) == 1, f"Name variants gave different zonal values: {values}"


def check_butuan():
    bir = _index()
    res = bir.lookup("Butuan City", None, land_class="residential")
    com = bir.lookup("City of Butuan", None, land_class="commercial")
    assert res and com and res["land_group"] == "residential" and com["land_group"] == "commercial"
    assert com["value"] > res["value"] > 0, f"Butuan commercial {com['value']} should exceed residential {res['value']}"
    assert res["do_year"] == 2022 and res["do_ref"].startswith("DO "), res
    brgy = bir.lookup("Butuan", "Ambago", land_class="residential")
    assert brgy["tier"] == "barangay", brgy
    zone = bir.lookup("Butuan", "Agao", land_class="CR")
    assert zone["tier"] == "zone_label" and zone["classification"] == "CR", zone


def check_legal_floor():
    _index()
    cases = [
        ("Cabadbaran", "Poblacion 4", "residential", CABADBARAN),
        ("Cabadbaran", None, "agricultural", CABADBARAN),
        ("Butuan City", "Agao", "commercial", BUTUAN),
        ("Butuan City", None, "A1", BUTUAN),
        ("Butuan City", None, "industrial", (None, None)),
    ]
    for muni, brgy, cls, (lat, lon) in cases:
        for factors in (POOR_SITE, TYPICAL_SITE):
            r = pricing.estimate_price(factors, lat, lon, True, municipality=muni, barangay=brgy, land_class=cls, today=TODAY)
            z = r["bir_zonal_floor"]
            assert z, f"{muni} {cls}: no zonal value"
            assert r["price"] >= z and r["p10"] >= z and r["low"] >= z, f"{muni} {cls}: below the legal floor {z}: {r}"
            assert r["p10"] <= r["p50"] <= r["p90"], r
            assert 0 <= r["confidence_score"] <= 100
    # An old Department Order is grown forward, never below the floor
    m_time, m_econ = pricing.macro_multipliers("Caraga", 2010, TODAY)
    assert m_time > 1 and 0.9 <= m_econ <= 1.25


def _static(r: dict):
    assert r["bir_match_tier"] == "static_fallback" and r["bir_zonal_floor"] is None, r
    assert r["price"] > 0 and r["low"] <= r["price"] <= r["high"], r


def check_fallbacks():
    _index()
    _static(pricing.estimate_price(TYPICAL_SITE, 14.5547, 121.0244, True, municipality="Makati", today=TODAY))
    _static(pricing.estimate_price(TYPICAL_SITE, None, None, False, municipality="Nowhere", today=TODAY))
    with tempfile.TemporaryDirectory() as tmp:
        corrupt = Path(tmp) / "bir_zonal.sqlite"
        corrupt.write_bytes(b"this is not a database" * 100)
        for path in (Path(tmp) / "missing.sqlite", corrupt):
            reference.use_bir_index(path)
            _static(pricing.estimate_price(TYPICAL_SITE, *CABADBARAN, True, municipality="Cabadbaran", today=TODAY))
    _index()


def check_api_never_500():
    from fastapi.testclient import TestClient

    import main

    client = TestClient(main.app)
    body = {**TYPICAL_SITE, "lat": CABADBARAN[0], "lon": CABADBARAN[1], "measured": True, "municipality": "City of Cabadbaran", "barangay": "Poblacion 2"}
    legacy = ("predicted_price_sqm", "price_low", "price_high", "confidence", "comps", "category", "growth_score", "insights", "feature_analysis")
    added = main.VALUATION_KEYS
    with tempfile.TemporaryDirectory() as tmp:
        corrupt = Path(tmp) / "bad.sqlite"
        corrupt.write_bytes(b"\x00garbage" * 64)
        for path, tier in ((reference.BIR_DB, "zone_label"), (Path(tmp) / "missing.sqlite", "static_fallback"), (corrupt, "static_fallback")):
            reference.use_bir_index(path)
            for payload in (body, {**body, "municipality": "Atlantis"}, {k: v for k, v in body.items() if k not in ("lat", "lon")}):
                res = client.post("/predict", json=payload)
                assert res.status_code == 200, f"{path.name}: HTTP {res.status_code} {res.text[:200]}"
                data = res.json()
                missing = [k for k in (*legacy, *added) if k not in data]
                assert not missing, f"Response is missing {missing}"
            assert client.post("/predict", json=body).json()["bir_match_tier"] == tier
    _index()


# Modules that run in production and compute the price
RUNTIME_VALUATION = ("pricing.py", "reference.py")
NETWORK_OR_HEAVY = {"pyarrow", "pandas", "duckdb", "httpx", "requests", "urllib", "aiohttp", "socket", "http"}


def check_no_paid_apis_or_pyarrow():
    for name in RUNTIME_VALUATION:
        tree = ast.parse((ROOT / name).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            mods = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""] if isinstance(node, ast.ImportFrom) else []
            for m in mods:
                assert m.split(".")[0] not in NETWORK_OR_HEAVY, f"{name} imports {m}: valuation must be offline and stdlib-only"
    reqs = (ROOT / "requirements.txt").read_text(encoding="utf-8").lower()
    for pkg in ("pyarrow", "pandas", "duckdb"):
        assert pkg not in reqs, f"requirements.txt pulls in {pkg}; keep it in requirements-etl.txt"
    assert "requirements-etl" not in (ROOT / "Dockerfile").read_text(encoding="utf-8"), "The image must not install ETL requirements"
    import main  # noqa: F401  (loads every runtime module)

    assert "pyarrow" not in sys.modules, "pyarrow was imported at runtime"


CHECKS = [
    check_artifact,
    check_cabadbaran_poblacion,
    check_normalization,
    check_butuan,
    check_legal_floor,
    check_fallbacks,
    check_api_never_500,
    check_no_paid_apis_or_pyarrow,
]


def main() -> int:
    failed = 0
    for check in CHECKS:
        try:
            check()
            print(f"PASS  {check.__name__}")
        except Exception as e:
            failed += 1
            print(f"FAIL  {check.__name__}: {type(e).__name__}: {e}")
    print(f"\n{len(CHECKS) - failed}/{len(CHECKS)} valuation checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
