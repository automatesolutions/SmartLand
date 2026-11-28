-- Where each listing video came from: SmartLand's camera or an upload, when, how far from the pin,
-- and what the file says about AI or editing. Matches the photo columns in store.py (MEDIA_PROOF_COLS).
ALTER TABLE listing_videos ADD COLUMN source TEXT NOT NULL DEFAULT 'upload';
ALTER TABLE listing_videos ADD COLUMN taken_at TEXT;
ALTER TABLE listing_videos ADD COLUMN distance_m INTEGER;
ALTER TABLE listing_videos ADD COLUMN accuracy_m INTEGER;
ALTER TABLE listing_videos ADD COLUMN check_label TEXT;
ALTER TABLE listing_videos ADD COLUMN check_detail TEXT;
