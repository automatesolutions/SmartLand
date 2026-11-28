"""Photos and videos taken with SmartLand's own camera. See docs/business-suite.md, section 11.

When a seller opens SmartLand's camera on their listing, the app asks for a capture pass that
lasts CAPTURE_MINUTES. A photo or video uploaded with a valid pass, by the same person, for the
same listing, counts as "Taken in SmartLand". Anything else counts as "Uploaded".

The phone also sends where it was. We keep only how far that was from the listing's pin and how
accurate the phone said it was, never the position itself. Within NEAR_M counts as "at the property".
"""

import math
import secrets
import time

import jwt
from fastapi import APIRouter, Depends, HTTPException, Request

import deps
import permissions
import store
from deps import authenticate, limiter

router = APIRouter()

CAPTURE_MINUTES = 15
NEAR_M = 1000
# A phone that says it's this unsure of where it is can't place the photo
MAX_ACCURACY_M = 2000

_SECRET = deps.JWT_SECRET + ":capture"


def issue(listing_id: str, user_id: str) -> str:
    claims = {"lid": listing_id, "uid": user_id, "n": secrets.token_urlsafe(6), "exp": int(time.time()) + CAPTURE_MINUTES * 60}
    return jwt.encode(claims, _SECRET, algorithm="HS256")


def valid(token: str | None, listing_id: str, user_id: str) -> bool:
    if not token:
        return False
    try:
        claims = jwt.decode(token, _SECRET, algorithms=["HS256"])
    except jwt.PyJWTError:
        return False
    return claims.get("lid") == listing_id and claims.get("uid") == user_id


def distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in meters"""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 6371000 * 2 * math.asin(math.sqrt(a))


def where(listing: dict, lat: float | None, lon: float | None, accuracy: float | None) -> tuple[int | None, int | None]:
    """How far the phone was from the pin, and how sure it was, both in meters. None when it didn't say, or wasn't sure."""
    if lat is None or lon is None or not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None, None
    if accuracy is None or accuracy < 0 or accuracy > MAX_ACCURACY_M:
        return None, None
    return round(distance_m(lat, lon, listing["lat"], listing["lon"])), round(accuracy)


def proof(row: dict) -> dict:
    """What buyers see about where a photo or video came from"""
    camera = row.get("source") == "camera"
    distance = row.get("distance_m")
    return {
        "source": "camera" if camera else "upload",
        "taken_at": row.get("taken_at"),
        "at_property": (distance <= NEAR_M) if (camera and distance is not None) else None,
        "label": row.get("check_label") or "unknown",
        "detail": row.get("check_detail"),
    }


@router.post("/api/listings/{listing_id}/capture")
@limiter.limit("60/hour")
def start_capture(request: Request, listing_id: str, user: dict = Depends(authenticate)):
    """A pass for SmartLand's camera, for the person who can edit this listing"""
    if not permissions.can_edit_listing(user, store.listing_poster(listing_id)):
        raise HTTPException(status_code=404, detail="Listing not found")
    return {"pass": issue(listing_id, user["id"]), "minutes": CAPTURE_MINUTES}
