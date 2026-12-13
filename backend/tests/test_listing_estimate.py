"""SmartLand's estimate next to a listing's asking price"""

import httpx

import main
from tests.conftest import LISTING

LOCATED = {
    "place": {"lat": 13.94, "lon": 121.16, "kind": "site"},
    "factors": {"infrastructure_score": 7, "typhoon_risk": 5},
    "sources": {"infrastructure_score": "openstreetmap"},
    "news": {"articles": [{"title": "New road opens"}]},
    "osm_counts": {},
    "partial": False,
}


def post(client, person) -> str:
    res = client.post("/api/listings", json=LISTING, headers=person("seller@example.com").headers)
    assert res.status_code == 201, res.text
    return res.json()["id"]


def test_estimate_uses_the_pin_and_is_cached(client, person, monkeypatch):
    lid = post(client, person)
    sent = []

    async def locate(query=None, lat=None, lon=None):
        assert (lat, lon) == (LISTING["lat"], LISTING["lon"])
        return LOCATED

    async def predict(payload):
        sent.append(payload)
        return {"predicted_price_sqm": 900, "price_low": 700, "price_high": 1100, "confidence": "medium", "growth_score": 60}

    monkeypatch.setattr(main, "ai_locate", locate)
    monkeypatch.setattr(main, "ai_predict", predict)
    main._lookups.items.clear()
    res = client.get(f"/api/listings/{lid}/estimate")
    assert res.status_code == 200
    assert res.json() == {"predicted_price_sqm": 900, "price_low": 700, "price_high": 1100, "confidence": "medium"}
    assert sent[0]["measured"] is True and sent[0]["news_text"] == "New road opens"
    client.get(f"/api/listings/{lid}/estimate")
    assert len(sent) == 1


def test_slow_pricing_says_so(client, person, monkeypatch):
    lid = post(client, person)

    async def slow(*a, **k):
        raise httpx.ReadTimeout("slow")

    monkeypatch.setattr(main, "ai_locate", slow)
    main._lookups.items.clear()
    res = client.get(f"/api/listings/{lid}/estimate")
    assert res.status_code == 504
    assert res.json()["detail"] == main.SLOW_DETAIL


def test_missing_listing(client):
    assert client.get("/api/listings/nope/estimate").status_code == 404
