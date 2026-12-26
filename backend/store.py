"""Accounts, saved reports, share links, and property listings in SQLite.

One file, no server to run. Set DATABASE_PATH to keep it somewhere durable;
on Cloud Run the container disk is wiped on every deploy (see README.md)."""

import hashlib
import hmac
import json
import math
import os
import secrets
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone

import db
import listing_rules

DATABASE_PATH = db.DATABASE_PATH
PBKDF2_ITERATIONS = 600_000

_lock = db.lock

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    email TEXT NOT NULL UNIQUE,
    name TEXT,
    password_hash TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS reports (
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    id TEXT NOT NULL,
    body TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (user_id, id)
);
CREATE TABLE IF NOT EXISTS shares (
    token TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    report_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (user_id, report_id),
    FOREIGN KEY (user_id, report_id) REFERENCES reports(user_id, id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS listings (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    category TEXT NOT NULL,
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    price INTEGER NOT NULL,
    lot_sqm REAL,
    floor_sqm REAL,
    lat REAL NOT NULL,
    lon REAL NOT NULL,
    place TEXT NOT NULL,
    town TEXT,
    province TEXT,
    seller_type TEXT NOT NULL,
    prc_license TEXT,
    contact_name TEXT NOT NULL,
    contact_phone TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS listings_near ON listings (status, lat, lon);
CREATE INDEX IF NOT EXISTS listings_owner ON listings (user_id);
-- Files live on disk under UPLOAD_DIR, named by their SHA-256
CREATE TABLE IF NOT EXISTS documents (
    id TEXT PRIMARY KEY,
    listing_id TEXT NOT NULL REFERENCES listings(id) ON DELETE CASCADE,
    type TEXT NOT NULL,
    filename TEXT NOT NULL,
    mime TEXT NOT NULL,
    size INTEGER NOT NULL,
    sha256 TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    review_note TEXT,
    uploaded_at TEXT NOT NULL,
    reviewed_at TEXT
);
CREATE INDEX IF NOT EXISTS documents_listing ON documents (listing_id);
-- Public photos of a listing. Files live in storage.py under photos/, named by their SHA-256
CREATE TABLE IF NOT EXISTS photos (
    id TEXT PRIMARY KEY,
    listing_id TEXT NOT NULL REFERENCES listings(id) ON DELETE CASCADE,
    sha256 TEXT NOT NULL,
    mime TEXT NOT NULL,
    size INTEGER NOT NULL,
    alt TEXT NOT NULL,
    position INTEGER NOT NULL,
    uploaded_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS photos_listing ON photos (listing_id, position);
CREATE INDEX IF NOT EXISTS documents_status ON documents (status);
-- Every change to a listing, each one fingerprinted together with the one before
CREATE TABLE IF NOT EXISTS listing_events (
    listing_id TEXT NOT NULL REFERENCES listings(id) ON DELETE CASCADE,
    seq INTEGER NOT NULL,
    kind TEXT NOT NULL,
    payload TEXT NOT NULL,
    created_at TEXT NOT NULL,
    prev_hash TEXT NOT NULL,
    hash TEXT NOT NULL,
    PRIMARY KEY (listing_id, seq)
);
"""


def _migrate(conn: sqlite3.Connection) -> None:
    user_cols = {r[1] for r in conn.execute("PRAGMA table_info(users)")}
    if "google_sub" not in user_cols:
        # Google's stable account ID, for people who sign in with Google
        conn.execute("ALTER TABLE users ADD COLUMN google_sub TEXT")
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS users_google ON users (google_sub)")
    cols = {r[1] for r in conn.execute("PRAGMA table_info(listings)")}
    if "details" not in cols:
        conn.execute("ALTER TABLE listings ADD COLUMN details TEXT NOT NULL DEFAULT '{}'")
    if "title_status" not in cols:
        # What the seller said about the title when posting: "attached", or
        # "none" when they confirmed they have no title to show
        conn.execute("ALTER TABLE listings ADD COLUMN title_status TEXT")
    for old, new in listing_rules.RENAMED.items():
        conn.execute("UPDATE listings SET category = ? WHERE category = ?", (new, old))
    # Where each photo came from (capture.py, media_check.py). The phone's position itself is never kept.
    photo_cols = {r[1] for r in conn.execute("PRAGMA table_info(photos)")}
    for col, kind in MEDIA_PROOF_COLS:
        if col not in photo_cols:
            conn.execute(f"ALTER TABLE photos ADD COLUMN {col} {kind}")
    conn.commit()


# "camera" (SmartLand's camera) or "upload"; when it was taken; meters from the pin and the phone's
# accuracy; what the file says about AI and editing. The same columns are on listing_videos (migration 008).
MEDIA_PROOF_COLS = (
    ("source", "TEXT NOT NULL DEFAULT 'upload'"),
    ("taken_at", "TEXT"),
    ("distance_m", "INTEGER"),
    ("accuracy_m", "INTEGER"),
    ("check_label", "TEXT"),
    ("check_detail", "TEXT"),
)


def _setup(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    _migrate(conn)


db.on_open(_setup)


def _db() -> sqlite3.Connection:
    return db.conn()


def _now() -> str:
    return db.now()


# Passwords ------------------------------------------------------------------

def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, iterations, salt, digest = stored.split("$")
        check = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), int(iterations))
        return hmac.compare_digest(check.hex(), digest)
    except ValueError:
        return False


# Users ----------------------------------------------------------------------

def _public_user(row: sqlite3.Row) -> dict:
    return {"id": row["id"], "email": row["email"], "name": row["name"], "email_verified": bool(row["email_verified"])}


def create_user(email: str, password: str, name: str | None) -> dict | None:
    """Returns the new user, or None when the email is taken."""
    user_id = uuid.uuid4().hex
    with _lock:
        try:
            _db().execute(
                "INSERT INTO users (id, email, name, password_hash, created_at) VALUES (?, ?, ?, ?, ?)",
                (user_id, email.lower(), name, hash_password(password), _now()),
            )
            _db().commit()
        except sqlite3.IntegrityError:
            return None
    return {"id": user_id, "email": email.lower(), "name": name, "email_verified": False}


def authenticate(email: str, password: str) -> dict | None:
    with _lock:
        row = _db().execute("SELECT * FROM users WHERE email = ?", (email.lower(),)).fetchone()
    if row and verify_password(password, row["password_hash"]):
        return _public_user(row)
    return None


# Accounts made with Google have no password. "!" can't match any PBKDF2 hash,
# so password sign-in stays closed until the person sets one.
NO_PASSWORD = "!"


def google_user(sub: str, email: str, name: str | None) -> dict:
    """The account for a Google sign-in: the one already linked to this Google
    account, else the one with the same (Google-verified) email, which gets
    linked, else a new one."""
    email = email.lower()
    with _lock:
        conn = _db()
        row = conn.execute("SELECT * FROM users WHERE google_sub = ?", (sub,)).fetchone()
        if row is None:
            row = conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
            if row is not None:
                conn.execute("UPDATE users SET google_sub = ?, name = COALESCE(name, ?), email_verified = 1 WHERE id = ?", (sub, name, row["id"]))
            else:
                user_id = uuid.uuid4().hex
                conn.execute(
                    "INSERT INTO users (id, email, name, password_hash, created_at, google_sub, email_verified) VALUES (?, ?, ?, ?, ?, ?, 1)",
                    (user_id, email, name, NO_PASSWORD, _now(), sub),
                )
            conn.commit()
            row = conn.execute("SELECT * FROM users WHERE google_sub = ?", (sub,)).fetchone()
    return _public_user(row)


def get_user(user_id: str) -> dict | None:
    with _lock:
        row = _db().execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    return _public_user(row) if row else None


# Reports --------------------------------------------------------------------

def list_reports(user_id: str) -> list[dict]:
    with _lock:
        rows = _db().execute(
            """SELECT r.body, s.token FROM reports r
               LEFT JOIN shares s ON s.user_id = r.user_id AND s.report_id = r.id
               WHERE r.user_id = ? ORDER BY r.created_at DESC""",
            (user_id,),
        ).fetchall()
    return [{**json.loads(row["body"]), "shareToken": row["token"]} for row in rows]


def put_report(user_id: str, report: dict) -> None:
    body = {k: v for k, v in report.items() if k != "shareToken"}
    with _lock:
        _db().execute(
            """INSERT INTO reports (user_id, id, body, created_at) VALUES (?, ?, ?, ?)
               ON CONFLICT (user_id, id) DO UPDATE SET body = excluded.body""",
            (user_id, report["id"], json.dumps(body), report.get("createdAt") or _now()),
        )
        _db().commit()


def delete_report(user_id: str, report_id: str) -> bool:
    with _lock:
        cur = _db().execute("DELETE FROM reports WHERE user_id = ? AND id = ?", (user_id, report_id))
        _db().commit()
    return cur.rowcount > 0


def share_report(user_id: str, report_id: str) -> str | None:
    """Returns the share token for a saved report, creating one if needed."""
    with _lock:
        if not _db().execute("SELECT 1 FROM reports WHERE user_id = ? AND id = ?", (user_id, report_id)).fetchone():
            return None
        row = _db().execute("SELECT token FROM shares WHERE user_id = ? AND report_id = ?", (user_id, report_id)).fetchone()
        if row:
            return row["token"]
        token = secrets.token_urlsafe(12)
        _db().execute(
            "INSERT INTO shares (token, user_id, report_id, created_at) VALUES (?, ?, ?, ?)",
            (token, user_id, report_id, _now()),
        )
        _db().commit()
    return token


def unshare_report(user_id: str, report_id: str) -> None:
    with _lock:
        _db().execute("DELETE FROM shares WHERE user_id = ? AND report_id = ?", (user_id, report_id))
        _db().commit()


def shared_report(token: str) -> dict | None:
    with _lock:
        row = _db().execute(
            """SELECT r.body FROM shares s JOIN reports r ON r.user_id = s.user_id AND r.id = s.report_id
               WHERE s.token = ?""",
            (token,),
        ).fetchone()
    return json.loads(row["body"]) if row else None


# Listings -------------------------------------------------------------------

LISTING_FIELDS = (
    "category", "title", "description", "price", "lot_sqm", "floor_sqm", "lat", "lon", "place", "town",
    "province", "seller_type", "prc_license", "contact_name", "contact_phone", "details", "title_status", "org_id",
)


def _km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(a))


def _listing(row: sqlite3.Row, viewer_id: str | None = None) -> dict:
    out = {k: row[k] for k in row.keys() if k != "user_id"}
    out["details"] = json.loads(row["details"] or "{}")
    out["mine"] = viewer_id is not None and row["user_id"] == viewer_id
    return out


def _append_event(conn: sqlite3.Connection, listing_id: str, kind: str, payload: dict) -> None:
    """Adds the next fingerprinted event. Call with _lock held, inside the same commit."""
    last = conn.execute(
        "SELECT seq, hash FROM listing_events WHERE listing_id = ? ORDER BY seq DESC LIMIT 1", (listing_id,)
    ).fetchone()
    seq, prev = (last["seq"] + 1, last["hash"]) if last else (1, listing_rules.GENESIS)
    at = _now()
    fingerprint = listing_rules.event_hash(prev, seq, kind, payload, at)
    conn.execute(
        "INSERT INTO listing_events (listing_id, seq, kind, payload, created_at, prev_hash, hash, sig) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (listing_id, seq, kind, listing_rules.canonical(payload), at, prev, fingerprint, listing_rules.event_signature(fingerprint)),
    )


def create_listing(user_id: str, data: dict) -> dict:
    listing_id = secrets.token_urlsafe(9)
    now = _now()
    values = [json.dumps(data.get(k) or {}) if k == "details" else data.get(k) for k in LISTING_FIELDS]
    public = {k: data.get(k) for k in ("category", "title", "price", "lot_sqm", "floor_sqm", "lat", "lon", "place", "seller_type", "details")}
    with _lock:
        conn = _db()
        conn.execute(
            f"""INSERT INTO listings (id, user_id, {", ".join(LISTING_FIELDS)}, status, created_at, updated_at)
                VALUES (?, ?, {", ".join("?" for _ in LISTING_FIELDS)}, 'active', ?, ?)""",
            (listing_id, user_id, *values, now, now),
        )
        _append_event(conn, listing_id, "listed", public)
        conn.commit()
    return get_listing(listing_id, user_id)


def get_listing(listing_id: str, viewer_id: str | None = None) -> dict | None:
    """Active listings for everyone; sold ones too, so old links still explain themselves"""
    with _lock:
        row = _db().execute("SELECT * FROM listings WHERE id = ? AND status != 'removed'", (listing_id,)).fetchone()
    return _listing(row, viewer_id) if row else None


def public_listing_dates() -> list[tuple[str, str]]:
    """(id, updated_at) of every active listing, newest change first, for the sitemap"""
    with _lock:
        rows = _db().execute("SELECT id, updated_at FROM listings WHERE status = 'active' ORDER BY updated_at DESC").fetchall()
    return [(r["id"], r["updated_at"]) for r in rows]


def listing_owner(listing_id: str) -> str | None:
    with _lock:
        row = _db().execute("SELECT user_id FROM listings WHERE id = ? AND status != 'removed'", (listing_id,)).fetchone()
    return row["user_id"] if row else None


def listing_poster(listing_id: str) -> dict | None:
    """Who posted a listing, and the org it was posted for (None for solo sellers)"""
    with _lock:
        row = _db().execute("SELECT user_id, org_id FROM listings WHERE id = ? AND status != 'removed'", (listing_id,)).fetchone()
    return {"user_id": row["user_id"], "org_id": row["org_id"]} if row else None


def listings_near(lat: float, lon: float, radius_km: float, category: str | None = None, limit: int = 100) -> dict:
    """Active listings within radius_km of a point, nearest first, and the count
    per category in that circle"""
    # A bounding box keeps the scan to the indexed rows near the point; the
    # exact distance then trims the corners
    dlat = radius_km / 111.0
    dlon = radius_km / (111.0 * max(0.2, math.cos(math.radians(lat))))
    with _lock:
        rows = _db().execute(
            "SELECT * FROM listings WHERE status = 'active' AND lat BETWEEN ? AND ? AND lon BETWEEN ? AND ?",
            (lat - dlat, lat + dlat, lon - dlon, lon + dlon),
        ).fetchall()
    counts: dict[str, int] = {}
    matched = []
    for row in rows:
        d = _km(lat, lon, row["lat"], row["lon"])
        if d > radius_km:
            continue
        counts[row["category"]] = counts.get(row["category"], 0) + 1
        if category is None or row["category"] == category:
            matched.append({**_listing(row), "distance_km": round(d, 2)})
    matched.sort(key=lambda r: r["distance_km"])
    return {"counts": counts, "count": len(matched), "listings": matched[:limit]}


def user_listings(user_id: str) -> list[dict]:
    with _lock:
        rows = _db().execute(
            "SELECT * FROM listings WHERE user_id = ? AND status != 'removed' ORDER BY created_at DESC", (user_id,)
        ).fetchall()
    return [_listing(r, user_id) for r in rows]


def set_listing_status(user_id: str, listing_id: str, status: str) -> dict | None:
    """Marks a seller's own listing active, sold, or removed. None if it isn't theirs."""
    with _lock:
        conn = _db()
        cur = conn.execute(
            "UPDATE listings SET status = ?, updated_at = ? WHERE id = ? AND user_id = ? AND status != 'removed'",
            (status, _now(), listing_id, user_id),
        )
        if cur.rowcount:
            _append_event(conn, listing_id, "status", {"status": status})
        conn.commit()
    if cur.rowcount == 0:
        return None
    return get_listing(listing_id, user_id) if status != "removed" else {"id": listing_id, "status": "removed"}


def set_listing_price(user_id: str, listing_id: str, price: int) -> dict | None:
    """Changes the asking price. The old and new prices go on the public record,
    so a price can't move quietly between buyers."""
    with _lock:
        conn = _db()
        row = conn.execute(
            "SELECT price FROM listings WHERE id = ? AND user_id = ? AND status != 'removed'", (listing_id, user_id)
        ).fetchone()
        if row is None:
            return None
        if row["price"] != price:
            conn.execute("UPDATE listings SET price = ?, updated_at = ? WHERE id = ?", (price, _now(), listing_id))
            _append_event(conn, listing_id, "price", {"from": row["price"], "to": price})
            conn.commit()
    return get_listing(listing_id, user_id)


def listing_events(listing_id: str) -> list[dict]:
    with _lock:
        rows = _db().execute("SELECT * FROM listing_events WHERE listing_id = ? ORDER BY seq", (listing_id,)).fetchall()
    return [{**dict(r), "payload": json.loads(r["payload"])} for r in rows]


# Documents ------------------------------------------------------------------

def list_documents(listing_id: str) -> list[dict]:
    with _lock:
        rows = _db().execute("SELECT * FROM documents WHERE listing_id = ? ORDER BY uploaded_at", (listing_id,)).fetchall()
    return [dict(r) for r in rows]


def get_document(doc_id: str) -> dict | None:
    with _lock:
        row = _db().execute("SELECT * FROM documents WHERE id = ?", (doc_id,)).fetchone()
    return dict(row) if row else None


def add_document(listing_id: str, doc_type: str, filename: str, mime: str, size: int, sha256: str) -> dict:
    doc_id = secrets.token_urlsafe(9)
    with _lock:
        conn = _db()
        conn.execute(
            """INSERT INTO documents (id, listing_id, type, filename, mime, size, sha256, status, uploaded_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?)""",
            (doc_id, listing_id, doc_type, filename, mime, size, sha256, _now()),
        )
        _append_event(conn, listing_id, "document", {"id": doc_id, "type": doc_type, "sha256": sha256})
        conn.commit()
    return get_document(doc_id)


# Photos ---------------------------------------------------------------------

def list_photos(listing_id: str) -> list[dict]:
    with _lock:
        rows = _db().execute("SELECT * FROM photos WHERE listing_id = ? ORDER BY position, uploaded_at", (listing_id,)).fetchall()
    return [dict(r) for r in rows]


def photos_for(listing_ids: list[str]) -> dict[str, list[dict]]:
    """Photos for many listings at once, for search results"""
    if not listing_ids:
        return {}
    marks = ", ".join("?" for _ in listing_ids)
    with _lock:
        rows = _db().execute(
            f"SELECT * FROM photos WHERE listing_id IN ({marks}) ORDER BY position, uploaded_at", listing_ids
        ).fetchall()
    out: dict[str, list[dict]] = {}
    for r in rows:
        out.setdefault(r["listing_id"], []).append(dict(r))
    return out


def get_photo(photo_id: str) -> dict | None:
    with _lock:
        row = _db().execute("SELECT * FROM photos WHERE id = ?", (photo_id,)).fetchone()
    return dict(row) if row else None


def add_photo(
    listing_id: str, sha256: str, mime: str, size: int, alt: str, proof: dict | None = None, evidence: dict | None = None
) -> dict:
    """`proof`: source, taken_at, distance_m, accuracy_m, check_label, check_detail. `evidence`: the
    private Evidence Bundle from the photo checks (main.upload_photo). The photo's fingerprint, and
    the bundle's digest, go into the listing's record, so a swapped photo or an edited bundle can't
    pass for the original."""
    photo_id = secrets.token_urlsafe(9)
    p = proof or {}
    e = evidence or {}
    now = _now()
    event = {"id": photo_id, "sha256": sha256, "source": p.get("source", "upload"), "distance_m": p.get("distance_m")}
    if evidence:
        event.update(
            {k: e.get(k) for k in ("public_sha256", "dhash", "nonce_id", "capture_mode", "captured_at", "accuracy_m", "distance_to_pin_m", "trust_tier", "photo_trust_score")},
            flags=[f["code"] for f in e.get("flags", [])],
            evidence_sha256=listing_rules.evidence_digest(evidence),
        )
    with _lock:
        conn = _db()
        last = conn.execute("SELECT COALESCE(MAX(position), -1) AS p FROM photos WHERE listing_id = ?", (listing_id,)).fetchone()
        conn.execute(
            """INSERT INTO photos (id, listing_id, sha256, mime, size, alt, position, uploaded_at,
                                   source, taken_at, distance_m, accuracy_m, check_label, check_detail,
                                   public_sha256, dhash, trust_tier, trust_score, trust_flags, capture_mode, captured_at, evidence)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (photo_id, listing_id, sha256, mime, size, alt, last["p"] + 1, now, p.get("source", "upload"), p.get("taken_at"),
             p.get("distance_m"), p.get("accuracy_m"), p.get("check_label"), p.get("check_detail"),
             e.get("public_sha256"), e.get("dhash"), e.get("trust_tier"), e.get("photo_trust_score"),
             json.dumps(e["flags"]) if evidence else None, e.get("capture_mode"), e.get("captured_at"),
             listing_rules.canonical(evidence) if evidence else None),
        )
        _append_event(conn, listing_id, "photo", event)
        conn.commit()
    return get_photo(photo_id)


def other_fingerprints(listing_id: str) -> list[tuple[str, str]]:
    """(listing_id, dhash) for every photo on every other listing"""
    with _lock:
        rows = _db().execute("SELECT listing_id, dhash FROM photos WHERE dhash IS NOT NULL AND listing_id != ?", (listing_id,)).fetchall()
    return [(r["listing_id"], r["dhash"]) for r in rows]


def last_photo_position(listing_id: str) -> dict | None:
    """Where and when the listing's latest located photo was taken, from its Evidence Bundle:
    {lat, lng, accuracy_m, captured_at}"""
    with _lock:
        rows = _db().execute(
            "SELECT evidence FROM photos WHERE listing_id = ? AND evidence IS NOT NULL ORDER BY uploaded_at DESC LIMIT 20", (listing_id,)
        ).fetchall()
    for r in rows:
        e = json.loads(r["evidence"])
        where = e.get("live_gps") or e.get("exif_gps")
        if where and e.get("captured_at"):
            return {"lat": where["lat"], "lng": where.get("lng", where.get("lon")), "accuracy_m": e.get("accuracy_m") or 0, "captured_at": e["captured_at"]}
    return None


# One-time capture tickets (migration 009). Live ones last 15 minutes; offline ones a day,
# so a seller can fetch them in town and shoot where there's no signal.
NONCE_MINUTES = {"live": 15, "offline": 24 * 60}


def issue_nonce(listing_id: str, user_id: str, mode: str) -> dict:
    nonce_id = secrets.token_urlsafe(18)
    issued = datetime.now(timezone.utc)
    expires = issued + timedelta(minutes=NONCE_MINUTES[mode])
    row = {"id": nonce_id, "listing_id": listing_id, "user_id": user_id, "mode": mode, "issued_at": issued.isoformat(), "expires_at": expires.isoformat()}
    with db.transaction() as c:
        c.execute(
            "INSERT INTO capture_nonces (id, listing_id, user_id, mode, issued_at, expires_at) VALUES (?, ?, ?, ?, ?, ?)",
            tuple(row.values()),
        )
    return row


def use_nonce(nonce_id: str, listing_id: str, user_id: str) -> tuple[dict | None, str | None]:
    """Spends a ticket. Returns (ticket, None), or (None, why): "unknown", "used", or "expired".
    A ticket for another listing or person is "unknown"."""
    now = _now()
    with _lock:
        conn = _db()
        row = conn.execute("SELECT * FROM capture_nonces WHERE id = ?", (nonce_id,)).fetchone()
        if row is None or row["listing_id"] != listing_id or row["user_id"] != user_id:
            return None, "unknown"
        if row["used_at"]:
            return None, "used"
        if row["expires_at"] <= now:
            return None, "expired"
        # The WHERE makes it one-time even if two uploads race
        cur = conn.execute("UPDATE capture_nonces SET used_at = ? WHERE id = ? AND used_at IS NULL", (now, nonce_id))
        conn.commit()
        if cur.rowcount == 0:
            return None, "used"
    return {**dict(row), "used_at": now}, None


def delete_photo(listing_id: str, photo_id: str) -> bool:
    with _lock:
        cur = _db().execute("DELETE FROM photos WHERE id = ? AND listing_id = ?", (photo_id, listing_id))
        _db().commit()
    return cur.rowcount > 0


def review_document(doc_id: str, status: str, note: str | None) -> dict | None:
    with _lock:
        conn = _db()
        row = conn.execute("SELECT listing_id, type, sha256 FROM documents WHERE id = ?", (doc_id,)).fetchone()
        if row is None:
            return None
        conn.execute("UPDATE documents SET status = ?, review_note = ?, reviewed_at = ? WHERE id = ?", (status, note, _now(), doc_id))
        _append_event(conn, row["listing_id"], "review", {"id": doc_id, "type": row["type"], "sha256": row["sha256"], "status": status})
        conn.commit()
    return get_document(doc_id)


def documents_for_review(status: str = "pending") -> list[dict]:
    with _lock:
        rows = _db().execute(
            """SELECT d.*, l.title AS listing_title, l.place AS listing_place, l.category AS listing_category
               FROM documents d JOIN listings l ON l.id = d.listing_id
               WHERE d.status = ? AND l.status != 'removed' ORDER BY d.uploaded_at""",
            (status,),
        ).fetchall()
    return [dict(r) for r in rows]


def log_event(listing_id: str, kind: str, payload: dict) -> None:
    """Adds a fingerprinted event to a listing's record, for other modules (videos.py)"""
    with _lock:
        conn = _db()
        _append_event(conn, listing_id, kind, payload)
        conn.commit()
