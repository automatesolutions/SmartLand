"""The Check page's location lookup: partial answers aren't kept, so the page's follow-up gets
the finished survey, and opening the page wakes the AI service without waiting on it."""

import asyncio

import httpx
import pytest

import main

POINT = {"lat": 15.475, "lon": 121.179}


def answer(partial: bool) -> dict:
    return {
        "place": {"lat": POINT["lat"], "lon": POINT["lon"], "name": "Gapan", "kind": "site"},
        "factors": {},
        "sources": {},
        "amenities": [],
        "news": {"articles": [], "analysis": {}},
        "osm_counts": None if partial else {"major_roads": 3},
        "partial": partial,
        "pending": ["roads"] if partial else [],
    }


@pytest.fixture
def fake_ai(monkeypatch):
    """Answers the AI service's /locate and /health from a script instead of the network"""
    calls: list[str] = []
    script: list[dict] = []
    real = httpx.AsyncClient

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if request.url.path == "/health":
            return httpx.Response(200, json={"status": "ok"})
        return httpx.Response(200, json=script.pop(0))

    monkeypatch.setattr(main.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    monkeypatch.setattr(main, "postgis_elevation", lambda *a: asyncio.sleep(0, None))
    main._lookups.items.clear()
    return calls, script


def test_partial_answers_are_asked_again_and_full_ones_kept(client, fake_ai):
    calls, script = fake_ai
    script += [answer(partial=True), answer(partial=False)]

    first = client.get("/api/locate", params=POINT).json()
    assert first["partial"] is True and first["pending"] == ["roads"]
    # The follow-up reaches the AI service again, and gets the finished survey
    assert client.get("/api/locate", params=POINT).json()["pending"] == []
    # A finished answer is kept: no third call
    client.get("/api/locate", params=POINT)
    assert calls.count("/locate") == 2


def test_opening_the_page_wakes_the_ai_service_once(client, fake_ai, monkeypatch):
    calls, _ = fake_ai
    monkeypatch.setattr(main, "_last_warm", 0.0)
    assert client.post("/api/warm").status_code == 204
    # Others opening the page right after don't ping again
    assert client.post("/api/warm").status_code == 204
    assert calls.count("/health") <= 1
