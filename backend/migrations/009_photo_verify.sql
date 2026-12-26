-- GPS-verified photos (photo_verify.py, listing_rules.photo_trust). See README.md,
-- "GPS-verified photo anti-fraud engine".

-- One-time capture tickets. `live` lasts 15 minutes; `offline` lasts 24 hours, so a seller can
-- fetch it on Wi-Fi in town, shoot at a lot with no signal, and upload back in town.
CREATE TABLE IF NOT EXISTS capture_nonces (
    id TEXT PRIMARY KEY,
    listing_id TEXT NOT NULL REFERENCES listings(id) ON DELETE CASCADE,
    user_id TEXT NOT NULL,
    mode TEXT NOT NULL,
    issued_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    used_at TEXT
);
CREATE INDEX IF NOT EXISTS capture_nonces_listing ON capture_nonces (listing_id);

-- public_sha256: the copy buyers get, with EXIF removed. sha256 stays the original upload's.
-- dhash: 64-bit visual fingerprint, for duplicates across listings.
-- evidence: the private Evidence Bundle (JSON), whose digest is in the listing's record.
ALTER TABLE photos ADD COLUMN public_sha256 TEXT;
ALTER TABLE photos ADD COLUMN dhash TEXT;
ALTER TABLE photos ADD COLUMN trust_tier TEXT;
ALTER TABLE photos ADD COLUMN trust_score INTEGER;
ALTER TABLE photos ADD COLUMN trust_flags TEXT;
ALTER TABLE photos ADD COLUMN capture_mode TEXT;
ALTER TABLE photos ADD COLUMN captured_at TEXT;
ALTER TABLE photos ADD COLUMN evidence TEXT;
CREATE INDEX IF NOT EXISTS photos_dhash ON photos (dhash);

-- HMAC of each event's fingerprint, when AUDIT_HMAC_SECRET is set
ALTER TABLE listing_events ADD COLUMN sig TEXT;
