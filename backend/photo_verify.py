"""What a listing photo proves about itself: its camera EXIF, where the phone said it was,
and whether the same picture is already on another listing. See README.md, "GPS-verified
photo anti-fraud engine".

Everything here is deterministic and runs on Pillow alone: no outside service, no OpenCV.
The scoring that turns these findings into a Photo Trust Score lives in listing_rules.py.
"""

import io
import json
import math
import statistics
from datetime import datetime, timedelta, timezone

from PIL import Image, ImageOps, UnidentifiedImageError

import media_check

# Bigger than any phone photo, small enough that a crafted file can't eat the server's memory
Image.MAX_IMAGE_PIXELS = 60_000_000

# Two dHashes this many bits apart or fewer are the same picture, even cropped, resized, or
# recompressed by Messenger
DUPLICATE_BITS = 6
STALE_DAYS = 180
# Phones write EXIF time in local time with no zone, so allow a day before calling it future-dated
FUTURE_SLACK = timedelta(days=1)
GOOD_ACCURACY_M = 50
# Real phone GPS wanders a meter or more between reads. Spread below this across every sample
# is what mock-location apps produce.
ZERO_JITTER_M = 0.2
MIN_SAMPLES = 3
MAX_SAMPLES = 10
MAX_SPEED_KMH = 120
# A phone this unsure of where it is can't place the photo (the same limit as capture.py)
MAX_ACCURACY_M = 2000
PUBLIC_JPEG_QUALITY = 90

_FORMATS = {"image/jpeg": "JPEG", "image/png": "PNG", "image/webp": "WEBP"}
# EXIF tags (TIFF numbering)
_MAKE, _MODEL, _SOFTWARE, _DATETIME = 0x010F, 0x0110, 0x0131, 0x0132
_EXIF_IFD, _GPS_IFD, _DATETIME_ORIGINAL = 0x8769, 0x8825, 0x9003


class BadImage(ValueError):
    """The file has image headers but can't be decoded"""


def open_image(data: bytes) -> Image.Image:
    try:
        img = Image.open(io.BytesIO(data))
        img.load()
        return img
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, SyntaxError, ValueError) as e:
        raise BadImage(str(e)) from e


def distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Haversine distance in meters"""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 6371000 * 2 * math.asin(min(1.0, math.sqrt(a)))


# Visual fingerprint -------------------------------------------------------------

def dhash(img: Image.Image) -> str:
    """64-bit difference hash, as 16 hex digits: shrink to 9x8 gray, then one bit per pair of
    neighbors saying whether the left one is brighter. It survives resizing, recompression,
    small crops, and color changes, which SHA-256 doesn't."""
    small = ImageOps.exif_transpose(img).convert("L").resize((9, 8), Image.Resampling.LANCZOS)
    px = small.load()
    bits = 0
    for y in range(8):
        for x in range(8):
            bits = (bits << 1) | (px[x, y] > px[x + 1, y])
    return f"{bits:016x}"


def hamming(a: str, b: str) -> int:
    return (int(a, 16) ^ int(b, 16)).bit_count()


def duplicates(mine: str, others: list[tuple[str, str]]) -> list[str]:
    """Listing ids whose photos (listing_id, dhash) look the same as this one, nearest first"""
    hits = sorted((hamming(mine, h), lid) for lid, h in others if h)
    return list(dict.fromkeys(lid for d, lid in hits if d <= DUPLICATE_BITS))


# EXIF -----------------------------------------------------------------------------

def _num(v) -> float:
    if isinstance(v, tuple) and len(v) == 2:
        return v[0] / v[1] if v[1] else 0.0
    return float(v)


def _gps(gps_ifd) -> dict | None:
    try:
        lat_parts, lon_parts = gps_ifd.get(2), gps_ifd.get(4)
        if not lat_parts or not lon_parts:
            return None
        lat = sum(_num(p) / 60**i for i, p in enumerate(lat_parts))
        lon = sum(_num(p) / 60**i for i, p in enumerate(lon_parts))
        if str(gps_ifd.get(1, "N")).upper().startswith("S"):
            lat = -lat
        if str(gps_ifd.get(3, "E")).upper().startswith("W"):
            lon = -lon
        if not (-90 <= lat <= 90 and -180 <= lon <= 180) or (lat == 0 and lon == 0):
            return None
        return {"lat": round(lat, 7), "lon": round(lon, 7)}
    except (TypeError, ValueError, ZeroDivisionError, IndexError):
        return None


def _text(v) -> str | None:
    if isinstance(v, bytes):
        v = v.decode("latin-1", "replace")
    s = str(v).replace("\x00", "").strip() if v is not None else ""
    return s[:80] or None


def _exif_time(v) -> datetime | None:
    s = _text(v)
    try:
        return datetime.strptime(s, "%Y:%m:%d %H:%M:%S") if s else None
    except ValueError:
        return None


def read_exif(img: Image.Image) -> dict:
    """Make, model, software, when it was taken, and GPS, from whatever EXIF the file has"""
    try:
        exif = img.getexif()
        ifd = exif.get_ifd(_EXIF_IFD)
        gps = _gps(exif.get_ifd(_GPS_IFD))
    except Exception:  # a broken EXIF block is the same as none
        return {"present": False, "make": None, "model": None, "software": None, "taken_at": None, "gps": None}
    taken = _exif_time(ifd.get(_DATETIME_ORIGINAL)) or _exif_time(exif.get(_DATETIME))
    out = {
        "make": _text(exif.get(_MAKE)),
        "model": _text(exif.get(_MODEL)),
        "software": _text(exif.get(_SOFTWARE)),
        "taken_at": taken.isoformat() if taken else None,
        "gps": gps,
    }
    # Stripped: what Messenger and Viber forwards look like, no camera, no time, no place
    out["present"] = bool(out["make"] or out["model"] or out["taken_at"] or gps)
    return out


def exif_findings(exif: dict, data: bytes, now: datetime | None = None) -> dict:
    """stripped, edited (the app's name or None), stale, future, and media_check's AI label"""
    now = now or datetime.now(timezone.utc)
    found = media_check.inspect(data)
    software = (exif.get("software") or "").lower()
    editor = next((e for e in media_check.EDITORS if e.lower() in software), None)
    if editor is None and found["label"] == "edited":
        editor = (found["detail"] or "an editing app").removeprefix("Edited with ")
    stale = future = False
    if exif.get("taken_at"):
        taken = datetime.fromisoformat(exif["taken_at"]).replace(tzinfo=timezone.utc)
        stale = now - taken > timedelta(days=STALE_DAYS)
        future = taken - now > FUTURE_SLACK
    return {
        "stripped": not exif.get("present"),
        "edited": editor,
        "stale": stale,
        "future": future,
        "ai": found["label"] in ("ai", "ai_edited"),
        "label": found["label"],
        "detail": found["detail"],
    }


# Public copy ----------------------------------------------------------------------

def public_copy(img: Image.Image, mime: str) -> bytes:
    """The photo as buyers get it: turned upright, with no EXIF, XMP, or text chunks, so the
    seller's phone model, serial numbers, and home GPS never leave the server. Keeps the
    color profile so colors stay right."""
    icc = img.info.get("icc_profile")
    upright = ImageOps.exif_transpose(img)
    fmt = _FORMATS[mime]
    if fmt == "JPEG" and upright.mode not in ("RGB", "L"):
        upright = upright.convert("RGB")
    elif fmt == "WEBP" and upright.mode not in ("RGB", "RGBA"):
        upright = upright.convert("RGBA" if "A" in upright.getbands() else "RGB")
    clean = upright.copy()
    clean.info = {}
    params: dict = {"icc_profile": icc} if icc else {}
    if fmt == "JPEG":
        params.update(quality=PUBLIC_JPEG_QUALITY, optimize=True)
    elif fmt == "WEBP":
        params.update(quality=PUBLIC_JPEG_QUALITY)
    out = io.BytesIO()
    clean.save(out, format=fmt, **params)
    return out.getvalue()


# GPS samples ----------------------------------------------------------------------

def parse_samples(raw: str | None) -> list[dict]:
    """The phone's GPS reads, as sent: [{lat, lng, accuracy_m, timestamp}]. Anything malformed is
    dropped, never an error."""
    if not raw:
        return []
    try:
        items = json.loads(raw)
    except (ValueError, TypeError):
        return []
    out = []
    for s in items[:MAX_SAMPLES] if isinstance(items, list) else []:
        try:
            lat, lng = float(s["lat"]), float(s.get("lng", s.get("lon")))
            acc = float(s["accuracy_m"])
            ts = float(s.get("timestamp") or 0)
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
        if -90 <= lat <= 90 and -180 <= lng <= 180 and 0 <= acc <= MAX_ACCURACY_M and all(map(math.isfinite, (lat, lng, acc, ts))):
            out.append({"lat": lat, "lng": lng, "accuracy_m": acc, "timestamp": ts})
    return out


def summarize_samples(samples: list[dict]) -> dict | None:
    """Median position and accuracy, and how far the reads wandered (the largest gap between any two)"""
    if not samples:
        return None
    spread = max((distance_m(a["lat"], a["lng"], b["lat"], b["lng"]) for i, a in enumerate(samples) for b in samples[i + 1 :]), default=0.0)
    return {
        "lat": statistics.median(s["lat"] for s in samples),
        "lng": statistics.median(s["lng"] for s in samples),
        "accuracy_m": statistics.median(s["accuracy_m"] for s in samples),
        "spread_m": round(spread, 2),
        "samples": len(samples),
    }


def jitter(summary: dict | None) -> str:
    """"natural" when the reads moved a little, "zero" when every read was identical (mock GPS),
    "unknown" with too few reads to tell"""
    if not summary or summary["samples"] < MIN_SAMPLES:
        return "unknown"
    return "zero" if summary["spread_m"] < ZERO_JITTER_M else "natural"


def speed_kmh(prev: dict | None, cur: dict | None) -> float | None:
    """Speed implied between two photos of one listing, each {lat, lng, accuracy_m, captured_at}.
    Movement inside the two GPS error circles doesn't count, so a few meters of drift between
    photos taken a second apart isn't "impossible"."""
    if not prev or not cur:
        return None
    try:
        t0 = datetime.fromisoformat(prev["captured_at"])
        t1 = datetime.fromisoformat(cur["captured_at"])
    except (KeyError, TypeError, ValueError):
        return None
    moved = distance_m(prev["lat"], prev["lng"], cur["lat"], cur["lng"]) - (prev.get("accuracy_m") or 0) - (cur.get("accuracy_m") or 0)
    if moved <= 0:
        return 0.0
    hours = max(abs((t1 - t0).total_seconds()), 1.0) / 3600
    return round(moved / 1000 / hours, 1)
