"""GPS-verified photos: one-time tickets, EXIF checks, dHash duplicates, the Photo Trust Score,
public copies without EXIF, and the sealed Evidence Bundle. See README.md, "GPS-verified photo
anti-fraud engine"."""

import io
import json
import time
from datetime import datetime, timedelta, timezone

import pytest
from PIL import Image

import db
import listing_rules
import photo_verify
from tests import photos
from tests.conftest import LISTING
from tests.test_crm import post_listing

LAT, LON = LISTING["lat"], LISTING["lon"]
RECENT = (datetime.now() - timedelta(days=3)).strftime("%Y:%m:%d %H:%M:%S")
OLD = (datetime.now() - timedelta(days=400)).strftime("%Y:%m:%d %H:%M:%S")
# About 1.1 m of latitude
STEP = 0.00001


def reads(lat=LAT, lon=LON, n=4, accuracy=12.0, wander=True) -> str:
    """The phone's GPS reads over a few seconds. Real phones wander a meter or two."""
    now = time.time() * 1000
    return json.dumps([
        {"lat": lat + (i * 1.5 * STEP if wander else 0), "lng": lon + (i % 2 * STEP if wander else 0), "accuracy_m": accuracy, "timestamp": now - (n - i) * 1500}
        for i in range(n)
    ])


def nonce(client, listing, who, mode="live"):
    res = client.post("/api/photos/capture-nonce", json={"listing_id": listing["id"], "mode": mode}, headers=who.headers)
    assert res.status_code == 201, res.text
    return res.json()


def upload(client, listing, who, data, filename="p.jpg", mime="image/jpeg", **form):
    return client.post(
        f"/api/listings/{listing['id']}/photos",
        data={"alt": "The lot from the road", **{k: str(v) for k, v in form.items()}},
        files={"file": (filename, data, mime)},
        headers=who.headers,
    )


def live_photo(client, listing, who, data, **gps):
    n = nonce(client, listing, who)
    return upload(client, listing, who, data, nonce_id=n["nonce_id"], capture_mode="live", gps_samples=reads(**gps),
                  captured_at=datetime.now(timezone.utc).isoformat())


def flags(photo: dict) -> set[str]:
    return {f["code"] for f in photo["verification"]["flags"]}


@pytest.fixture
def seller(person):
    return person("seller@example.com", verified=True)


@pytest.fixture
def listing(client, seller):
    return post_listing(client, seller)


# Tier A, Tier B, flagged --------------------------------------------------------

def test_live_capture_at_the_lot_is_gold(client, seller, listing):
    # SmartLand's camera makes the photo from the live picture, so it has no EXIF at all
    res = live_photo(client, listing, seller, photos.jpeg(seed=10))
    assert res.status_code == 201, res.text
    v = res.json()["verification"]
    assert (v["tier"], v["capture_mode"], v["exif_status"]) == ("A", "live", "stripped")
    assert 85 <= v["score"] <= 100 and v["distance_to_pin_m"] <= 50 and v["accuracy_m"] == 12
    assert flags(res.json()) == {"exif_camera_only"}
    assert res.json()["proof"]["source"] == "camera"


def test_offline_ticket_is_silver_and_lasts_a_day(client, seller, listing):
    n = nonce(client, listing, seller, mode="offline")
    lasts = datetime.fromisoformat(n["expires_at"]) - datetime.fromisoformat(n["issued_at"])
    assert lasts == timedelta(hours=24)
    assert datetime.fromisoformat(nonce(client, listing, seller)["expires_at"]) - datetime.fromisoformat(n["issued_at"]) <= timedelta(minutes=15, seconds=5)
    res = upload(client, listing, seller, photos.jpeg(seed=11), nonce_id=n["nonce_id"], capture_mode="offline_nonce", gps_samples=reads())
    v = res.json()["verification"]
    assert (v["tier"], v["capture_mode"]) == ("B", "offline_nonce") and 55 <= v["score"] <= 79
    # A live ticket can't be passed off as offline, or the reverse: the ticket decides
    n = nonce(client, listing, seller, mode="offline")
    v = upload(client, listing, seller, photos.jpeg(seed=12), nonce_id=n["nonce_id"], capture_mode="live", gps_samples=reads()).json()["verification"]
    assert (v["tier"], v["capture_mode"]) == ("B", "offline_nonce")


def test_clean_gallery_original_with_matching_gps_is_silver(client, seller, listing):
    data = photos.jpeg(seed=20, make="Apple", model="iPhone 15", taken_at=RECENT, gps=(LAT + 2 * STEP, LON))
    v = upload(client, listing, seller, data).json()["verification"]
    assert (v["tier"], v["exif_status"], v["camera"]) == ("B", "intact", "Apple iPhone 15")
    # 100 - 12 for the gallery is 88, but Silver tops out at 79
    assert v["score"] == 79 and v["distance_to_pin_m"] <= 50
    assert flags({"verification": v}) == {"gallery"}


def test_stripped_messenger_forward_is_flagged_not_trusted(client, seller, listing):
    # Messenger and Viber recompress and drop every EXIF tag
    forwarded = photos.encode(Image.open(io.BytesIO(photos.jpeg(seed=21, make="Apple", gps=(LAT, LON)))), quality=70)
    assert not photo_verify.read_exif(Image.open(io.BytesIO(forwarded)))["present"]
    res = upload(client, listing, seller, forwarded)
    assert res.status_code == 201
    v = res.json()["verification"]
    assert v["tier"] == "flagged" and v["score"] < 55 and v["exif_status"] == "stripped"
    assert {"gallery", "exif_stripped", "no_location"} <= flags(res.json())
    assert next(f for f in v["flags"] if f["code"] == "exif_stripped")["points"] == -4


@pytest.mark.parametrize("software, app", [("Adobe Photoshop 25.0 (Windows)", "Photoshop"), ("Canva", "Canva"), ("GIMP 2.10", "GIMP"), ("Snapseed 2.0", "Snapseed"), ("Adobe Lightroom", "Lightroom")])
def test_editing_apps_are_flagged(client, seller, listing, software, app):
    data = photos.jpeg(seed=30, make="Canon", taken_at=RECENT, gps=(LAT, LON), software=software)
    v = upload(client, listing, seller, data).json()["verification"]
    edited = next(f for f in v["flags"] if f["code"] == "exif_edited")
    assert (v["tier"], v["exif_status"], edited["points"]) == ("flagged", "edited", -10)
    assert app in edited["text"]


def test_stale_and_future_camera_times_lose_points(client, seller, listing):
    old = upload(client, listing, seller, photos.jpeg(seed=31, make="Apple", taken_at=OLD, gps=(LAT, LON))).json()["verification"]
    assert next(f for f in old["flags"] if f["code"] == "exif_stale")["points"] == -6 and old["score"] == 79
    future = (datetime.now() + timedelta(days=30)).strftime("%Y:%m:%d %H:%M:%S")
    later = upload(client, listing, seller, photos.jpeg(seed=32, make="Apple", taken_at=future, gps=(LAT, LON))).json()["verification"]
    assert "exif_stale" in flags({"verification": later})


@pytest.mark.parametrize("north_m, bucket, points", [(30, None, 0), (120, "pin_near", -14), (500, "pin_far", -28)])
def test_distance_to_pin_buckets(client, seller, listing, north_m, bucket, points):
    lat = LAT + north_m / 111_195
    p = live_photo(client, listing, seller, photos.jpeg(seed=40 + north_m), lat=lat).json()
    v = p["verification"]
    assert abs(v["distance_to_pin_m"] - north_m) <= 5
    if bucket is None:
        assert v["tier"] == "A"
    else:
        assert next(f for f in v["flags"] if f["code"] == bucket)["points"] == points
        # 100 - 14 is still Gold; beyond 200 m never is
        assert v["tier"] == ("A" if bucket == "pin_near" else "flagged")


def test_haversine():
    # One degree of latitude is about 111.2 km
    assert photo_verify.distance_m(0, 0, 1, 0) == pytest.approx(111_195, rel=1e-3)
    assert photo_verify.distance_m(LAT, LON, LAT, LON) == 0


# GPS anti-spoofing -------------------------------------------------------------

def test_identical_gps_reads_flag_mock_gps(client, seller, listing):
    v = live_photo(client, listing, seller, photos.jpeg(seed=50), wander=False).json()["verification"]
    mock = next(f for f in v["flags"] if f["code"] == "gps_zero_jitter")
    assert mock["points"] == -22 and v["tier"] == "flagged"


@pytest.mark.parametrize("accuracy, code, points, tier", [(69.0, "fair_accuracy", -8, "A"), (120.0, "weak_accuracy", -18, "B")])
def test_two_accuracy_bands(client, seller, listing, accuracy, code, points, tier):
    # 50 to 99 m costs a little and can still be Gold; 100 m or more can't be
    v = live_photo(client, listing, seller, photos.jpeg(seed=51 + int(accuracy)), accuracy=accuracy).json()["verification"]
    assert next(f for f in v["flags"] if f["code"] == code)["points"] == points
    assert v["tier"] == tier


def test_impossible_travel_between_photos(client, seller, listing):
    assert live_photo(client, listing, seller, photos.jpeg(seed=52)).json()["verification"]["tier"] == "A"
    # 50 km away a few seconds later
    v = live_photo(client, listing, seller, photos.jpeg(seed=53), lat=LAT + 0.45).json()["verification"]
    assert next(f for f in v["flags"] if f["code"] == "impossible_speed")["points"] == -25
    assert v["tier"] == "flagged"


def test_speed_ignores_drift_inside_the_gps_error():
    a = {"lat": LAT, "lng": LON, "accuracy_m": 10, "captured_at": "2026-12-01T00:00:00+00:00"}
    b = {"lat": LAT + 10 * STEP, "lng": LON, "accuracy_m": 10, "captured_at": "2026-12-01T00:00:01+00:00"}
    assert photo_verify.speed_kmh(a, b) == 0
    c = {**b, "lat": LAT + 0.1, "captured_at": "2026-12-01T00:01:00+00:00"}
    assert photo_verify.speed_kmh(a, c) > 120


def test_malformed_gps_reads_are_ignored():
    assert photo_verify.parse_samples("not json") == []
    assert photo_verify.parse_samples(json.dumps([{"lat": "x"}, {"lat": 95, "lng": 0, "accuracy_m": 5}, {"lat": 1, "lng": 2, "accuracy_m": 9999}])) == []
    assert len(photo_verify.parse_samples(json.dumps([{"lat": 1, "lng": 2, "accuracy_m": 5, "timestamp": 1}] * 30))) == photo_verify.MAX_SAMPLES


# Visual fingerprint -------------------------------------------------------------

def _img(data: bytes) -> Image.Image:
    return Image.open(io.BytesIO(data))


def test_dhash_matches_cropped_resized_and_recompressed_copies():
    original = photos.scene(60, size=(800, 600))
    h = photo_verify.dhash(original)
    w, ht = original.size
    cropped = original.crop((int(w * 0.03), int(ht * 0.03), int(w * 0.97), int(ht * 0.97)))
    messenger = _img(photos.encode(cropped.resize((640, 480)), quality=55))
    assert photo_verify.hamming(h, photo_verify.dhash(messenger)) <= photo_verify.DUPLICATE_BITS
    assert photo_verify.hamming(h, photo_verify.dhash(_img(photos.encode(original, fmt="PNG")))) <= 2
    # Different lots are far apart
    assert photo_verify.hamming(h, photo_verify.dhash(photos.scene(61, size=(800, 600)))) > photo_verify.DUPLICATE_BITS


def test_recycled_photo_on_another_listing_is_flagged(client, seller, listing, person):
    scammer = person("scam@example.com", verified=True)
    theirs = post_listing(client, scammer)
    original = photos.scene(70, size=(800, 600))
    assert upload(client, listing, seller, photos.encode(original, make="Apple", taken_at=RECENT, gps=(LAT, LON))).status_code == 201
    copy = photos.encode(original.crop((20, 15, 780, 585)).resize((640, 480)), quality=60)
    res = upload(client, theirs, scammer, copy)
    v = res.json()["verification"]
    assert v["duplicate"] and v["tier"] == "flagged"
    assert next(f for f in v["flags"] if f["code"] == "duplicate")["points"] == -45
    # The other listing's id stays in the private bundle, not in what buyers see
    assert listing["id"] not in res.text
    with db.transaction() as c:
        bundle = json.loads(c.execute("SELECT evidence FROM photos WHERE id = ?", (res.json()["id"],)).fetchone()["evidence"])
    assert bundle["duplicate_listing_ids"] == [listing["id"]]


def test_same_seller_reusing_a_photo_on_one_listing_is_not_a_cross_listing_duplicate(client, seller, listing):
    data = photos.jpeg(seed=71, make="Apple", taken_at=RECENT, gps=(LAT, LON))
    upload(client, listing, seller, data)
    assert not upload(client, listing, seller, data).json()["verification"]["duplicate"]


# Tickets ------------------------------------------------------------------------

def test_ticket_works_once(client, seller, listing):
    n = nonce(client, listing, seller)
    form = {"nonce_id": n["nonce_id"], "capture_mode": "live", "gps_samples": reads()}
    assert upload(client, listing, seller, photos.jpeg(seed=80), **form).status_code == 201
    replay = upload(client, listing, seller, photos.jpeg(seed=81), **form)
    assert replay.status_code == 409 and "already used" in replay.json()["detail"]


def test_expired_ticket_is_refused(client, seller, listing):
    n = nonce(client, listing, seller)
    with db.transaction() as c:
        c.execute("UPDATE capture_nonces SET expires_at = ? WHERE id = ?", ((datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat(), n["nonce_id"]))
    res = upload(client, listing, seller, photos.jpeg(seed=82), nonce_id=n["nonce_id"], capture_mode="live", gps_samples=reads())
    assert res.status_code == 410 and "ran out" in res.json()["detail"]


def test_ticket_only_works_for_its_listing_and_person(client, seller, listing, person):
    other = post_listing(client, seller)
    n = nonce(client, listing, seller)
    assert upload(client, other, seller, photos.jpeg(seed=83), nonce_id=n["nonce_id"]).status_code == 422
    assert upload(client, listing, seller, photos.jpeg(seed=84), nonce_id="made-up").status_code == 422
    stranger = person("stranger@example.com", verified=True)
    assert client.post("/api/photos/capture-nonce", json={"listing_id": listing["id"]}, headers=stranger.headers).status_code == 404
    # A refused ticket isn't spent: it still works on its own listing
    assert upload(client, listing, seller, photos.jpeg(seed=85), nonce_id=n["nonce_id"], gps_samples=reads()).status_code == 201


def test_bad_file_does_not_spend_the_ticket(client, seller, listing):
    n = nonce(client, listing, seller)
    broken = b"\xff\xd8\xff\xe0" + b"\x00" * 200
    assert upload(client, listing, seller, broken, nonce_id=n["nonce_id"]).status_code == 422
    assert upload(client, listing, seller, photos.jpeg(seed=86), nonce_id=n["nonce_id"], gps_samples=reads()).status_code == 201


# Public copy and malformed files ---------------------------------------------------

def test_public_copy_has_no_exif(client, seller, listing):
    data = photos.jpeg(seed=90, make="Apple", model="iPhone 15", software="17.1", taken_at=RECENT, gps=(LAT, LON))
    photo = upload(client, listing, seller, data).json()
    served = client.get(photo["url"])
    assert served.status_code == 200 and served.content != data
    img = _img(served.content)
    assert len(img.getexif()) == 0 and b"Exif" not in served.content and b"iPhone" not in served.content
    assert img.size == _img(data).size
    # The checks still saw the camera, and the private bundle keeps it
    assert photo["verification"]["camera"] == "Apple iPhone 15"


def test_public_copy_turns_rotated_photos_upright():
    img = photos.scene(91, size=(400, 300))
    exif = Image.Exif()
    exif[0x0112] = 6  # Rotated 90 degrees: the camera was held upright
    out = io.BytesIO()
    img.save(out, format="JPEG", exif=exif.tobytes())
    public = _img(photo_verify.public_copy(_img(out.getvalue()), "image/jpeg"))
    assert public.size == (300, 400) and len(public.getexif()) == 0


@pytest.mark.parametrize("fmt, mime", [("PNG", "image/png"), ("WEBP", "image/webp")])
def test_png_and_webp_without_exif_upload_fine(client, seller, listing, fmt, mime):
    res = upload(client, listing, seller, photos.encode(photos.scene(92), fmt=fmt), filename=f"p.{fmt.lower()}", mime=mime)
    assert res.status_code == 201, res.text
    assert res.json()["verification"]["exif_status"] == "stripped"
    assert client.get(res.json()["url"]).headers["content-type"] == mime


@pytest.mark.parametrize("data", [b"\xff\xd8\xff\xe0" + b"\x00" * 50, b"\x89PNG\r\n\x1a\n" + b"junk" * 20, photos.jpeg(seed=93)[:400]])
def test_malformed_files_get_a_clear_422_not_500(client, seller, listing, data):
    res = upload(client, listing, seller, data)
    assert res.status_code in (415, 422), res.text
    assert res.json()["detail"]


def test_malformed_form_fields_never_500(client, seller, listing):
    res = upload(client, listing, seller, photos.jpeg(seed=94), gps_samples="{{{", captured_at="yesterday", lat="12", lon="bad")
    assert res.status_code in (201, 422), res.text


# Evidence Bundle and the record ----------------------------------------------------

def test_evidence_is_sealed_in_the_record(client, seller, listing):
    photo = live_photo(client, listing, seller, photos.jpeg(seed=100)).json()
    record = client.get(f"/api/listings/{listing['id']}/record").json()
    assert record["intact"]
    sealed = next(e for e in record["events"] if e["kind"] == "photo")["payload"]
    for key in ("sha256", "public_sha256", "dhash", "nonce_id", "trust_tier", "photo_trust_score", "flags", "captured_at", "accuracy_m", "distance_to_pin_m", "evidence_sha256"):
        assert key in sealed
    # The raw GPS stays private: only its digest is public
    assert "live_gps" not in sealed and str(round(LAT, 4)) not in json.dumps(sealed)
    check = client.get(f"{photo['url']}/verification").json()
    assert check == {**check, "chain_intact": True, "sealed": True, "file_matches": True, "evidence_matches": True}


def test_editing_a_bundle_or_an_event_is_caught(client, seller, listing):
    photo = live_photo(client, listing, seller, photos.jpeg(seed=101)).json()
    with db.transaction() as c:
        row = c.execute("SELECT evidence FROM photos WHERE id = ?", (photo["id"],)).fetchone()
        bundle = json.loads(row["evidence"])
        bundle["photo_trust_score"] = 100
        bundle["live_gps"]["lat"] += 1
        c.execute("UPDATE photos SET evidence = ? WHERE id = ?", (listing_rules.canonical(bundle), photo["id"]))
    check = client.get(f"{photo['url']}/verification").json()
    assert check["chain_intact"] and not check["evidence_matches"]

    events = client.get(f"/api/listings/{listing['id']}/record").json()["events"]
    assert listing_rules.verify_chain(events)
    tampered = [dict(e) for e in events]
    tampered[-1] = {**tampered[-1], "payload": {**tampered[-1]["payload"], "distance_to_pin_m": 0.0, "photo_trust_score": 99}}
    assert not listing_rules.verify_chain(tampered)
    # Dropping an event breaks the chain too
    assert not listing_rules.verify_chain(events[1:])


def test_hmac_signatures(client, seller, listing, monkeypatch):
    monkeypatch.setenv("AUDIT_HMAC_SECRET", "test-audit-key")
    photo = live_photo(client, listing, seller, photos.jpeg(seed=102)).json()
    events = client.get(f"/api/listings/{listing['id']}/record").json()["events"]
    assert events[-1]["sig"] and client.get(f"{photo['url']}/verification").json()["signed"]
    secret = b"test-audit-key"
    assert listing_rules.verify_chain(events, secret)
    # Someone who rewrites an event and recomputes its hash still can't make the signature
    e = events[-1]
    payload = {**e["payload"], "photo_trust_score": 99}
    forged = {**e, "payload": payload, "hash": listing_rules.event_hash(e["prev_hash"], e["seq"], e["kind"], payload, e["created_at"])}
    assert listing_rules.verify_chain([*events[:-1], forged]) and not listing_rules.verify_chain([*events[:-1], forged], secret)


def test_without_hmac_secret_the_chain_still_works(client, seller, listing, monkeypatch):
    monkeypatch.delenv("AUDIT_HMAC_SECRET", raising=False)
    live_photo(client, listing, seller, photos.jpeg(seed=103))
    record = client.get(f"/api/listings/{listing['id']}/record").json()
    assert record["intact"] and record["events"][-1]["sig"] is None


def test_older_photos_without_checks_still_show(client, seller, listing):
    import store

    store.add_photo(listing["id"], "a" * 64, "image/jpeg", 10, "Old photo")
    shown = client.get(f"/api/listings/{listing['id']}").json()["photos"]
    assert shown[0]["verification"] is None


# Scoring rules ---------------------------------------------------------------------

def test_score_bands_always_match_the_tier():
    clean = {"capture_mode": "live", "nonce_ok": True, "exif": {"stripped": True}, "live": {"accuracy_m": 10}, "jitter": "natural", "distance_m": 10}
    assert listing_rules.photo_trust(clean)["trust_tier"] == "A"
    # Stale camera time on a live photo: still Gold, never under 85
    gold = listing_rules.photo_trust({**clean, "exif": {"stale": True}})
    assert gold["trust_tier"] == "A" and gold["photo_trust_score"] == 94
    # Gold-eligible flags that add up below 85 drop to Silver, held at 79
    near = listing_rules.photo_trust({**clean, "distance_m": 120, "live": {"accuracy_m": 60}})
    assert near["trust_tier"] == "B" and near["photo_trust_score"] == 78
    # An offline ticket alone is 88 before banding, but Silver tops out at 79
    assert listing_rules.photo_trust({**clean, "capture_mode": "offline_nonce"})["photo_trust_score"] == 79
    # A duplicate can never pass, even when everything else is clean
    dup = listing_rules.photo_trust({**clean, "duplicate_ids": ["x"]})
    assert dup["trust_tier"] == "flagged" and dup["photo_trust_score"] <= 54
    # No ticket means gallery, whatever the phone says
    assert listing_rules.photo_trust({**clean, "nonce_ok": False})["capture_mode"] == "gallery"


# Location-first scoring, subscores, and the camera's live preview --------------------

CLEAN = {"capture_mode": "live", "nonce_ok": True, "exif": {"stripped": True}, "live": {"accuracy_m": 10, "spread_m": 1.5, "samples": 4},
         "jitter": "natural", "distance_m": 10}


def codes(t: dict) -> set[str]:
    return {f["code"] for f in t["flags"]}


def test_live_capture_without_exif_is_gold_with_full_subscores():
    t = listing_rules.photo_trust(CLEAN)
    assert (t["trust_tier"], t["photo_trust_score"], t["location_score"], t["integrity_score"]) == ("A", 100, 100, 100)
    assert codes(t) == {"exif_camera_only"}


def test_gallery_photo_with_no_location_is_flagged():
    t = listing_rules.photo_trust({"capture_mode": "gallery", "exif": {"stripped": True}, "live": None, "distance_m": None})
    assert t["trust_tier"] == "flagged" and t["photo_trust_score"] == 100 - 12 - 4 - 50
    assert {"gallery", "exif_stripped", "no_location"} <= codes(t)
    assert (t["location_score"], t["integrity_score"]) == (50, 84)


def test_ticket_without_a_gps_fix_cant_be_gold():
    t = listing_rules.photo_trust({**CLEAN, "live": None, "jitter": "unknown", "distance_m": None})
    assert {"missing_live_gps", "no_location"} <= codes(t) and t["trust_tier"] == "flagged"
    # With the camera's own GPS it isn't "no location", but still not Gold
    t = listing_rules.photo_trust({**CLEAN, "live": None, "jitter": "unknown", "exif_gps": True})
    assert codes(t) >= {"missing_live_gps"} and "no_location" not in codes(t) and t["trust_tier"] == "B"


def test_few_gps_reads_cost_points():
    t = listing_rules.photo_trust({**CLEAN, "live": {**CLEAN["live"], "samples": 2}, "jitter": "unknown"})
    assert next(f for f in t["flags"] if f["code"] == "few_samples")["points"] == -10 and t["photo_trust_score"] == 90


@pytest.mark.parametrize("apart, code, tier", [(120, "gps_mismatch_near", "A"), (500, "gps_mismatch_far", "B")])
def test_without_a_pin_live_and_exif_gps_must_agree(apart, code, tier):
    t = listing_rules.photo_trust({**CLEAN, "distance_m": None, "mismatch_m": apart, "exif_gps": True})
    assert code in codes(t) and t["trust_tier"] == tier


def test_split_scores():
    found = [{"code": "pin_near", "points": -14, "text": ""}, {"code": "fair_accuracy", "points": -8, "text": ""},
             {"code": "gallery", "points": -12, "text": ""}, {"code": "exif_camera_only", "points": 0, "text": ""}]
    assert listing_rules.split_scores(found) == {"location_score": 78, "integrity_score": 88}
    assert listing_rules.split_scores([{"code": "duplicate", "points": -45, "text": ""}, {"code": "ai", "points": -50, "text": ""},
                                       {"code": "exif_edited", "points": -10, "text": ""}])["integrity_score"] == 0


@pytest.mark.parametrize("north_m, accuracy, n, wander", [(10, 12.0, 4, True), (120, 69.0, 4, True), (30, 135.0, 5, True), (10, 12.0, 2, True), (10, 12.0, 4, False)])
def test_live_preview_matches_the_sealed_score(client, seller, listing, north_m, accuracy, n, wander):
    lat = LAT + north_m / 111_195
    gps = reads(lat=lat, n=n, accuracy=accuracy, wander=wander)
    photo = upload(client, listing, seller, photos.jpeg(seed=int(north_m + accuracy + n) * (2 if wander else 3)),
                   nonce_id=nonce(client, listing, seller)["nonce_id"], capture_mode="live", gps_samples=gps).json()
    v = photo["verification"]
    summary = photo_verify.summarize_samples(photo_verify.parse_samples(gps))
    preview = listing_rules.preview_live_score(True, summary["samples"], summary["accuracy_m"], v["distance_to_pin_m"], summary["spread_m"])
    assert (preview["score"], preview["trust_tier"], preview["location_score"], preview["integrity_score"]) == (
        v["score"], v["tier"], v["location_score"], v["integrity_score"])


def test_live_preview_before_a_gps_fix():
    p = listing_rules.preview_live_score(False, 0, None, None, None)
    assert p["trust_tier"] == "flagged" and "missing_live_gps" in codes(p)
    assert listing_rules.preview_live_score(True, 4, 20, 10, 1.5, mode="offline_nonce")["trust_tier"] == "B"


def test_subscores_are_sealed_and_shown(client, seller, listing):
    photo = live_photo(client, listing, seller, photos.jpeg(seed=110), accuracy=69.0).json()
    v = photo["verification"]
    assert (v["location_score"], v["integrity_score"]) == (92, 100)
    check = client.get(f"{photo['url']}/verification").json()
    assert (check["location_score"], check["integrity_score"], check["score"], check["tier"]) == (92, 100, v["score"], "A")
    with db.transaction() as c:
        bundle = json.loads(c.execute("SELECT evidence FROM photos WHERE id = ?", (photo["id"],)).fetchone()["evidence"])
    assert (bundle["location_score"], bundle["integrity_score"]) == (92, 100) and check["evidence_matches"]
    # Still no raw GPS in what buyers get
    assert str(round(LAT, 4)) not in json.dumps(check) + json.dumps(v)
