"""What each kind of listing asks for, which documents back it up, how the
credibility score adds up, and the fingerprint chain that records every change.

The frontend reads CATEGORIES and DOCUMENTS from GET /api/listings/schema, so
the form and the server always agree on the fields.
"""

import hashlib
import hmac
import json
import os

from photo_verify import MIN_SAMPLES, ZERO_JITTER_M

# Kinds of property people can post. `rent` listings are priced per month.
# Each field: key, label, type (number | select | bool | text | date), and
# optional unit, options, required, min, max, hint.
_TITLE_TYPE = {
    "key": "title_type",
    "label": "Ownership document",
    "type": "select",
    "options": ["TCT (clean title)", "OCT", "CCT (condo)", "CLOA", "Tax declaration only", "Deed of sale only", "Mother title (not yet split)"],
    "hint": "The document that shows who owns the property.",
}
_ROAD = {"key": "road_access", "label": "Road access", "type": "select", "options": ["Concrete road", "Asphalt road", "Gravel road", "Dirt road", "Footpath only", "None"]}
_LOT = {"key": "lot_sqm", "label": "Lot area", "type": "number", "unit": "sqm", "required": True, "min": 1, "hint": "1 hectare is 10,000 sqm."}
_FLOOR = {"key": "floor_sqm", "label": "Floor area", "type": "number", "unit": "sqm", "min": 1}
_WATER = {"key": "water", "label": "Water", "type": "select", "options": ["Water district", "Deep well", "Spring or river", "None yet"]}
_POWER = {"key": "power", "label": "Electricity", "type": "select", "options": ["Connected", "Lines nearby", "None yet"]}
_MIN_LEASE = {"key": "min_lease_months", "label": "Shortest lease", "type": "number", "unit": "months", "min": 1}
_DEPOSIT = {"key": "deposit_months", "label": "Deposit", "type": "number", "unit": "months", "min": 0, "max": 12}
_ADVANCE = {"key": "advance_months", "label": "Advance rent", "type": "number", "unit": "months", "min": 0, "max": 12}

CATEGORIES = {
    "farm_lot": {
        "label": "Farm lot for sale",
        "rent": False,
        "fields": [
            _LOT,
            {"key": "current_use", "label": "Current use", "type": "select", "options": ["Coconut", "Rice", "Corn", "Fruit trees", "Vegetables", "Livestock", "Fishpond", "Idle or grassland", "Mixed"]},
            {"key": "topography", "label": "Terrain", "type": "select", "options": ["Flat", "Rolling", "Hilly", "Mountainous"]},
            _ROAD,
            _WATER,
            _POWER,
            _TITLE_TYPE,
        ],
    },
    "house_sale": {
        "label": "House for sale",
        "rent": False,
        "fields": [
            _LOT,
            {**_FLOOR, "required": True},
            {"key": "bedrooms", "label": "Bedrooms", "type": "number", "required": True, "min": 0, "max": 50},
            {"key": "bathrooms", "label": "Bathrooms", "type": "number", "required": True, "min": 0, "max": 50},
            {"key": "storeys", "label": "Storeys", "type": "number", "min": 1, "max": 10},
            {"key": "parking", "label": "Parking slots", "type": "number", "min": 0, "max": 20},
            {"key": "year_built", "label": "Year built", "type": "number", "min": 1900, "max": 2100},
            {"key": "furnished", "label": "Furnishing", "type": "select", "options": ["Unfurnished", "Semi-furnished", "Fully furnished"]},
            _TITLE_TYPE,
        ],
    },
    "house_rent": {
        "label": "House for rent",
        "rent": True,
        "fields": [
            {**_FLOOR, "required": True},
            {"key": "bedrooms", "label": "Bedrooms", "type": "number", "required": True, "min": 0, "max": 50},
            {"key": "bathrooms", "label": "Bathrooms", "type": "number", "required": True, "min": 0, "max": 50},
            {"key": "furnished", "label": "Furnishing", "type": "select", "options": ["Unfurnished", "Semi-furnished", "Fully furnished"]},
            _DEPOSIT,
            _ADVANCE,
            _MIN_LEASE,
            {"key": "pets_allowed", "label": "Pets allowed", "type": "bool"},
            {"key": "available_from", "label": "Available from", "type": "date"},
        ],
    },
    "land_lease": {
        "label": "Land for rent or lease",
        "rent": True,
        "fields": [
            _LOT,
            {"key": "allowed_use", "label": "Allowed use", "type": "select", "required": True, "options": ["Farming", "Commercial", "Residential", "Parking", "Storage or yard", "Any legal use"]},
            {"key": "min_lease_years", "label": "Shortest lease", "type": "number", "unit": "years", "min": 1, "max": 99},
            _ROAD,
            _WATER,
            _POWER,
        ],
    },
    "commercial_sale": {
        "label": "Commercial building or warehouse for sale",
        "rent": False,
        "fields": [
            _LOT,
            {**_FLOOR, "required": True},
            {"key": "building_type", "label": "Building", "type": "select", "required": True, "options": ["Commercial building", "Warehouse", "Office building", "Shophouse", "Mixed use"]},
            {"key": "storeys", "label": "Storeys", "type": "number", "min": 1, "max": 60},
            {"key": "frontage_m", "label": "Road frontage", "type": "number", "unit": "m", "min": 0},
            {"key": "ceiling_m", "label": "Ceiling height", "type": "number", "unit": "m", "min": 0},
            {"key": "loading_bays", "label": "Loading bays", "type": "number", "min": 0, "max": 100},
            _ROAD,
            _TITLE_TYPE,
        ],
    },
    "warehouse_lease": {
        "label": "Warehouse for lease",
        "rent": True,
        "fields": [
            {**_FLOOR, "required": True},
            {"key": "ceiling_m", "label": "Ceiling height", "type": "number", "unit": "m", "min": 0},
            {"key": "loading_bays", "label": "Loading bays", "type": "number", "min": 0, "max": 100},
            {"key": "truck_access", "label": "Biggest truck that fits", "type": "select", "options": ["Van", "Elf truck", "10-wheeler", "Trailer"]},
            {"key": "three_phase_power", "label": "Three-phase power", "type": "bool"},
            _DEPOSIT,
            _ADVANCE,
            _MIN_LEASE,
        ],
    },
    "beach": {
        "label": "Beach property for sale",
        "rent": False,
        "fields": [
            _LOT,
            {"key": "beach_frontage_m", "label": "Beach frontage", "type": "number", "unit": "m", "required": True, "min": 1},
            {"key": "shore", "label": "Shore", "type": "select", "options": ["White sand", "Fine sand", "Pebbles", "Rocky", "Mangrove"]},
            _ROAD,
            _WATER,
            _POWER,
            _TITLE_TYPE,
        ],
    },
    "foreclosure": {
        "label": "Pag-IBIG or bank foreclosure",
        "rent": False,
        "fields": [
            _LOT,
            _FLOOR,
            {"key": "occupied", "label": "Currently occupied", "type": "bool"},
            {"key": "bidding_date", "label": "Bidding or sale date", "type": "date"},
            _TITLE_TYPE,
        ],
    },
}

# Old category names, renamed when the database opens
RENAMED = {"commercial": "commercial_sale", "building_warehouse": "commercial_sale"}

DOCUMENTS = {
    "title": {"label": "Land title (TCT, OCT, or CCT)", "hint": "Check the title number against a certified true copy from the Registry of Deeds."},
    "rights": {"label": "Proof of rights (CLOA, deed of sale, or similar)", "hint": "For land without its own title yet."},
    "tax_declaration": {"label": "Tax declaration", "hint": "From the city or municipal assessor."},
    "tax_clearance": {"label": "Real property tax clearance or latest receipt", "hint": "Shows the property tax is paid."},
    "survey_plan": {"label": "Lot plan or survey", "hint": "Shows the boundaries and the lot's technical description."},
    "other": {"label": "Other document", "hint": "Permits, a special power of attorney, or anything else that helps."},
}

ALLOWED_TYPES = {"application/pdf": "pdf", "image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}
MAX_DOCUMENT_BYTES = 10 * 1024 * 1024
MAX_DOCUMENTS = 12

# Public photos of the property. Unlike documents, anyone can see them.
PHOTO_TYPES = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}
MAX_PHOTO_BYTES = 8 * 1024 * 1024
MAX_PHOTOS = 8


def is_rent(category: str) -> bool:
    return bool(CATEGORIES[category]["rent"])


def title_state(credibility_result: dict) -> str:
    """What a buyer sees first about the title: "checked" once a reviewer
    checked the land title or proof of rights, "shown" while it waits for review,
    "rejected" if it didn't pass, and "none" when the seller hasn't shown one."""
    own = next(i for i in credibility_result["items"] if i["key"] == "ownership")
    return {"verified": "checked", "uploaded": "shown", "rejected": "rejected"}.get(own["state"], "none")


def validate_details(category: str, details: dict) -> dict:
    """Keeps only the fields this category asks for, checked against their
    rules. Raises ValueError with a sentence a person can act on."""
    clean = {}
    for f in CATEGORIES[category]["fields"]:
        if f["key"] in ("lot_sqm", "floor_sqm"):
            continue  # stored in their own columns
        value = details.get(f["key"])
        if value in (None, ""):
            if f.get("required"):
                raise ValueError(f"Enter the {f['label'].lower()}.")
            continue
        if f["type"] == "number":
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError(f"{f['label']} must be a number.")
            if "min" in f and value < f["min"] or "max" in f and value > f["max"]:
                raise ValueError(f"{f['label']} is out of range.")
        elif f["type"] == "select":
            if value not in f["options"]:
                raise ValueError(f"Pick one of the choices for {f['label'].lower()}.")
        elif f["type"] == "bool":
            if not isinstance(value, bool):
                raise ValueError(f"{f['label']} must be yes or no.")
        elif f["type"] == "date":
            if not isinstance(value, str) or len(value) != 10:
                raise ValueError(f"{f['label']} must be a date.")
        elif f["type"] == "text":
            value = str(value)[:200]
        clean[f["key"]] = value
    return clean


def required_areas(category: str) -> dict[str, bool]:
    keys = {f["key"]: bool(f.get("required")) for f in CATEGORIES[category]["fields"]}
    return {"lot_sqm": keys.get("lot_sqm", False), "floor_sqm": keys.get("floor_sqm", False)}


# Credibility score -------------------------------------------------------------
#
# How much of a listing has documents behind it, 0 to 100. A document a
# SmartLand reviewer checked against the issuing office counts far more than
# one that was only uploaded, since anyone can upload a fake. Rejected
# documents count for nothing.

# Points per document: (if uploaded, once a reviewer checked it). Proof of
# ownership counts whichever of the land title or the proof of rights scores higher.
SCORING = {
    "title": {"label": "Land title", "uploaded": 15, "verified": 40},
    "rights": {"label": "Proof of rights", "uploaded": 10, "verified": 30},
    "tax_declaration": {"label": "Tax declaration", "uploaded": 5, "verified": 15},
    "tax_clearance": {"label": "Property tax paid", "uploaded": 5, "verified": 15},
    "survey_plan": {"label": "Lot plan or survey", "uploaded": 3, "verified": 10},
}


def _doc_points(docs: list[dict], kind: str) -> tuple[int, str]:
    statuses = [d["status"] for d in docs if d["type"] == kind]
    rule = SCORING[kind]
    if "verified" in statuses:
        return rule["verified"], "verified"
    if "pending" in statuses:
        return rule["uploaded"], "uploaded"
    if "rejected" in statuses:
        return 0, "rejected"
    return 0, "missing"


def credibility(listing: dict, docs: list[dict]) -> dict:
    title_pts, title_state = _doc_points(docs, "title")
    rights_pts, rights_state = _doc_points(docs, "rights")
    use_rights = rights_pts > title_pts or (title_state == "missing" and rights_state != "missing")
    own_pts, own_state, own_label = (rights_pts, rights_state, "proof of rights") if use_rights else (title_pts, title_state, "land title")
    items = [{"key": "ownership", "label": f"Proof of ownership ({own_label})", "points": own_pts, "max": SCORING["title"]["verified"], "state": own_state}]
    for kind in ("tax_declaration", "tax_clearance", "survey_plan"):
        pts, state = _doc_points(docs, kind)
        items.append({"key": kind, "label": SCORING[kind]["label"], "points": pts, "max": SCORING[kind]["verified"], "state": state})

    has_area = bool(listing.get("lot_sqm") or listing.get("floor_sqm"))
    items.append({"key": "details", "label": "Exact pin and area", "points": 10 if has_area else 5, "max": 10, "state": "complete" if has_area else "partial"})
    identified = (listing.get("seller_type") == "broker" and listing.get("prc_license")) or listing.get("seller_type") in ("bank", "developer")
    items.append({"key": "seller", "label": "Seller identified", "points": 10 if identified else 5, "max": 10, "state": "complete" if identified else "partial"})

    score = sum(i["points"] for i in items)
    level = "Strong" if score >= 80 else "Good" if score >= 60 else "Fair" if score >= 30 else "Low"
    return {"score": score, "level": level, "items": items}


# Photo Trust Score ----------------------------------------------------------------
#
# 0 to 100 for one photo, counting down from 100, from what photo_verify.py found. See
# README.md, "GPS-verified photo anti-fraud engine". Every deduction is listed with the
# photo, so a buyer sees exactly why a photo scored what it did.

#
# Location first: where the photo was taken weighs the most. Missing EXIF costs little,
# since SmartLand's camera never writes it and Messenger strips it; the location checks
# catch a forward anyway.

PHOTO_PENALTIES = {
    # Location
    "no_location": 50,  # no live GPS and no EXIF GPS
    "missing_live_gps": 35,  # taken with a ticket, but the phone had no GPS fix
    "few_samples": 10,  # fewer than 3 GPS reads
    "pin_far": 28,  # beyond 200 m from the pin
    "pin_near": 14,  # 51 to 200 m from the pin
    "gps_mismatch_far": 28,  # no pin: live GPS and EXIF GPS more than 200 m apart
    "gps_mismatch_near": 14,  # no pin: 51 to 200 m apart
    "weak_accuracy": 18,  # the phone was 100 m or more unsure
    "fair_accuracy": 8,  # 50 to 99 m unsure; still Gold-eligible
    "gps_zero_jitter": 22,
    "impossible_speed": 25,
    # Integrity and provenance
    "exif_stripped": 4,  # gallery photos only
    "exif_stale": 6,
    "exif_edited": 10,
    "offline_nonce": 12,  # taken with a ticket fetched earlier, uploaded later
    "reusable_pass": 12,  # SmartLand's older 15-minute camera pass, which isn't one-time
    "gallery": 12,  # picked from the phone's gallery, no ticket
    "duplicate": 45,
    "ai": 50,
}
LOCATION_FLAGS = {
    "no_location", "missing_live_gps", "few_samples", "pin_far", "pin_near", "gps_mismatch_far", "gps_mismatch_near",
    "weak_accuracy", "fair_accuracy", "gps_zero_jitter", "impossible_speed",
    "gps_inaccurate",  # photos scored before the two accuracy bands
}
INTEGRITY_FLAGS = {"exif_stripped", "exif_stale", "exif_edited", "offline_nonce", "reusable_pass", "gallery", "duplicate", "ai"}
PHOTO_FLAG_TEXT = {
    "offline_nonce": "Taken with an offline ticket and uploaded later",
    "reusable_pass": "Taken with SmartLand’s camera before one-time tickets",
    "gallery": "Chosen from the phone’s gallery, not taken live",
    "exif_stripped": "The file has no camera details, as when it’s forwarded on Messenger or Viber",
    "exif_camera_only": "No camera details, which is normal for SmartLand’s camera. The live GPS reads stand in for them",
    "exif_stale": "The camera says it was taken more than 180 days ago, or in the future",
    "exif_edited": "Edited in an app",
    "pin_near": "Taken 51 to 200 m from the lot pin",
    "pin_far": "Taken more than 200 m from the lot pin",
    "gps_mismatch_near": "The phone’s GPS and the camera’s GPS are 51 to 200 m apart",
    "gps_mismatch_far": "The phone’s GPS and the camera’s GPS are more than 200 m apart",
    "no_location": "Nothing shows where it was taken",
    "missing_live_gps": "Taken with SmartLand’s camera, but the phone had no GPS fix",
    "few_samples": "Fewer than 3 GPS reads, too few to check for fake GPS",
    "weak_accuracy": "The phone’s location was 100 m or more unsure",
    "fair_accuracy": "The phone’s location was 50 to 99 m unsure",
    "gps_inaccurate": "The phone’s location was 50 m or more unsure",
    "gps_zero_jitter": "Every GPS read was identical, which is what fake-GPS apps do",
    "impossible_speed": "Faster than 120 km/h from the listing’s previous photo",
    "duplicate": "Looks the same as a photo on another listing",
    "ai": "Its file says it was made or changed with AI",
    "taken_before_ticket": "The camera says it was taken before the ticket was issued",
}
TIER_A_MIN, TIER_B_MIN, TIER_B_MAX = 85, 55, 79
# Findings that never let a photo pass silently, whatever the score
HARD_FLAGS = {"duplicate", "gps_zero_jitter", "impossible_speed", "exif_edited", "pin_far", "no_location", "ai"}
# Findings that keep a photo out of Gold, whatever the score
GOLD_BLOCKERS = HARD_FLAGS | {"missing_live_gps", "gps_mismatch_far", "weak_accuracy"}
WEAK_ACCURACY_M, FAIR_ACCURACY_M = 100, 50


def _distance_bucket(meters: float | None, near: str, far: str) -> str | None:
    if meters is None or meters <= 50:
        return None
    return near if meters <= 200 else far


def photo_trust(c: dict) -> dict:
    """Score and tier from the checks. `c` holds: capture_mode ("live", "offline_nonce", or
    "gallery"), nonce_ok, reusable_pass, exif (photo_verify.exif_findings), live
    (photo_verify.summarize_samples, or None), exif_gps (whether the file has GPS), jitter,
    distance_m (to the pin), mismatch_m (live GPS to EXIF GPS, used when there's no pin),
    speed_kmh, duplicate_ids, and taken_before_ticket.

    Returns {photo_trust_score, trust_tier ("A", "B", or "flagged"), flags: [{code, points, text}],
    capture_mode (as it counted: "live", "offline_nonce", "reusable_pass", or "gallery"),
    location_score, integrity_score}.
    The score is held inside its tier's band (A 85 to 100, B 55 to 79, flagged below 55), so the
    number and the badge always agree."""
    flags: list[dict] = []

    def flag(code: str, points: int | None = None, text: str | None = None):
        pts = PHOTO_PENALTIES.get(code, 0) if points is None else points
        flags.append({"code": code, "points": -pts, "text": text or PHOTO_FLAG_TEXT[code]})

    mode = c.get("capture_mode") if c.get("nonce_ok") else "gallery"
    if c.get("taken_before_ticket"):
        flag("taken_before_ticket", 0)
        mode = "gallery"
    if mode == "gallery" and c.get("reusable_pass"):
        mode = "reusable_pass"
    if mode != "live":
        flag(mode)

    exif, live = c.get("exif") or {}, c.get("live")
    ticketed = mode in ("live", "offline_nonce")
    if exif.get("stripped"):
        # SmartLand's camera makes the photo from the live picture, so it never has EXIF.
        # The ticket and the live GPS reads prove more than EXIF would.
        if ticketed:
            flag("exif_camera_only", 0)
        else:
            flag("exif_stripped")
    if exif.get("edited"):
        flag("exif_edited", text=f"Edited with {exif['edited']}")
    if exif.get("stale") or exif.get("future"):
        flag("exif_stale")
    if exif.get("ai"):
        flag("ai")

    distance = c.get("distance_m")
    if not live and not c.get("exif_gps") and distance is None:
        flag("no_location")
    if ticketed and not live:
        flag("missing_live_gps")
    if live and live.get("samples", MIN_SAMPLES) < MIN_SAMPLES:
        flag("few_samples")
    if distance is not None:
        bucket = _distance_bucket(distance, "pin_near", "pin_far")
    else:
        bucket = _distance_bucket(c.get("mismatch_m"), "gps_mismatch_near", "gps_mismatch_far")
    if bucket:
        flag(bucket)
    if live and live["accuracy_m"] >= WEAK_ACCURACY_M:
        flag("weak_accuracy")
    elif live and live["accuracy_m"] >= FAIR_ACCURACY_M:
        flag("fair_accuracy")
    if c.get("jitter") == "zero":
        flag("gps_zero_jitter")
    if (c.get("speed_kmh") or 0) > 120:
        flag("impossible_speed")
    if c.get("duplicate_ids"):
        flag("duplicate")

    raw = max(0, 100 + sum(f["points"] for f in flags))
    codes = {f["code"] for f in flags}
    if codes & HARD_FLAGS or raw < TIER_B_MIN:
        tier, score = "flagged", min(raw, TIER_B_MIN - 1)
    elif mode == "live" and live and raw >= TIER_A_MIN and not codes & GOLD_BLOCKERS:
        tier, score = "A", raw
    else:
        tier, score = "B", min(max(raw, TIER_B_MIN), TIER_B_MAX)
    return {"photo_trust_score": score, "trust_tier": tier, "flags": flags, "capture_mode": mode, **split_scores(flags)}


def split_scores(flags: list[dict]) -> dict:
    """Two 0 to 100 subscores from a photo's deductions: where it was taken (location_score), and
    whether the file is an untouched, first-hand original (integrity_score)"""
    def score(codes: set[str]) -> int:
        return max(0, min(100, 100 + sum(f["points"] for f in flags if f["code"] in codes)))

    return {"location_score": score(LOCATION_FLAGS), "integrity_score": score(INTEGRITY_FLAGS)}


def preview_live_score(has_fix: bool, sample_count: int, accuracy_m: float | None, distance_to_pin_m: float | None,
                       spread_m: float | None, mode: str = "live") -> dict:
    """What a photo taken now in SmartLand's camera would score, from the phone's GPS alone. It runs
    photo_trust itself, so the preview and the sealed score agree for the same GPS reads.
    frontend/src/lib/trust.ts mirrors this for the camera's live preview."""
    live = {"accuracy_m": accuracy_m or 0, "spread_m": spread_m or 0, "samples": sample_count} if has_fix else None
    jitter = "unknown" if not live or sample_count < MIN_SAMPLES else "zero" if live["spread_m"] < ZERO_JITTER_M else "natural"
    t = photo_trust({
        "capture_mode": "offline_nonce" if mode == "offline_nonce" else "live", "nonce_ok": True, "exif": {"stripped": True},
        "live": live, "jitter": jitter, "distance_m": distance_to_pin_m if has_fix else None,
    })
    return {"score": t["photo_trust_score"], "trust_tier": t["trust_tier"], "location_score": t["location_score"],
            "integrity_score": t["integrity_score"], "flags": t["flags"]}


# Fingerprint chain --------------------------------------------------------------
#
# Every change to a listing is an event. Each event's fingerprint covers its
# own content and the previous event's fingerprint, so editing or removing any
# past event breaks every fingerprint after it.
#
# With AUDIT_HMAC_SECRET set, each new event also gets a signature: an HMAC of its
# fingerprint. Anyone can check the fingerprints; only the server can check the
# signatures, which proves the server wrote the event. Without the secret, the plain
# SHA-256 chain works on its own, and new events are unsigned.

def canonical(payload: dict) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def event_hash(prev_hash: str, seq: int, kind: str, payload: dict, created_at: str) -> str:
    body = canonical({"prev": prev_hash, "seq": seq, "kind": kind, "payload": payload, "at": created_at})
    return hashlib.sha256(body.encode()).hexdigest()


GENESIS = "0" * 64


def evidence_digest(bundle: dict) -> str:
    """SHA-256 of a photo's private Evidence Bundle. The digest goes into the listing's public
    record, so the bundle (with the raw EXIF and GPS, which stay private) can't change unseen."""
    return hashlib.sha256(canonical(bundle).encode()).hexdigest()


def audit_secret() -> bytes | None:
    secret = os.getenv("AUDIT_HMAC_SECRET")
    return secret.encode() if secret else None


def event_signature(fingerprint: str, secret: bytes | None = None) -> str | None:
    secret = secret if secret is not None else audit_secret()
    return hmac.new(secret, fingerprint.encode(), hashlib.sha256).hexdigest() if secret else None


def verify_chain(events: list[dict], secret: bytes | None = None) -> bool:
    """True when every fingerprint follows from GENESIS. With `secret`, every signed event's
    signature must match too."""
    prev = GENESIS
    for e in events:
        if e["prev_hash"] != prev or event_hash(prev, e["seq"], e["kind"], e["payload"], e["created_at"]) != e["hash"]:
            return False
        if secret and e.get("sig") and not hmac.compare_digest(e["sig"], event_signature(e["hash"], secret)):
            return False
        prev = e["hash"]
    return True
