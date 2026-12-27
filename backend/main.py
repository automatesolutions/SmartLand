import asyncio
import hashlib
import html
import json
import os
import re
import time
from collections import OrderedDict
from datetime import datetime, timedelta, timezone
from typing import Literal
from urllib.parse import quote

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, model_validator
from loguru import logger
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
import motor.motor_asyncio
import asyncpg
import jwt
import httpx

import business
import calls
import capture
import db
import calls_repo
import meetings
import team_files
import team_files_repo
import crm
import crm_repo
import listing_rules
import orgs_repo
import performance
import performance_repo
import permissions
import photo_verify
import storage
import store
import videos
import workspace
from deps import authenticate, is_admin, issue_token, limiter, optional_user, require_admin

load_dotenv()

AI_SERVICE_URL = os.getenv("AI_SERVICE_URL", "http://localhost:8002/predict")
AI_BASE_URL = re.sub(r"/predict/?$", "", AI_SERVICE_URL)

app = FastAPI()

# Logging setup
logger.add("error.log", level="ERROR")
logger.add("combined.log", level="INFO")

# CORS Middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=[os.getenv("CORS_ORIGIN", "*")],  # Restrict in production
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# Rate limiting (deps.limiter)
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

# Business accounts (business.py)
app.include_router(business.router)
# CRM: inquiries, leads, and buyer messages (crm.py)
app.include_router(crm.router)
# Team workspace: channels, DMs, mentions, and tasks (workspace.py)
app.include_router(workspace.router)
# Listing visits by source, and the performance page (performance.py)
app.include_router(performance.router)
# Walkthrough videos on listings, stored in R2 (videos.py)
app.include_router(videos.router)
# SmartLand's camera: passes for "Taken in SmartLand" photos and videos (capture.py)
app.include_router(capture.router)
# Huddles and live tours over LiveKit (calls.py)
app.include_router(calls.router)
# Files in team chat (team_files.py), and calls booked with buyers (meetings.py)
app.include_router(team_files.router)
app.include_router(meetings.router)


# Database Connections -------------------------------------------------------

async def connect_databases():
    app.state.mongo_db = None
    try:
        mongo_client = motor.motor_asyncio.AsyncIOMotorClient(os.getenv("MONGODB_URI", "mongodb://localhost:27017"), serverSelectionTimeoutMS=2000)
        await mongo_client.admin.command("ping")
        app.state.mongo_db = mongo_client["smartland"]
        logger.info("MongoDB connected")
    except Exception as e:
        # Agency contacts are optional; reports still work without them
        logger.warning(f"MongoDB unavailable, agency contacts disabled: {e}")

    app.state.pg_pool = None
    try:
        app.state.pg_pool = await asyncpg.create_pool(
            os.getenv("POSTGRES_URI", "postgresql://postgres:password@localhost:5432/smartland_geo"), timeout=3, min_size=1, max_size=4
        )
        logger.info("PostgreSQL connected")
    except Exception as e:
        logger.warning(f"PostgreSQL unavailable, using Open-Meteo elevation instead of PostGIS: {e}")


@app.on_event("startup")
async def startup_event():
    await connect_databases()
    # Data Privacy Act of 2012: clear contact details of leads closed over 2 years ago
    try:
        cleared = crm_repo.purge_expired()
        if cleared:
            logger.info(f"Cleared contact details of {cleared} old leads")
    except Exception as e:
        logger.warning(f"Lead cleanup failed: {e}")
    try:
        performance_repo.purge_old()
    except Exception as e:
        logger.warning(f"Visit cleanup failed: {e}")
    try:
        videos.clear_stale()
    except Exception as e:
        logger.warning(f"Video cleanup failed: {e}")
    try:
        calls.tidy()
        calls_repo.purge_old()
    except Exception as e:
        logger.warning(f"Call cleanup failed: {e}")
    try:
        team_files_repo.clear_unsent()
    except Exception as e:
        logger.warning(f"Team file cleanup failed: {e}")


# Pydantic Models for Validation ---------------------------------------------

class AnalyzeData(BaseModel):
    distance_to_amenities: float = 0
    population_growth: float = 0
    gdp_growth: float = 0
    infrastructure_score: float = 0
    typhoon_risk: float = 0
    proximity_to_mall: float = 5
    proximity_to_school: float = 3
    proximity_to_hospital: float = 4
    news_text: str = ""


class AnalyzeRequest(BaseModel):
    location: str
    data: AnalyzeData
    # From /api/locate. When missing, the backend looks the location up itself.
    place: dict | None = None
    amenities: list[dict] = []
    news_articles: list[dict] = []
    measured: bool = False


class Credentials(BaseModel):
    email: str = Field(min_length=3, max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    password: str = Field(min_length=8, max_length=200)
    name: str | None = Field(default=None, max_length=80)


class ReportBody(BaseModel):
    id: str = Field(min_length=1, max_length=64)
    createdAt: str
    input: dict
    result: dict


# Location data --------------------------------------------------------------

# How long people wait on the AI service before getting what's ready. Map data
# keeps loading in the AI service after this, so asking again soon gets more.
LOOKUP_TIMEOUT = 25
SLOW_DETAIL = "The map service is slow right now. Try again in a minute."


class TTLCache:
    """A small in-memory cache whose entries expire. Repeat lookups for the same
    place (every report view, every pin moved back) skip the AI service."""

    def __init__(self, max_items: int = 2000):
        self.items: OrderedDict = OrderedDict()
        self.max_items = max_items

    def get(self, key):
        hit = self.items.get(key)
        if hit is None:
            return None
        expires, value = hit
        if expires < time.monotonic():
            self.items.pop(key, None)
            return None
        self.items.move_to_end(key)
        return value

    def set(self, key, value, ttl: float) -> None:
        self.items[key] = (time.monotonic() + ttl, value)
        self.items.move_to_end(key)
        while len(self.items) > self.max_items:
            self.items.popitem(last=False)


HOUR = 3600
_lookups = TTLCache()


def _point(lat: float, lon: float) -> tuple[float, float]:
    # About a metre: the same pin, not a different lot
    return round(lat, 5), round(lon, 5)


async def ai_locate(query: str | None = None, lat: float | None = None, lon: float | None = None) -> dict | None:
    params = {"lat": lat, "lon": lon} if lat is not None and lon is not None else {"q": query}
    key = ("locate", *_point(lat, lon)) if "lat" in params else ("locate", (query or "").strip().lower())
    cached = _lookups.get(key)
    if cached is not None:
        return cached
    async with httpx.AsyncClient(timeout=LOOKUP_TIMEOUT) as client:
        res = await client.get(f"{AI_BASE_URL}/locate", params=params)
    if res.status_code == 404:
        return None
    res.raise_for_status()
    located = res.json()
    # Without OpenStreetMap's survey (or with news or elevation skipped for
    # time) the answer is partly estimates. It isn't kept, so the Check page's
    # follow-up lookup reaches the AI service, which has the survey by then.
    complete = located.get("osm_counts") is not None and not located.get("partial")
    if complete:
        _lookups.set(key, located, HOUR)
    return located


_last_warm = 0.0
# Held so the ping isn't dropped before it finishes
_warming: set = set()


async def _ping_ai() -> None:
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            await client.get(f"{AI_BASE_URL}/health")
    except httpx.HTTPError:
        pass


async def postgis_elevation(lat: float, lon: float) -> float | None:
    """Elevation from the 30 m DEM loaded by ai-microservice/etl/import_geodata.py"""
    if app.state.pg_pool is None:
        return None
    try:
        async with app.state.pg_pool.acquire() as conn:
            value = await conn.fetchval(
                """SELECT ST_Value(rast, pt) FROM ph.dem30, ST_SetSRID(ST_MakePoint($1, $2), 4326) AS pt
                   WHERE ST_Intersects(rast, pt) LIMIT 1""",
                lon,
                lat,
            )
        return float(value) if value is not None else None
    except Exception as e:
        logger.warning(f"PostGIS elevation lookup failed: {e}")
        return None


async def get_agency(place: dict) -> dict | None:
    if app.state.mongo_db is None:
        return None
    names = [n for n in (place.get("locality"), place.get("name")) if n]
    try:
        return await app.state.mongo_db.agencies.find_one({"location": {"$in": names}}, {"_id": 0}, max_time_ms=2000)
    except Exception as e:
        logger.warning(f"Agency lookup skipped: {e}")
        return None


def offices_for(place: dict) -> list[dict]:
    """Where to verify a lot in this place. The same offices exist in every city and town."""
    town = place.get("locality") or place.get("name") or "the city or town"
    province = place.get("province") or town
    # `kind` matches the keys of the AI service's /offices lookup
    return [
        {"kind": "assessor", "name": f"{town} Assessor's Office", "purpose": "Tax declaration and the assessed value of the lot"},
        {"kind": "bir", "name": f"BIR Revenue District Office for {town}", "purpose": "Zonal value, the government's minimum value for taxes"},
        {"kind": "registry", "name": f"Registry of Deeds, {province}", "purpose": "Certified true copy of the title, to check the owner and any liens"},
        {"kind": "planning", "name": f"{town} Planning and Development Office", "purpose": "Zoning, and whether the lot can be built on"},
    ]


@app.get("/api/offices")
@limiter.limit("60/15minute")
async def office_locations(
    request: Request,
    town: str = Query(min_length=2, max_length=100),
    province: str | None = Query(default=None, max_length=100),
    lat: float = Query(ge=4.2, le=21.5),
    lon: float = Query(ge=116.0, le=127.0),
):
    """Map positions for the offices in a report. Each search waits on Nominatim's
    one-request-per-second limit, so the first lookup for a town takes a few seconds."""
    params = {"town": town, "lat": lat, "lon": lon}
    if province:
        params["province"] = province
    key = ("offices", town.lower(), (province or "").lower(), *_point(lat, lon))
    cached = _lookups.get(key)
    if cached is not None:
        return cached
    try:
        async with httpx.AsyncClient(timeout=LOOKUP_TIMEOUT) as client:
            res = await client.get(f"{AI_BASE_URL}/offices", params=params)
        res.raise_for_status()
        found = res.json()
        # A partial answer skipped some searches; the next view tries them again
        if not found.get("partial"):
            _lookups.set(key, found, 24 * HOUR)
        return found
    except httpx.TimeoutException:
        logger.warning("Timed out in /api/offices")
        raise HTTPException(status_code=504, detail=SLOW_DETAIL)
    except httpx.HTTPError as e:
        logger.error(f"Error in /api/offices: {e}")
        raise HTTPException(status_code=502, detail="Location service unavailable")


@app.get("/api/nearby")
@limiter.limit("60/15minute")
async def nearby_places(
    request: Request,
    lat: float = Query(ge=4.2, le=21.5),
    lon: float = Query(ge=116.0, le=127.0),
):
    """Everyday places around a report's lot: hospitals, supermarkets, malls, and popular chains."""
    key = ("nearby", *_point(lat, lon))
    cached = _lookups.get(key)
    if cached is not None:
        return cached
    try:
        # The AI service answers with what's ready within about 15 s (partial: true)
        async with httpx.AsyncClient(timeout=LOOKUP_TIMEOUT) as client:
            res = await client.get(f"{AI_BASE_URL}/nearby", params={"lat": lat, "lon": lon})
        if res.status_code == 503:
            raise HTTPException(status_code=503, detail="Map data unavailable")
        res.raise_for_status()
        found = res.json()
        if not found.get("partial"):
            _lookups.set(key, found, HOUR)
        return found
    except httpx.TimeoutException:
        logger.warning("Timed out in /api/nearby")
        raise HTTPException(status_code=504, detail=SLOW_DETAIL)
    except httpx.HTTPError as e:
        logger.error(f"Error in /api/nearby: {e}")
        raise HTTPException(status_code=502, detail="Location service unavailable")


@app.get("/api/locate")
# Higher than analyze: every move of the map pin is one lookup
@limiter.limit("150/15minute")
async def locate(
    request: Request,
    q: str | None = Query(default=None, min_length=2, max_length=200),
    lat: float | None = Query(default=None, ge=4.2, le=21.5),
    lon: float | None = Query(default=None, ge=116.0, le=127.0),
):
    if not q and (lat is None or lon is None):
        raise HTTPException(status_code=422, detail="Send a place name, or lat and lon")
    try:
        located = await ai_locate(q, lat, lon)
    except httpx.TimeoutException:
        logger.warning("Timed out in /api/locate")
        raise HTTPException(status_code=504, detail=SLOW_DETAIL)
    except httpx.HTTPError as e:
        logger.error(f"Error in /api/locate: {e}")
        raise HTTPException(status_code=502, detail="Location service unavailable")
    if located is None:
        raise HTTPException(status_code=404, detail="Place not found")
    place = located["place"]
    elevation = await postgis_elevation(place["lat"], place["lon"])
    if elevation is not None:
        place["elevation_m"], place["elevation_source"] = round(elevation, 1), "postgis"
    elif place.get("elevation_m") is not None:
        place["elevation_source"] = "open-meteo"
    return located


# API Endpoint: Analyze location ----------------------------------------------

@app.post("/api/analyze")
# The Check page asks for a live estimate each time the pin or a value settles
@limiter.limit("300/15minute")
async def analyze(request: Request, body: AnalyzeRequest, user: dict | None = Depends(optional_user)):
    try:
        place = body.place
        if place is None:
            located = await ai_locate(body.location)
            place = located["place"] if located else None

        payload = body.data.model_dump()
        if place:
            payload.update(lat=place["lat"], lon=place["lon"], place_kind=place.get("kind", "site"), measured=body.measured, **bir_names(place))

        async with httpx.AsyncClient(timeout=30) as client:
            ai_response = await client.post(AI_SERVICE_URL, json=payload)
            ai_response.raise_for_status()
            ai_data = ai_response.json()

        report = {
            "location": body.location,
            "category": ai_data.get("category"),
            "predicted_price_sqm": ai_data.get("predicted_price_sqm"),
            "price_low": ai_data.get("price_low"),
            "price_high": ai_data.get("price_high"),
            "confidence": ai_data.get("confidence"),
            "comps": ai_data.get("comps", []),
            # BIR zonal valuation: floor, Department Order, match level, multipliers, p10/p50/p90, 0-100 score
            "valuation": {k: ai_data.get(k) for k in VALUATION_KEYS},
            "growth_score": ai_data.get("growth_score"),
            "insights": ai_data.get("insights"),
            "news_analysis": ai_data.get("news_analysis"),
            "news_articles": body.news_articles[:8],
            "feature_analysis": ai_data.get("feature_analysis"),
            "agency": await get_agency(place) if place else None,
            "offices": offices_for(place) if place else [],
            "geo_data": {**place, "amenities": body.amenities[:8]} if place else {},
        }

        logger.info(f"Generated report for {body.location} ({'user ' + user['id'] if user else 'guest'})")
        return report
    except httpx.TimeoutException:
        logger.warning("Timed out in /api/analyze")
        raise HTTPException(status_code=504, detail=SLOW_DETAIL)
    except Exception as e:
        logger.error(f"Error in /api/analyze: {e}")
        raise HTTPException(status_code=500, detail="Internal server error")


# Accounts --------------------------------------------------------------------

@app.post("/api/auth/register")
@limiter.limit("10/15minute")
def register(request: Request, body: Credentials):
    user = store.create_user(body.email, body.password, (body.name or "").strip() or None)
    if user is None:
        raise HTTPException(status_code=409, detail="An account with this email already exists")
    return {"token": issue_token(user), "user": {**user, "is_admin": is_admin(user)}}


@app.post("/api/auth/login")
@limiter.limit("20/15minute")
def login(request: Request, body: Credentials):
    user = store.authenticate(body.email, body.password)
    if user is None:
        raise HTTPException(status_code=401, detail="Wrong email or password")
    return {"token": issue_token(user), "user": {**user, "is_admin": is_admin(user)}}


# "Sign in with Google": an OAuth client ID of type "Web application" from
# Google Cloud Console, with the site's address under Authorized JavaScript origins
GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID", "").strip()
GOOGLE_ISSUERS = {"accounts.google.com", "https://accounts.google.com"}
# Google's signing keys, fetched once and cached; they rotate every few days
_google_keys = jwt.PyJWKClient("https://www.googleapis.com/oauth2/v3/certs", cache_keys=True, lifespan=6 * 3600)


class GoogleCredential(BaseModel):
    credential: str = Field(min_length=20, max_length=4096)


@app.get("/api/auth/config")
async def auth_config():
    """Which sign-in methods this server offers"""
    return {"google_client_id": GOOGLE_CLIENT_ID or None}


@app.post("/api/auth/google")
@limiter.limit("30/15minute")
def google_sign_in(request: Request, body: GoogleCredential):
    """Signs in with the ID token Google's sign-in button or One Tap returns.
    The token's signature, audience, issuer, expiry, and verified email are all
    checked before anyone is signed in."""
    if not GOOGLE_CLIENT_ID:
        raise HTTPException(status_code=404, detail="Google sign-in isn't set up on this server")
    try:
        key = _google_keys.get_signing_key_from_jwt(body.credential)
        # Two minutes of leeway: a PC clock a few seconds behind Google's would
        # otherwise see a fresh token as issued in the future
        claims = jwt.decode(body.credential, key.key, algorithms=["RS256"], audience=GOOGLE_CLIENT_ID, leeway=120)
    except (jwt.PyJWTError, jwt.PyJWKClientError) as e:
        logger.warning(f"Rejected Google credential: {e}")
        raise HTTPException(status_code=401, detail="Google sign-in didn't go through. Try again.")
    if claims.get("iss") not in GOOGLE_ISSUERS or not claims.get("sub"):
        raise HTTPException(status_code=401, detail="Google sign-in didn't go through. Try again.")
    if not claims.get("email") or not claims.get("email_verified"):
        raise HTTPException(status_code=401, detail="This Google account has no verified email.")
    user = store.google_user(claims["sub"], claims["email"], (claims.get("name") or "").strip() or None)
    return {"token": issue_token(user), "user": {**user, "is_admin": is_admin(user)}}


@app.get("/api/auth/me")
async def me(user: dict = Depends(authenticate)):
    return {**user, "is_admin": is_admin(user)}


# Saved reports ---------------------------------------------------------------

@app.get("/api/reports")
async def list_reports(user: dict = Depends(authenticate)):
    return store.list_reports(user["id"])


@app.put("/api/reports/{report_id}", status_code=204)
async def put_report(report_id: str, body: ReportBody, user: dict = Depends(authenticate)):
    if body.id != report_id:
        raise HTTPException(status_code=400, detail="Report id does not match the URL")
    store.put_report(user["id"], body.model_dump())
    return Response(status_code=204)


@app.delete("/api/reports/{report_id}", status_code=204)
async def delete_report(report_id: str, user: dict = Depends(authenticate)):
    store.delete_report(user["id"], report_id)
    return Response(status_code=204)


@app.post("/api/reports/{report_id}/share")
async def share_report(report_id: str, user: dict = Depends(authenticate)):
    token = store.share_report(user["id"], report_id)
    if token is None:
        raise HTTPException(status_code=404, detail="Save the report before you share it")
    return {"token": token}


@app.delete("/api/reports/{report_id}/share", status_code=204)
async def unshare_report(report_id: str, user: dict = Depends(authenticate)):
    store.unshare_report(user["id"], report_id)
    return Response(status_code=204)


@app.get("/api/shared/{token}")
async def shared_report(token: str):
    report = store.shared_report(token)
    if report is None:
        raise HTTPException(status_code=404, detail="This link was turned off or never existed")
    return report


# Listings -------------------------------------------------------------------

ListingCategory = Literal[
    "farm_lot", "house_sale", "house_rent", "land_lease", "commercial_sale", "warehouse_lease", "beach", "foreclosure"
]
DocumentType = Literal["title", "rights", "tax_declaration", "tax_clearance", "survey_plan", "other"]

# Uploaded files are kept by storage.py: a local folder (UPLOAD_DIR) or a
# Cloud Storage bucket (STORAGE_BUCKET). See README.md.
class ListingIn(BaseModel):
    category: ListingCategory
    title: str = Field(min_length=5, max_length=120)
    description: str = Field(default="", max_length=4000)
    # Whole pesos: the asking price, or the monthly rent for rentals and leases
    price: int = Field(gt=0, le=100_000_000_000)
    lot_sqm: float | None = Field(default=None, gt=0, le=100_000_000)
    floor_sqm: float | None = Field(default=None, gt=0, le=10_000_000)
    lat: float = Field(ge=4.2, le=21.5)
    lon: float = Field(ge=116.0, le=127.0)
    place: str = Field(min_length=2, max_length=200)
    town: str | None = Field(default=None, max_length=100)
    province: str | None = Field(default=None, max_length=100)
    seller_type: Literal["owner", "broker", "developer", "bank"]
    prc_license: str | None = Field(default=None, pattern=r"^\d{4,10}$")
    contact_name: str = Field(min_length=2, max_length=80)
    contact_phone: str = Field(pattern=r"^[0-9+()\-\s]{7,20}$")
    # The fields this category asks for (listing_rules.CATEGORIES)
    details: dict = Field(default_factory=dict)
    # The seller confirms they own the property or may sell it for the owner
    authorized: bool
    # Sale listings only: "attached" when the land title or proof of rights comes
    # with the listing, "none" when the seller confirms they have none to show
    title_status: Literal["attached", "none"] | None = None
    # Post for a business account you're on. None posts as yourself.
    org_id: str | None = Field(default=None, max_length=40)

    @model_validator(mode="after")
    def check(self):
        if not self.authorized:
            raise ValueError("Confirm that you own this property or are authorized to sell it")
        if self.seller_type == "broker" and not self.prc_license:
            raise ValueError("Brokers must give their PRC license number")
        if listing_rules.is_rent(self.category):
            self.title_status = None
        elif self.title_status is None:
            raise ValueError("Attach the land title or proof of rights, or confirm that you have none to show.")
        needs = listing_rules.required_areas(self.category)
        if needs["lot_sqm"] and not self.lot_sqm:
            raise ValueError("Enter the lot area.")
        if needs["floor_sqm"] and not self.floor_sqm:
            raise ValueError("Enter the floor area.")
        self.details = listing_rules.validate_details(self.category, self.details)
        return self


class ListingChange(BaseModel):
    status: Literal["active", "sold"] | None = None
    price: int | None = Field(default=None, gt=0, le=100_000_000_000)


class Review(BaseModel):
    status: Literal["verified", "rejected"]
    note: str | None = Field(default=None, max_length=500)


def _doc_view(doc: dict, private: bool) -> dict:
    """What anyone sees about a document: its kind, review status, and
    fingerprint. Never the file. The owner and reviewers also see the file name
    and the reviewer's note."""
    view = {k: doc[k] for k in ("id", "type", "status", "sha256", "size", "uploaded_at", "reviewed_at")}
    if private:
        view.update(filename=doc["filename"], mime=doc["mime"], review_note=doc["review_note"])
    return view


def _photo_view(photo: dict) -> dict:
    return {
        "id": photo["id"],
        "alt": photo["alt"],
        "url": f"/api/listings/{photo['listing_id']}/photos/{photo['id']}",
        "proof": capture.proof(photo),
        "verification": _photo_verification(photo),
    }


def _photo_verification(photo: dict) -> dict | None:
    """What buyers see of a photo's checks: tier, score, every deduction, distance to the pin,
    EXIF, and the duplicate check. Never the raw EXIF or GPS, which stay in the private bundle.
    None for photos added before the checks existed."""
    if not photo.get("evidence"):
        return None
    e = json.loads(photo["evidence"])
    found = e.get("exif_findings") or {}
    exif_status = "edited" if found.get("edited") else "stripped" if found.get("stripped") else "stale" if found.get("stale") or found.get("future") else "intact"
    distance = e.get("distance_to_pin_m")
    return {
        "tier": e["trust_tier"],
        "score": e["photo_trust_score"],
        **_subscores(e),
        "flags": e["flags"],
        "capture_mode": e["capture_mode"],
        "captured_at": e.get("captured_at"),
        "distance_to_pin_m": round(distance) if distance is not None else None,
        "accuracy_m": round(e["accuracy_m"]) if e.get("accuracy_m") is not None else None,
        "exif_status": exif_status,
        "camera": " ".join(v for v in ((e.get("exif") or {}).get("make"), (e.get("exif") or {}).get("model")) if v) or None,
        "duplicate": bool(e.get("duplicate_listing_ids")),
    }


def _subscores(evidence: dict) -> dict:
    """location_score and integrity_score as sealed, or worked out from the flags for photos
    sealed before the subscores existed"""
    if "location_score" in evidence and "integrity_score" in evidence:
        return {k: evidence[k] for k in ("location_score", "integrity_score")}
    return listing_rules.split_scores(evidence.get("flags") or [])


def _org_view(org: dict | None) -> dict | None:
    """The business account a listing was posted for, as buyers see it"""
    if org is None or org["kind"] == "personal":
        return None
    return {k: org[k] for k in ("id", "name", "kind", "prc_license")}


def _with_trust(
    listing: dict, viewer: dict | None = None, phone: bool = True, photos: list[dict] | None = None, orgs: dict[str, dict] | None = None
) -> dict:
    docs = store.list_documents(listing["id"])
    private = listing.get("mine") or is_admin(viewer)
    cred = listing_rules.credibility(listing, docs)
    if photos is None:
        photos = store.list_photos(listing["id"])
    out = {
        **listing,
        "documents": [_doc_view(d, private) for d in docs],
        "credibility": cred,
        "title_state": listing_rules.title_state(cred),
        "photos": [_photo_view(p) for p in photos],
    }
    org_id = listing.get("org_id")
    if orgs is None:
        orgs = orgs_repo.orgs_by_id([org_id]) if org_id else {}
    out["org"] = _org_view(orgs.get(org_id)) if org_id else None
    if not phone:
        # Search results leave out phone numbers, so the list can't be harvested for contacts
        out.pop("contact_phone", None)
    return out


def _sniff(head: bytes) -> str | None:
    """The real file type from its first bytes, whatever the browser claimed"""
    if head.startswith(b"%PDF-"):
        return "application/pdf"
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    return None


@app.get("/api/listings/schema")
async def listing_schema():
    """The fields each kind of listing asks for, and the documents that back one up"""
    return {
        "categories": listing_rules.CATEGORIES,
        "documents": listing_rules.DOCUMENTS,
        "scoring": listing_rules.SCORING,
        "max_document_mb": listing_rules.MAX_DOCUMENT_BYTES // (1024 * 1024),
        "document_types": list(listing_rules.ALLOWED_TYPES),
        "max_photo_mb": listing_rules.MAX_PHOTO_BYTES // (1024 * 1024),
        "max_photos": listing_rules.MAX_PHOTOS,
        "photo_types": list(listing_rules.PHOTO_TYPES),
        "video": videos.config(),
    }


@app.get("/api/listings")
async def search_listings(
    lat: float = Query(ge=4.2, le=21.5),
    lon: float = Query(ge=116.0, le=127.0),
    radius_km: float = Query(default=25, gt=0, le=100),
    category: ListingCategory | None = None,
):
    """Active listings near a point, nearest first, with the count per category"""
    found = store.listings_near(lat, lon, radius_km, category)
    photos = store.photos_for([x["id"] for x in found["listings"]])
    orgs = orgs_repo.orgs_by_id([x["org_id"] for x in found["listings"]])
    return {
        **found,
        "radius_km": radius_km,
        "listings": [_with_trust(x, phone=False, photos=photos.get(x["id"], []), orgs=orgs) for x in found["listings"]],
    }


@app.get("/api/listings/mine")
async def my_listings(user: dict = Depends(authenticate)):
    return [_with_trust(x, user) for x in store.user_listings(user["id"])]


@app.get("/api/listings/{listing_id}")
async def get_listing(listing_id: str, user: dict | None = Depends(optional_user)):
    listing = store.get_listing(listing_id, user["id"] if user else None)
    if listing is None:
        raise HTTPException(status_code=404, detail="This listing was removed or never existed")
    # The org's owner and admins manage its listings like their own
    if user and not listing["mine"] and listing.get("org_id"):
        listing["mine"] = permissions.may(user, "listing.edit_any", listing["org_id"])
    # The seller's number isn't in the page: buyers ask for it with /phone, so
    # listings can't be scraped into a contact list
    out = _with_trust(listing, user, phone=bool(listing["mine"]))
    out["videos"] = videos.views(listing_id)
    # The seller's team, and reviewers who take down what breaks the rules
    out["can_remove_videos"] = bool(listing["mine"] or is_admin(user))
    if listing["mine"]:
        out["video_space_left_mb"] = videos.space_left_mb(user["id"])
    return out


@app.get("/api/listings/{listing_id}/phone")
@limiter.limit("30/hour")
async def listing_phone(request: Request, listing_id: str, user: dict = Depends(authenticate)):
    """The seller's phone number, for signed-in people only and a limited number
    of times an hour. Sold or paused listings don't give it out."""
    listing = store.get_listing(listing_id, user["id"])
    if listing is None:
        raise HTTPException(status_code=404, detail="This listing was removed or never existed")
    if listing["status"] != "active" and not listing["mine"]:
        raise HTTPException(status_code=404, detail="This listing isn't taking calls")
    return {"phone": listing["contact_phone"]}


VALUATION_KEYS = ("p10", "p50", "p90", "bir_zonal_floor", "bir_do_ref", "bir_do_year", "bir_match_tier", "bir_match", "multipliers", "confidence_score")


def bir_names(place: dict) -> dict:
    """The place names the AI service needs to look up the BIR zonal value"""
    return {"municipality": place.get("locality"), "barangay": place.get("barangay"), "province": place.get("province")}


async def ai_predict(payload: dict) -> dict:
    async with httpx.AsyncClient(timeout=LOOKUP_TIMEOUT) as client:
        res = await client.post(AI_SERVICE_URL, json=payload)
    res.raise_for_status()
    return res.json()


@app.get("/api/listings/{listing_id}/estimate")
@limiter.limit("120/15minute")
async def listing_estimate(request: Request, listing_id: str):
    """SmartLand's land price for the listing's pin, to sit next to the asking
    price. The same lookup and model as the Check page, with the found values."""
    listing = store.get_listing(listing_id)
    if listing is None:
        raise HTTPException(status_code=404, detail="This listing was removed or never existed")
    key = ("estimate", *_point(listing["lat"], listing["lon"]))
    cached = _lookups.get(key)
    if cached is not None:
        return cached
    try:
        located = await ai_locate(lat=listing["lat"], lon=listing["lon"])
        if located is None:
            raise HTTPException(status_code=404, detail="There's no land data for this pin")
        place = located["place"]
        payload = {
            **located["factors"],
            "news_text": ". ".join(a["title"] for a in located["news"]["articles"]),
            "lat": place["lat"],
            "lon": place["lon"],
            "place_kind": place.get("kind", "site"),
            "measured": "openstreetmap" in located["sources"].values(),
            **bir_names(place),
        }
        ai = await ai_predict(payload)
    except httpx.TimeoutException:
        logger.warning("Timed out in /api/listings/estimate")
        raise HTTPException(status_code=504, detail=SLOW_DETAIL)
    except httpx.HTTPError as e:
        logger.error(f"Error in /api/listings/estimate: {e}")
        raise HTTPException(status_code=502, detail="Pricing service unavailable")
    found = {k: ai.get(k) for k in ("predicted_price_sqm", "price_low", "price_high", "confidence")}
    complete = located.get("osm_counts") is not None and not located.get("partial")
    _lookups.set(key, found, HOUR if complete else 120)
    return found


@app.get("/api/listings/{listing_id}/record")
async def listing_record(listing_id: str):
    """Every change to the listing in order, each with its fingerprint, and
    whether the chain of fingerprints is still intact"""
    if store.get_listing(listing_id) is None:
        raise HTTPException(status_code=404, detail="This listing was removed or never existed")
    events = store.listing_events(listing_id)
    return {"intact": listing_rules.verify_chain(events, listing_rules.audit_secret()), "events": events}


@app.post("/api/listings", status_code=201)
@limiter.limit("20/hour")
async def create_listing(request: Request, body: ListingIn, user: dict = Depends(authenticate)):
    data = body.model_dump(exclude={"authorized"})
    if data["seller_type"] != "broker":
        data["prc_license"] = None
    if data["org_id"]:
        permissions.can(user, "listing.post_as_org", data["org_id"])
        if orgs_repo.get_org(data["org_id"])["kind"] == "personal":
            data["org_id"] = None
    return _with_trust(store.create_listing(user["id"], data), user)


def _editable_by(user: dict, listing_id: str) -> str:
    """The poster's user id, if `user` may edit the listing. Otherwise 404."""
    poster = store.listing_poster(listing_id)
    if not permissions.can_edit_listing(user, poster):
        raise HTTPException(status_code=404, detail="Listing not found")
    return poster["user_id"]


@app.patch("/api/listings/{listing_id}")
async def update_listing(listing_id: str, body: ListingChange, user: dict = Depends(authenticate)):
    poster_id = _editable_by(user, listing_id)
    listing = None
    if body.price is not None:
        listing = store.set_listing_price(poster_id, listing_id, body.price)
        if listing is None:
            raise HTTPException(status_code=404, detail="Listing not found")
    if body.status is not None:
        listing = store.set_listing_status(poster_id, listing_id, body.status)
        if listing is None:
            raise HTTPException(status_code=404, detail="Listing not found")
    if listing is None:
        raise HTTPException(status_code=422, detail="Send a new price or status")
    return _with_trust(listing, user)


@app.delete("/api/listings/{listing_id}", status_code=204)
async def delete_listing(listing_id: str, user: dict = Depends(authenticate)):
    if store.set_listing_status(_editable_by(user, listing_id), listing_id, "removed") is None:
        raise HTTPException(status_code=404, detail="Listing not found")
    # A removed listing's videos go too, which frees their space
    videos.remove_for_listing(listing_id)
    return Response(status_code=204)


@app.post("/api/listings/{listing_id}/documents", status_code=201)
@limiter.limit("40/hour")
async def upload_document(
    request: Request,
    listing_id: str,
    type: DocumentType = Form(...),
    file: UploadFile = File(...),
    user: dict = Depends(authenticate),
):
    """Adds a document to your own listing. It stays private: buyers see only
    its kind, review status, and fingerprint."""
    _editable_by(user, listing_id)
    if len(store.list_documents(listing_id)) >= listing_rules.MAX_DOCUMENTS:
        raise HTTPException(status_code=422, detail=f"A listing can have up to {listing_rules.MAX_DOCUMENTS} documents.")
    data = await file.read(listing_rules.MAX_DOCUMENT_BYTES + 1)
    if len(data) > listing_rules.MAX_DOCUMENT_BYTES:
        raise HTTPException(status_code=413, detail=f"Files can be up to {listing_rules.MAX_DOCUMENT_BYTES // (1024 * 1024)} MB.")
    mime = _sniff(data[:16])
    if mime is None:
        raise HTTPException(status_code=415, detail="Upload a PDF, JPG, PNG, or WebP file.")
    digest = hashlib.sha256(data).hexdigest()
    storage.files.put(f"{digest}.{listing_rules.ALLOWED_TYPES[mime]}", data, mime)
    name = os.path.basename(file.filename or "document")[:120]
    doc = store.add_document(listing_id, type, name, mime, len(data), digest)
    return _doc_view(doc, private=True)


class NonceRequest(BaseModel):
    listing_id: str = Field(min_length=1, max_length=40)
    # live: 15 minutes, for a photo taken now. offline: 24 hours, fetched in town for a lot with no signal.
    mode: Literal["live", "offline"] = "live"


@app.post("/api/photos/capture-nonce", status_code=201)
@limiter.limit("120/hour")
async def capture_nonce(request: Request, body: NonceRequest, user: dict = Depends(authenticate)):
    """A one-time ticket for one photo on your own listing. The photo it's sent with can earn the
    Gold badge (live) or the Silver one (offline). Each ticket works once."""
    _editable_by(user, body.listing_id)
    n = store.issue_nonce(body.listing_id, user["id"], body.mode)
    return {"nonce_id": n["id"], "listing_id": n["listing_id"], "mode": n["mode"], "issued_at": n["issued_at"], "expires_at": n["expires_at"]}


NONCE_REFUSED = {
    "used": (409, "This capture ticket was already used. Take the photo again with SmartLand’s camera."),
    "expired": (410, "This capture ticket ran out. Take the photo again, or upload it as a gallery photo."),
    "unknown": (422, "This capture ticket isn’t for this listing. Take the photo again with SmartLand’s camera."),
}
# EXIF time has no zone; phones in the Philippines write local time
PH_TIME = timezone(timedelta(hours=8))


def _when(value: str | float | None) -> datetime | None:
    """A time from the phone: ISO 8601, or milliseconds since 1970"""
    if value in (None, ""):
        return None
    try:
        if isinstance(value, (int, float)) or re.fullmatch(r"\d{10,14}(\.\d+)?", str(value)):
            return datetime.fromtimestamp(float(value) / 1000, timezone.utc)
        t = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return t if t.tzinfo else t.replace(tzinfo=timezone.utc)
    except (ValueError, OverflowError, OSError):
        return None


def _check_photo(data: bytes, mime: str, listing: dict, user_id: str, nonce: dict | None, mode: str, reusable_pass: bool,
                 samples: list[dict], client_time: str | None) -> tuple[bytes, dict]:
    """Runs every photo check (README.md, "GPS-verified photo anti-fraud engine") and returns the
    public copy, without EXIF, and the private Evidence Bundle. Raises photo_verify.BadImage."""
    img = photo_verify.open_image(data)
    now = datetime.now(timezone.utc)
    exif = photo_verify.read_exif(img)
    findings = photo_verify.exif_findings(exif, data, now)
    fingerprint = photo_verify.dhash(img)
    public = photo_verify.public_copy(img, mime)

    nonce_ok = nonce is not None and mode != "gallery"
    # The phone's GPS reads place the photo only when it was taken live with a ticket or pass.
    # For a gallery photo they'd say where the phone is now, not where the photo was taken.
    live = photo_verify.summarize_samples(samples) if (nonce_ok or reusable_pass) else None
    exif_time = datetime.fromisoformat(exif["taken_at"]).replace(tzinfo=PH_TIME) if exif.get("taken_at") else None

    captured = None
    if nonce_ok or reusable_pass:
        issued = datetime.fromisoformat(nonce["issued_at"]) if nonce else now - timedelta(minutes=capture.CAPTURE_MINUTES)
        for t in (_when(client_time), _when(samples[0]["timestamp"]) if samples and samples[0]["timestamp"] else None):
            # Only a time between the ticket and now is believable
            if t and issued - timedelta(minutes=1) <= t <= now + timedelta(minutes=2):
                captured = t
                break
        captured = captured or now
    elif exif_time:
        captured = exif_time
    taken_before_ticket = bool(nonce_ok and exif_time and exif_time < datetime.fromisoformat(nonce["issued_at"]) - timedelta(minutes=10))

    where = {"lat": live["lat"], "lng": live["lng"]} if live else ({"lat": exif["gps"]["lat"], "lng": exif["gps"]["lon"]} if exif.get("gps") else None)
    has_pin = listing.get("lat") is not None and listing.get("lon") is not None
    distance = photo_verify.distance_m(where["lat"], where["lng"], listing["lat"], listing["lon"]) if where and has_pin else None
    # With no pin, the phone's GPS and the camera's GPS have to agree with each other
    mismatch = photo_verify.distance_m(live["lat"], live["lng"], exif["gps"]["lat"], exif["gps"]["lon"]) if live and exif.get("gps") else None
    current = {**where, "accuracy_m": live["accuracy_m"] if live else 0, "captured_at": captured.isoformat()} if where and captured else None
    speed = photo_verify.speed_kmh(store.last_photo_position(listing["id"]), current)
    dupes = photo_verify.duplicates(fingerprint, store.other_fingerprints(listing["id"]))
    jitter = photo_verify.jitter(live)

    trust = listing_rules.photo_trust({
        "capture_mode": mode, "nonce_ok": nonce_ok, "reusable_pass": reusable_pass, "exif": findings, "live": live,
        "exif_gps": bool(exif.get("gps")), "jitter": jitter, "distance_m": distance, "mismatch_m": mismatch, "speed_kmh": speed,
        "duplicate_ids": dupes, "taken_before_ticket": taken_before_ticket,
    })
    evidence = {
        "sha256": hashlib.sha256(data).hexdigest(),
        "public_sha256": hashlib.sha256(public).hexdigest(),
        "dhash": fingerprint,
        "mime": mime,
        "size": len(data),
        "exif": {k: exif.get(k) for k in ("make", "model", "software", "taken_at", "present")},
        "exif_gps": exif.get("gps"),
        "exif_findings": {k: findings[k] for k in ("stripped", "edited", "stale", "future", "ai", "label", "detail")},
        "live_gps": {k: live[k] for k in ("lat", "lng", "accuracy_m", "spread_m", "samples")} if live else None,
        "gps_samples": samples if live else [],
        "accuracy_m": live["accuracy_m"] if live else None,
        "distance_to_pin_m": round(distance, 1) if distance is not None else None,
        "pin": {"lat": listing["lat"], "lon": listing["lon"]} if has_pin else None,
        "gps_mismatch_m": round(mismatch, 1) if mismatch is not None else None,
        "nonce_id": nonce["id"] if nonce else None,
        "nonce_mode": nonce["mode"] if nonce else None,
        "capture_mode": trust["capture_mode"],
        "captured_at": captured.isoformat() if captured else None,
        "uploaded_by": user_id,
        "jitter": jitter,
        "speed_kmh": speed,
        "duplicate_listing_ids": dupes,
        **{k: trust[k] for k in ("trust_tier", "photo_trust_score", "flags", "location_score", "integrity_score")},
    }
    return public, evidence


@app.post("/api/listings/{listing_id}/photos", status_code=201)
@limiter.limit("60/hour")
async def upload_photo(
    request: Request,
    listing_id: str,
    alt: str = Form(..., min_length=3, max_length=200),
    file: UploadFile = File(...),
    # From SmartLand's camera: a one-time ticket (POST /api/photos/capture-nonce), how the photo
    # was taken, the phone's GPS reads as JSON [{lat, lng, accuracy_m, timestamp}], and when
    nonce_id: str | None = Form(default=None, max_length=100),
    capture_mode: Literal["live", "offline_nonce", "gallery"] | None = Form(default=None),
    gps_samples: str | None = Form(default=None, max_length=4000),
    captured_at: str | None = Form(default=None, max_length=40),
    # SmartLand's older camera pass (capture.py) and one GPS read, still taken from older pages
    capture_pass: str | None = Form(default=None, max_length=1000),
    lat: float | None = Form(default=None),
    lon: float | None = Form(default=None),
    accuracy: float | None = Form(default=None),
    user: dict = Depends(authenticate),
):
    """Adds a public photo to your own listing. `alt` describes the photo for
    people who can't see it. Title documents never go here: they stay private.
    Every photo gets a Photo Trust Score and a tier (Gold, Silver, or flagged) from its
    ticket, GPS, EXIF, and a check for the same picture on other listings. Buyers get a
    copy without EXIF; the checks are sealed into the listing's record."""
    _editable_by(user, listing_id)
    listing = store.get_listing(listing_id)
    if len(store.list_photos(listing_id)) >= listing_rules.MAX_PHOTOS:
        raise HTTPException(status_code=422, detail=f"A listing can have up to {listing_rules.MAX_PHOTOS} photos.")
    data = await file.read(listing_rules.MAX_PHOTO_BYTES + 1)
    if len(data) > listing_rules.MAX_PHOTO_BYTES:
        raise HTTPException(status_code=413, detail=f"Photos can be up to {listing_rules.MAX_PHOTO_BYTES // (1024 * 1024)} MB.")
    mime = _sniff(data[:16])
    if mime not in listing_rules.PHOTO_TYPES:
        raise HTTPException(status_code=415, detail="Upload a JPG, PNG, or WebP photo.")
    try:
        await asyncio.to_thread(photo_verify.open_image, data)
    except photo_verify.BadImage:
        raise HTTPException(status_code=422, detail="We couldn’t open this photo. Take it again, or pick another one.")

    # The ticket is spent only once the file is known to be a real photo
    nonce = None
    if nonce_id:
        nonce, why = store.use_nonce(nonce_id, listing_id, user["id"])
        if why:
            status, detail = NONCE_REFUSED[why]
            raise HTTPException(status_code=status, detail=detail)
    mode = capture_mode or ("live" if nonce and nonce["mode"] == "live" else "offline_nonce" if nonce else "gallery")
    if nonce and mode != "gallery":
        # The ticket decides the mode: a live ticket can't be passed off as offline, or the reverse
        mode = "live" if nonce["mode"] == "live" else "offline_nonce"
    reusable_pass = nonce is None and capture.valid(capture_pass, listing_id, user["id"])
    samples = photo_verify.parse_samples(gps_samples)
    if not samples and lat is not None and lon is not None and accuracy is not None:
        samples = photo_verify.parse_samples(json.dumps([{"lat": lat, "lng": lon, "accuracy_m": accuracy}]))

    try:
        public, evidence = await asyncio.to_thread(_check_photo, data, mime, listing, user["id"], nonce, mode, reusable_pass, samples, captured_at)
    except photo_verify.BadImage:
        raise HTTPException(status_code=422, detail="We couldn’t open this photo. Take it again, or pick another one.")
    except Exception as e:
        logger.error(f"Photo checks failed on {listing_id}: {e!r}")
        raise HTTPException(status_code=422, detail="We couldn’t check this photo. Take it again, or pick another one.")

    found = evidence["exif_findings"]
    proof = {"source": "upload", "check_label": found["label"], "check_detail": found["detail"]}
    # A file that says it's AI-made never counts as taken in SmartLand, ticket or not
    if (evidence["nonce_id"] and mode != "gallery" or reusable_pass) and not found["ai"]:
        live = evidence["live_gps"]
        distance = round(evidence["distance_to_pin_m"]) if live and evidence["distance_to_pin_m"] is not None else None
        proof.update(source="camera", taken_at=evidence["captured_at"], distance_m=distance, accuracy_m=round(live["accuracy_m"]) if live else None)
    ext = listing_rules.PHOTO_TYPES[mime]
    # The original stays private as evidence; buyers only ever get the copy without EXIF
    storage.files.put(f"photos/{evidence['sha256']}.{ext}", data, mime)
    storage.files.put(f"photos/{evidence['public_sha256']}.{ext}", public, mime)
    photo = store.add_photo(listing_id, evidence["sha256"], mime, len(data), alt.strip(), proof, evidence)
    return _photo_view(photo)


@app.get("/api/listings/{listing_id}/photos/{photo_id}/verification")
async def photo_verification(listing_id: str, photo_id: str):
    """Checks one photo against the listing's record: the chain of fingerprints is intact from
    GENESIS, and the photo's file and Evidence Bundle are the ones sealed when it was uploaded"""
    photo = store.get_photo(photo_id)
    if photo is None or photo["listing_id"] != listing_id or store.get_listing(listing_id) is None:
        raise HTTPException(status_code=404, detail="Photo not found")
    events = store.listing_events(listing_id)
    sealed = next((e for e in events if e["kind"] == "photo" and e["payload"].get("id") == photo_id), None)
    evidence = json.loads(photo["evidence"]) if photo.get("evidence") else None
    return {
        "tier": evidence["trust_tier"] if evidence else None,
        "score": evidence["photo_trust_score"] if evidence else None,
        **(_subscores(evidence) if evidence else {"location_score": None, "integrity_score": None}),
        "chain_intact": listing_rules.verify_chain(events, listing_rules.audit_secret()),
        "signed": bool(sealed and sealed.get("sig")),
        "sealed": sealed is not None,
        "file_matches": bool(sealed and sealed["payload"].get("sha256") == photo["sha256"]),
        "evidence_matches": bool(sealed and evidence and sealed["payload"].get("evidence_sha256") == listing_rules.evidence_digest(evidence)),
        "event_seq": sealed["seq"] if sealed else None,
        "event_hash": sealed["hash"] if sealed else None,
    }


@app.get("/api/listings/{listing_id}/photos/{photo_id}")
async def photo_file(listing_id: str, photo_id: str):
    """A listing photo, without its EXIF. Public, and cached for a long time since it never changes."""
    photo = store.get_photo(photo_id)
    if photo is None or photo["listing_id"] != listing_id or store.get_listing(listing_id) is None:
        raise HTTPException(status_code=404, detail="Photo not found")
    ext = listing_rules.PHOTO_TYPES[photo["mime"]]
    data = storage.files.read(f"photos/{photo.get('public_sha256') or photo['sha256']}.{ext}")
    if data is None:
        raise HTTPException(status_code=410, detail="This photo is gone.")
    if not photo.get("public_sha256"):
        # Added before public copies existed: take the EXIF out on the way
        try:
            data = await asyncio.to_thread(lambda: photo_verify.public_copy(photo_verify.open_image(data), photo["mime"]))
        except Exception:
            raise HTTPException(status_code=410, detail="This photo can’t be shown.")
    return Response(content=data, media_type=photo["mime"], headers={
        "Cache-Control": "public, max-age=31536000, immutable",
        "X-Content-Type-Options": "nosniff",
    })


@app.delete("/api/listings/{listing_id}/photos/{photo_id}", status_code=204)
async def delete_photo(listing_id: str, photo_id: str, user: dict = Depends(authenticate)):
    if not permissions.can_edit_listing(user, store.listing_poster(listing_id)) or not store.delete_photo(listing_id, photo_id):
        raise HTTPException(status_code=404, detail="Photo not found")
    return Response(status_code=204)


@app.get("/api/listings/{listing_id}/documents/{doc_id}/file")
async def document_file(listing_id: str, doc_id: str, user: dict = Depends(authenticate)):
    """The file itself, for the listing's owner and for reviewers only"""
    doc = store.get_document(doc_id)
    if doc is None or doc["listing_id"] != listing_id:
        raise HTTPException(status_code=404, detail="Document not found")
    if not permissions.can_edit_listing(user, store.listing_poster(listing_id)) and not is_admin(user):
        raise HTTPException(status_code=404, detail="Document not found")
    data = storage.files.read(f"{doc['sha256']}.{listing_rules.ALLOWED_TYPES[doc['mime']]}")
    if data is None:
        raise HTTPException(status_code=410, detail="The file is gone. Ask the seller to upload it again.")
    return Response(content=data, media_type=doc["mime"], headers={
        "Content-Disposition": f"inline; filename*=UTF-8''{quote(doc['filename'])}",
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
    })


@app.get("/api/admin/documents")
async def review_queue(status: Literal["pending", "verified", "rejected"] = "pending", user: dict = Depends(require_admin)):
    return store.documents_for_review(status)


@app.post("/api/admin/documents/{doc_id}/review")
async def review_document(doc_id: str, body: Review, user: dict = Depends(require_admin)):
    doc = store.review_document(doc_id, body.status, (body.note or "").strip() or None)
    if doc is None:
        raise HTTPException(status_code=404, detail="Document not found")
    logger.info(f"Document {doc_id} marked {body.status} by {user['email']}")
    return _doc_view(doc, private=True)


@app.get("/api/geocode")
@limiter.limit("60/15minute")
async def geocode(request: Request, q: str = Query(min_length=2, max_length=200)):
    """Finds a town or barangay by name, fast: no map survey or news, unlike /api/locate"""
    key = ("geocode", q.strip().lower())
    cached = _lookups.get(key)
    if cached is not None:
        return cached
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            res = await client.get(f"{AI_BASE_URL}/geocode", params={"q": q})
    except httpx.TimeoutException:
        raise HTTPException(status_code=504, detail=SLOW_DETAIL)
    except httpx.HTTPError as e:
        logger.error(f"Error in /api/geocode: {e}")
        raise HTTPException(status_code=502, detail="Location service unavailable")
    if res.status_code == 404:
        raise HTTPException(status_code=404, detail="Place not found")
    res.raise_for_status()
    _lookups.set(key, res.json(), 24 * HOUR)
    return res.json()


@app.get("/api/reverse")
@limiter.limit("60/15minute")
async def reverse_geocode(request: Request, lat: float = Query(ge=4.2, le=21.5), lon: float = Query(ge=116.0, le=127.0)):
    """Names a pinned spot without the map survey and news that /api/locate runs"""
    return await reverse_lookup(lat, lon)


async def reverse_lookup(lat: float, lon: float) -> dict:
    """Barangay, town, and province for a point, cached for a day"""
    key = ("reverse", *_point(lat, lon))
    cached = _lookups.get(key)
    if cached is not None:
        return cached
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            res = await client.get(f"{AI_BASE_URL}/reverse", params={"lat": lat, "lon": lon})
    except httpx.TimeoutException:
        raise HTTPException(status_code=504, detail=SLOW_DETAIL)
    except httpx.HTTPError as e:
        logger.error(f"Error in /api/reverse: {e}")
        raise HTTPException(status_code=502, detail="Location service unavailable")
    if res.status_code == 404:
        raise HTTPException(status_code=404, detail="Place not found")
    res.raise_for_status()
    _lookups.set(key, res.json(), 24 * HOUR)
    return res.json()


# Health check endpoint
@app.get("/health")
async def health():
    return {"status": "OK"}


@app.post("/api/warm", status_code=204)
async def warm():
    """The Check page calls this when it opens, so the AI service is awake (a cold start
    takes about 5 s) by the time someone drops a pin. Answers at once; at most one
    ping every 30 s, however many people open the page."""
    global _last_warm
    now = time.monotonic()
    if now - _last_warm > 30:
        _last_warm = now
        task = asyncio.create_task(_ping_ai())
        _warming.add(task)
        task.add_done_callback(_warming.discard)
    return Response(status_code=204)


# Search engines and link previews ------------------------------------------

SITE_URL = os.getenv("SITE_URL", "https://smartland.app").rstrip("/")
DEFAULT_IMAGE = f"{SITE_URL}/img/hero-land.jpg"
# Pages that belong to one person. Kept out of search, and robots.txt asks crawlers to stay out.
PRIVATE_PATHS = (
    "account", "messages", "reports", "listings/new", "listings/mine", "reviews",
    "business", "invite", "tour", "saved", "post", "admin",
)
# Every route in frontend/src/App.tsx. Anything else is the Not Found page, served with a 404.
SPA_ROUTES = [
    re.compile(p)
    for p in (
        r"", r"check", r"example", r"privacy", r"reviews", r"account",
        r"reports", r"reports/[^/]+", r"shared/[^/]+", r"tour/[^/]+", r"invite/[^/]+",
        r"listings", r"listings/mine", r"listings/new", r"listings/new/[^/]+", r"listings/[^/]+", r"listing/[^/]+",
        r"business", r"business/(new|team|leads|workspace|tasks|performance)", r"business/leads/[^/]+",
        r"messages", r"messages/[^/]+",
    )
]
SITEMAP_PAGES = ("", "check", "example", "listings", "privacy")
ROBOTS_TXT = "\n".join(
    [
        "User-agent: *",
        "Allow: /",
        *(f"Allow: /{p}" for p in ("check", "example", "listings", "listing/")),
        # Listing photos sit under /api/, and previews need them
        "Allow: /api/listings/*/photos/",
        "Disallow: /api/",
        *(f"Disallow: /{p}" for p in PRIVATE_PATHS),
        "",
        f"Sitemap: {SITE_URL}/sitemap.xml",
        "",
    ]
)


@app.get("/robots.txt", include_in_schema=False)
async def robots_txt():
    return PlainTextResponse(ROBOTS_TXT)


@app.get("/sitemap.xml", include_in_schema=False)
async def sitemap_xml():
    urls = [f"<url><loc>{SITE_URL}/{p}</loc></url>" for p in SITEMAP_PAGES]
    urls += [
        f"<url><loc>{SITE_URL}/listing/{quote(lid)}</loc><lastmod>{updated[:10]}</lastmod></url>"
        for lid, updated in store.public_listing_dates()
    ]
    body = '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
    return Response(body + "\n".join(urls) + "\n</urlset>\n", media_type="application/xml")


def _is_private(path: str) -> bool:
    return any(path == p or path.startswith(p + "/") for p in PRIVATE_PATHS)


def _listing_preview(listing_id: str) -> dict | None:
    """Title, description, and photo of a listing, for chat apps that don't run JavaScript"""
    listing = store.get_listing(listing_id)
    if listing is None:
        return None
    town = listing.get("town") or listing["place"].split(",")[0].strip()
    price = f"₱{listing['price']:,}" + (" a month" if listing_rules.is_rent(listing["category"]) else "")
    label = listing_rules.CATEGORIES.get(listing["category"], {}).get("label", "Property")
    summary = f"{label} in {listing['place']}, {price}."
    about = " ".join((listing.get("description") or "").split())
    if about:
        summary += " " + (about if len(about) <= 160 else about[:157].rsplit(" ", 1)[0] + "…")
    photos = store.list_photos(listing_id)
    return {
        "title": f"{listing['title']} · {town} · {price} | SmartLand",
        "description": summary,
        "image": f"{SITE_URL}/api/listings/{quote(listing_id)}/photos/{quote(photos[0]['id'])}" if photos else DEFAULT_IMAGE,
    }


# Tags in index.html that a listing replaces, and the two that every page replaces
_PREVIEW_TAGS = re.compile(r'\s*<(?:meta (?:name|property)="(?:description|og:[^"]+|twitter:[^"]+)"|link rel="canonical")[^>]*>')
_URL_TAGS = re.compile(r'\s*<(?:meta property="og:url"|link rel="canonical")[^>]*>')


def _page_html(template: str, path: str, preview: dict | None, indexable: bool) -> str:
    """index.html with the head for this page: its own canonical URL and preview, or noindex"""
    head = (_PREVIEW_TAGS if preview else _URL_TAGS).sub("", template)
    tags = []
    if indexable:
        url = html.escape(f"{SITE_URL}/{path}")
        tags += [f'<link rel="canonical" href="{url}" />', f'<meta property="og:url" content="{url}" />']
    else:
        tags.append('<meta name="robots" content="noindex, nofollow" />')
    if preview:
        title, description, image = (html.escape(preview[k]) for k in ("title", "description", "image"))
        head = re.sub(r"<title>.*?</title>", lambda _: f"<title>{title}</title>", head, count=1, flags=re.S)
        tags += [
            f'<meta name="description" content="{description}" />',
            '<meta property="og:type" content="website" />',
            '<meta property="og:site_name" content="SmartLand" />',
            f'<meta property="og:title" content="{title}" />',
            f'<meta property="og:description" content="{description}" />',
            f'<meta property="og:image" content="{image}" />',
            '<meta name="twitter:card" content="summary_large_image" />',
            f'<meta name="twitter:title" content="{title}" />',
            f'<meta name="twitter:description" content="{description}" />',
            f'<meta name="twitter:image" content="{image}" />',
        ]
    return head.replace("</head>", "  " + "\n    ".join(tags) + "\n  </head>", 1)


# Serve the built web app when STATIC_DIR points at frontend/dist (set in the Docker image)
STATIC_DIR = os.getenv("STATIC_DIR")
if STATIC_DIR and os.path.isdir(STATIC_DIR):
    import mimetypes

    from fastapi.staticfiles import StaticFiles

    # Python doesn't know these everywhere; browsers want the right type for the install manifest
    mimetypes.add_type("application/manifest+json", ".webmanifest")
    mimetypes.add_type("image/x-icon", ".ico")

    app.mount("/assets", StaticFiles(directory=os.path.join(STATIC_DIR, "assets")), name="assets")

    with open(os.path.join(STATIC_DIR, "index.html"), encoding="utf-8") as f:
        INDEX_HTML = f.read()

    @app.get("/{path:path}", include_in_schema=False)
    async def spa(path: str):
        file = os.path.join(STATIC_DIR, path)
        if path and os.path.isfile(file) and os.path.abspath(file).startswith(os.path.abspath(STATIC_DIR)):
            return FileResponse(file)
        if path == "api" or path.startswith("api/"):
            return JSONResponse({"detail": "Not Found"}, status_code=404)
        # React Router draws every page in the browser. The server picks the status code
        # and the head, so crawlers see a real 404 and chat apps see the listing.
        route = path.strip("/")
        if not any(r.fullmatch(route) for r in SPA_ROUTES):
            return HTMLResponse(_page_html(INDEX_HTML, route, None, indexable=False), status_code=404)
        preview = None
        if route.startswith("listing/"):
            preview = _listing_preview(route.split("/", 1)[1])
            if preview is None:
                return HTMLResponse(_page_html(INDEX_HTML, route, None, indexable=False), status_code=404)
        # Shared reports are someone's own search: they still preview, but stay out of Google
        indexable = not _is_private(route) and not route.startswith("shared/")
        return HTMLResponse(_page_html(INDEX_HTML, route, preview, indexable))

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("PORT", 3000)))
