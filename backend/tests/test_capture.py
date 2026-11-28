"""Taken in SmartLand: the camera pass, distance from the pin, AI and editing labels, and the listing record"""

import struct
import time

import jwt
import pytest

import capture
import media_check
import video_storage
from tests.test_crm import LISTING, post_listing


def jpeg(**tags) -> bytes:
    """A tiny JPEG with EXIF make, model, and software, as phones and editors write them"""
    ids = {"make": 0x010F, "model": 0x0110, "software": 0x0131}
    items = [(ids[k], v.encode() + b"\x00") for k, v in tags.items()]
    entries, blobs = b"", b""
    data_at = 8 + 2 + 12 * len(items) + 4
    for tag, raw in items:
        if len(raw) <= 4:
            entries += struct.pack("<HHI", tag, 2, len(raw)) + raw.ljust(4, b"\x00")
        else:
            entries += struct.pack("<HHI", tag, 2, len(raw)) + struct.pack("<I", data_at + len(blobs))
            blobs += raw
    tiff = b"II*\x00" + struct.pack("<I", 8) + struct.pack("<H", len(items)) + entries + b"\x00\x00\x00\x00" + blobs
    app1 = b"Exif\x00\x00" + tiff
    return b"\xff\xd8\xff\xe1" + struct.pack(">H", len(app1) + 2) + app1 + b"\xff\xda\x00\x02" + b"\x11" * 300 + b"\xff\xd9"


def test_reading_what_files_say():
    assert media_check.inspect(jpeg(make="Apple", model="iPhone 15"))["detail"] == "Apple iPhone 15"
    assert media_check.inspect(jpeg(make="Canon", software="Adobe Photoshop 25.0")) == {"label": "edited", "detail": "Edited with Photoshop"}
    assert media_check.inspect(jpeg() + b"<Iptc4xmpExt:DigitalSourceType>http://cv.iptc.org/newscodes/digitalsourcetype/trainedAlgorithmicMedia")["label"] == "ai"
    assert media_check.inspect(jpeg() + b"compositeWithTrainedAlgorithmicMedia")["label"] == "ai_edited"
    assert media_check.inspect(b"\x89PNG\r\n\x1a\n" + b"\x00" * 20 + b"tEXtparameters\x00a house, Steps: 30")["label"] == "ai"
    assert media_check.inspect(jpeg()) == {"label": "unknown", "detail": None}


def add_photo(client, listing, who, data, **form):
    return client.post(
        f"/api/listings/{listing['id']}/photos",
        data={"alt": "The lot from the road", **{k: str(v) for k, v in form.items()}},
        files={"file": ("p.jpg", data, "image/jpeg")},
        headers=who.headers,
    )


def a_pass(client, listing, who) -> str:
    res = client.post(f"/api/listings/{listing['id']}/capture", headers=who.headers)
    assert res.status_code == 200, res.text
    return res.json()["pass"]


def test_photos_taken_in_smartland_and_uploaded(client, person):
    seller, other = person("seller@example.com"), person("other@example.com")
    listing = post_listing(client, seller)
    lat, lon = LISTING["lat"], LISTING["lon"]

    # Only the person who can edit the listing gets a pass
    assert client.post(f"/api/listings/{listing['id']}/capture", headers=other.headers).status_code == 404
    token = a_pass(client, listing, seller)

    # About 220 m from the pin: at the property
    near = add_photo(client, listing, seller, jpeg(), capture_pass=token, lat=lat + 0.002, lon=lon, accuracy=15).json()["proof"]
    assert (near["source"], near["at_property"]) == ("camera", True) and near["taken_at"]
    # About 5.5 km away: taken in SmartLand, but not at the property
    far = add_photo(client, listing, seller, jpeg(make="x"), capture_pass=token, lat=lat + 0.05, lon=lon, accuracy=15).json()["proof"]
    assert (far["source"], far["at_property"]) == ("camera", False)
    # No location, or a phone too unsure of it: no claim either way
    assert add_photo(client, listing, seller, jpeg(make="y"), capture_pass=token).json()["proof"]["at_property"] is None
    assert add_photo(client, listing, seller, jpeg(make="z"), capture_pass=token, lat=lat, lon=lon, accuracy=5000).json()["proof"]["at_property"] is None

    # From the gallery: uploaded, with what the file says
    up = add_photo(client, listing, seller, jpeg(make="Samsung", model="SM-S918B")).json()["proof"]
    assert (up["source"], up["label"], up["detail"], up["at_property"]) == ("upload", "camera", "Samsung SM-S918B", None)
    assert add_photo(client, listing, seller, jpeg(software="Snapseed 2.0")).json()["proof"]["label"] == "edited"
    # An AI-labeled file never counts as taken in SmartLand, even with a pass
    ai = add_photo(client, listing, seller, jpeg() + b"trainedAlgorithmicMedia", capture_pass=token, lat=lat, lon=lon, accuracy=10).json()["proof"]
    assert (ai["source"], ai["label"]) == ("upload", "ai")

    # Buyers see it on the listing, and each photo's fingerprint is in the listing's record
    shown = client.get(f"/api/listings/{listing['id']}").json()["photos"]
    assert shown[0]["proof"]["source"] == "camera"
    record = client.get(f"/api/listings/{listing['id']}/record").json()
    assert record["intact"] and sum(e["kind"] == "photo" for e in record["events"]) == len(shown)


def test_passes_work_only_for_their_listing_person_and_time(client, person):
    seller = person("seller@example.com")
    one, two = post_listing(client, seller), post_listing(client, seller)
    token = a_pass(client, one, seller)
    assert add_photo(client, two, seller, jpeg(), capture_pass=token).json()["proof"]["source"] == "upload"
    expired = jwt.encode({"lid": one["id"], "uid": seller.id, "exp": int(time.time()) - 5}, capture._SECRET, algorithm="HS256")
    assert add_photo(client, one, seller, jpeg(make="a"), capture_pass=expired).json()["proof"]["source"] == "upload"
    assert add_photo(client, one, seller, jpeg(make="b"), capture_pass="made-up").json()["proof"]["source"] == "upload"


@pytest.fixture
def local_videos(tmp_path, monkeypatch):
    monkeypatch.setattr(video_storage, "videos", video_storage.LocalVideos(str(tmp_path / "videos")))


def test_videos_recorded_in_smartland(client, person, local_videos):
    seller = person("seller@example.com")
    listing = post_listing(client, seller)
    mp4 = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 2000

    def record(body):
        res = client.post(f"/api/listings/{listing['id']}/videos", json={"mime": "video/mp4", "size": len(mp4), "duration_s": 20, **body}, headers=seller.headers)
        up = res.json()
        client.put(up["upload"]["url"], content=mp4, headers=up["upload"]["headers"])
        return client.post(f"/api/listings/{listing['id']}/videos/{up['id']}/complete", headers=seller.headers).json()

    taken = record({"capture_pass": a_pass(client, listing, seller), "lat": LISTING["lat"], "lon": LISTING["lon"], "accuracy": 8})["proof"]
    assert (taken["source"], taken["at_property"], taken["label"]) == ("camera", True, "unknown")
    assert record({})["proof"]["source"] == "upload"
    kinds = [e["kind"] for e in client.get(f"/api/listings/{listing['id']}/record").json()["events"]]
    assert kinds.count("video") == 2
