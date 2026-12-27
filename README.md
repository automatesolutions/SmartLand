# SmartLand

SmartLand estimates land prices in the Philippines. Enter a city, town, or barangay, and SmartLand fills in the details from OpenStreetMap, regional figures, and recent news. You get a price per sqm with a likely range, nearby reference prices, a growth score from 0 to 100, and an investment grade from A+ to C-.

## How it fits together

| Part | Folder | Port | What it does |
|---|---|---|---|
| Web app | `frontend/` | 3001 | React + Vite + Tailwind. Check a location, see it on a map, read the report, save, share, print, or download it |
| Backend | `backend/` | 3000 | FastAPI gateway. Accounts, saved reports, share links, and calls to the AI service |
| AI service | `ai-microservice/` | 8002 | FastAPI. `GET /locate` finds a place and its factors, `POST /predict` scores it. See its [README](ai-microservice/README.md) |

The web app calls `/api/...` and the Vite dev server forwards it to the backend on port 3000.

### Backend API

| Method | Path | Sign-in | What it does |
|---|---|---|---|
| GET | `/api/locate?q=` or `?lat=&lon=` | No | Place, map data, factors, and news for a location or a pinned spot |
| GET | `/api/offices?town=&province=&lat=&lon=` | No | Map positions of the assessor, BIR, Registry of Deeds, and planning offices near a lot. `null` for an office that isn't on OpenStreetMap |
| GET | `/api/nearby?lat=&lon=` | No | Hospitals and malls within 10 km. Supermarkets, 7-Eleven, Jollibee, McDonald's, and Mang Inasal within 5 km. Each kind has a count and the nearest 5. 503 when OpenStreetMap can't be reached |
| POST | `/api/analyze` | Optional | Report for a location. Looks the place up itself if the request has no `place` |
| POST | `/api/auth/register`, `/api/auth/login` | No | Returns a JWT that lasts 30 days |
| GET | `/api/auth/config` | No | Which sign-in methods are on (`google_client_id`, or null) |
| POST | `/api/auth/google` | No | Sign in with a Google ID token (`credential`) |
| GET | `/api/auth/me` | Yes | The signed-in account |
| GET, PUT, DELETE | `/api/reports`, `/api/reports/{id}` | Yes | Saved reports in the account |
| POST, DELETE | `/api/reports/{id}/share` | Yes | Turn a public link on or off |
| GET | `/api/shared/{token}` | No | A shared report, read-only |
| GET | `/api/listings?lat=&lon=&radius_km=25&category=` | No | Active listings near a point (every kind when `category` is left out), nearest first, plus the count per category. Phone numbers are left out of search results |
| GET | `/api/listings/{id}` | No | One listing, with the seller's phone number |
| GET | `/api/listings/mine` | Yes | The signed-in seller's listings, active and sold |
| POST | `/api/listings` | Yes | Post a listing. Brokers must give a PRC license number; every seller confirms they may sell. 20 per hour |
| GET | `/api/listings/schema` | No | The fields each kind of listing asks for, the document types, and the credibility points |
| PATCH | `/api/listings/{id}` | Yes | Change your listing's `price` (the old one stays on the record), or mark it `sold` or back to `active` |
| GET | `/api/listings/{id}/record` | No | Every change to a listing with its fingerprint, and whether the chain is intact |
| POST | `/api/listings/{id}/documents` | Yes | Add a document to your listing (multipart: `type`, `file`) |
| GET | `/api/listings/{id}/documents/{doc}/file` | Yes | The file, for the listing's owner and reviewers only |
| POST | `/api/photos/capture-nonce` | Yes | A one-time ticket for one photo on your listing (`listing_id`, `mode`: `live` for 15 minutes or `offline` for 24 hours) |
| POST | `/api/listings/{id}/photos` | Yes | Add a public photo to your listing (multipart: `alt`, `file`, and from SmartLand's camera `nonce_id`, `capture_mode`, `gps_samples`, `captured_at`). JPG, PNG, or WebP, up to 8 MB, 8 per listing. Answers with the photo's trust tier and score |
| GET | `/api/listings/{id}/photos/{photo}` | No | A listing photo, without its EXIF |
| GET | `/api/listings/{id}/photos/{photo}/verification` | No | Whether the record is intact and the photo and its Evidence Bundle are still the ones sealed in it |
| DELETE | `/api/listings/{id}/photos/{photo}` | Yes | Remove a photo from your listing |
| GET | `/api/admin/documents?status=pending` | Reviewer | Documents waiting for review |
| POST | `/api/admin/documents/{doc}/review` | Reviewer | Mark a document `verified` or `rejected`, with a note |
| DELETE | `/api/listings/{id}` | Yes | Remove your listing |
| GET | `/api/reverse?lat=&lon=` | No | Barangay, town, and province for a pinned spot |
| GET | `/api/geocode?q=` | No | A town or barangay by name, without the map survey and news. The Listings page uses it to search by town |

Location lookups wait at most about 20 seconds. The backend keeps repeat answers in memory (`locate` for an hour, or two minutes when OpenStreetMap's survey wasn't back yet; `nearby` for an hour; `offices`, `reverse`, and `geocode` for a day). When the map service runs slow, `nearby` and `offices` answer with what's ready and `"partial": true`, and other lookups answer 504 with a reason the web app shows. The OpenStreetMap survey keeps running in the AI service for up to 30 seconds per mirror, so asking again shortly gets the full answer.

Checking a location works without an account. Guests are limited to 100 reports per 15 minutes per IP address, and signed-in people get their own limit.

### Storage

- **Accounts and saved reports**: SQLite, in `backend/smartland.db` by default. Set `DATABASE_PATH` to move it. Passwords are hashed with PBKDF2-SHA256.
- **Reports on the device**: the web app keeps a copy in `localStorage`. When you sign in, reports saved on the device upload to the account.
- **PostgreSQL with PostGIS** (optional): gives elevation from the 30 m terrain model in `ph.dem30`. Without it, elevation comes from Open-Meteo.
- **MongoDB** (optional): an `agencies` collection with `location`, `name`, `phone`, `email`, and `address`. When a document matches the city, the report shows it under "Before you buy".

Set `JWT_SECRET` to a long random value. Without it, the backend makes a temporary secret and everyone is signed out when it restarts.

### Sign in with Google

People can sign in with a Google account, by the "Continue with Google" button or Google's One Tap prompt, which signs returning people in without a click. The backend checks the ID token's signature against Google's published keys, its audience, issuer, and expiry, and that the email is verified. A Google sign-in with the same email as an existing account signs into that account.

To turn it on:

1. In [Google Cloud Console](https://console.cloud.google.com/apis/credentials), create an OAuth client ID of type **Web application**.
2. Under **Authorized JavaScript origins**, add `http://localhost:3001` and `http://localhost` for local use, and your Cloud Run address.
3. Set `GOOGLE_CLIENT_ID` for the backend (or `SMARTLAND_GOOGLE_CLIENT_ID` before `deploy.ps1`). The frontend reads it from `GET /api/auth/config`, so it's set in one place.

Without it, the Google button is hidden and email sign-in works as before.

### Listings, documents, and the credibility score

Sellers post listings from `/listings/new`. Each kind of property (farm lot, house for sale, house for rent, land for lease, commercial building or warehouse for sale, warehouse for lease, beach property, foreclosure) asks for its own fields, defined once in `backend/listing_rules.py` and served to the form by `GET /api/listings/schema`.

- **Title rule.** Sale listings must come with the land title or proof of rights, or the seller ticks "I don't have a land title or proof of rights to show" (`title_status`: `attached` or `none`). Every listing has a `title_state`: `checked` (a reviewer checked it), `shown` (uploaded, not checked yet), `rejected`, or `none`. Cards and the listing page show it as a badge ("Title checked by SmartLand", "No title shown") next to who's selling, ahead of the credibility score.
- **Photos.** Public photos with alt text, checked by their first bytes like documents, stored under `photos/` next to the documents. The first is the cover on listing cards. Title documents never go here. Every photo gets a Photo Trust Score and a Gold, Silver, or Flagged badge (see GPS-verified photo anti-fraud engine, below).
- **Documents.** Sellers can attach a land title, proof of rights (CLOA or deed of sale), tax declaration, real property tax clearance, lot plan, or other papers: PDF, JPG, PNG, or WebP, up to 10 MB. The server checks the real file type from its first bytes. Files are saved in `UPLOAD_DIR` (default `backend/uploads/`) or a Cloud Storage bucket (see Keep data between deploys), named by their SHA-256, and only the seller and reviewers can open them. Buyers see each document's kind, review status, and fingerprint.
- **Reviews.** People whose emails are in `ADMIN_EMAILS` (comma-separated) review documents at `/reviews`. They check each one with the office that issued it (Registry of Deeds, assessor, treasurer, DAR, DENR) and mark it checked or rejected.
- **Credibility score** (0 to 100). Proof of ownership is worth 40 once checked (15 while only uploaded), the tax declaration and tax clearance 15 each, the lot plan 10, an exact pin with area 10, and an identified seller 10. Rejected documents count for nothing. It shows how much of a listing has documents behind it. It isn't a guarantee.
- **Fingerprints.** A buyer can choose a file the seller sent them on the listing page. The browser works out its SHA-256 and compares it with the uploaded documents, without uploading the file.
- **Record.** Every change to a listing (listed, price changed, document added, document reviewed, sold) is saved as an event whose SHA-256 covers the event before it. `GET /api/listings/{id}/record` returns the events and whether the chain is intact, and the listing page shows the price history. Editing any past event breaks the chain. The chain lives in SmartLand's own database, so it proves changes to anyone who saved an earlier fingerprint; publishing fingerprints somewhere public (for example with OpenTimestamps) would make it independent of SmartLand. With `AUDIT_HMAC_SECRET` set, each new event is also signed with an HMAC of its fingerprint, so a forged event can't pass the server's check even if its hash is recomputed. Without the secret, the plain SHA-256 chain works on its own.

### GPS-verified photo anti-fraud engine

Land buyers and OFW investors hesitate when they cannot tell whether a listing photo is real, current, or recycled from another post. SmartLand solves this with deterministic, auditable photo verification: it pairs live mobile capture and GPS anti-spoofing with camera metadata inspection, 64-bit visual duplicate detection, and a tamper-evident audit chain, giving every listing a transparent 0 to 100 Photo Trust Score and Gold or Silver badge that still works in weak-signal rural areas.

```text
[1. MOBILE CAPTURE]             [2. FILE & EXIF CHECK]          [3. VISUAL FINGERPRINT]
frontend/src/                   backend/main.py                 backend/photo_verify.py
+---------------------------+   +---------------------------+   +---------------------------+
| Request one-time nonce    |   | Read Pillow/exifread EXIF |   | Compute SHA-256 (exact)   |
| capture="environment"     |-->| GPS, DateTime, Make/Model |-->| Compute 64-bit dHash      |
| watchPosition() 3-5 reads |   | Flag Photoshop/Canva/old  |   | Compare cross-listing     |
| Check <50m acc & jitter   |   | Haversine vs. lot pin     |   | Hamming <= 6 = DUPLICATE  |
| (Live OR Offline Nonce)   |   | Strip EXIF on public copy |   |                           |
+---------------------------+   +---------------------------+   +---------------------------+
                                                                              |
                                                                              v
[5. MOBILE END VERIFICATION]    [4. SEAL EVIDENCE BUNDLE]
frontend/src/                   backend/listing_rules.py
+---------------------------+   +-----------------------------------------------------------+
| Show Gold / Silver badge  |<--| Compute 0-100 Photo Trust Score & Tier A / Tier B verdict |
| Location + Integrity N    |   | plus location_score and integrity_score subscores         |
| "How Verified" breakdown  |   | Feed sha256, dhash, exif_gps, live_gps, accuracy_m,       |
| Verify and open (3 checks)|   | distance_to_pin_m, nonce_id, captured_at -> canonical()   |
| Transparent rural notices |   | Seal via event_hash() + verify_chain() from GENESIS       |
+---------------------------+   +-----------------------------------------------------------+
```

```text
Photo Uploaded
 ├── Live camera + unused server nonce + live GPS fix under 100m + no Gold blocker + score >= 85
 │     ==> TIER A: Live Site-Verified (Gold Badge, score 85 to 100)
 ├── Pre-fetched offline nonce uploaded back in town OR untouched gallery original with matching EXIF GPS
 │     ==> TIER B: Offline / Gallery Verified (Silver Badge, score 55 to 79)
 └── No location at all, edited tag, pin > 200m, mock GPS, impossible speed, AI label, OR duplicate dHash <= 6
       ==> FLAGGED: Manual Review / Lower-Trust Disclosure (score < 55; never silently trusted)
```

#### How we verify property photos

1. **Capture proof.** SmartLand gives the seller's phone a one-time server ticket and checks the live GPS: at least 3 reads, accurate to under 100 m, with the small natural movement real phones show, which fake-GPS apps don't. While the camera is open, a live Trust Preview shows the score the next photo would get, with its Location and Integrity subscores and one hint, like "Hold steady for 2 more GPS readings" or "Accuracy 135 m, step into open sky for Gold", so the seller can fix weak GPS before taking the shot. Where there's no signal, the seller fetches offline tickets in town, shoots at the lot, and uploads back in town for the Silver badge.
2. **File and camera inspection.** We read the hidden camera details (EXIF) in the file to catch Photoshop and Canva edits, old photos, stripped Messenger forwards, and photos taken far from the lot. Buyers get a copy with those details removed, so the seller's phone and home location stay private.
3. **Visual fingerprint.** Each photo gets a 64-bit visual fingerprint (dHash) next to its exact SHA-256. A cropped, resized, or Messenger-recompressed copy of a photo on another listing still matches (6 bits or fewer apart), which catches recycled scam photos.
4. **Tamper-evident seal and mobile verification.** Every proof field is locked into the listing's linked hash chain (`listing_rules.py`). Buyers see a Gold or Silver badge on their phone, and "How this photo was verified" opens the full breakdown and checks the seal live. "Verify" on the listing's main photo (`VerifyOnOpen.tsx`) runs the same check on demand and counts up the score.

#### Photo Trust Score

Location comes first: where a photo was taken weighs the most, and missing camera details cost little. Every photo starts at 100, and the deductions add up (the score never goes below 0):

| Check | Clean condition | Deduction |
| :--- | :--- | :--- |
| Any location | Live GPS or EXIF GPS | None at all `-50` (flagged) |
| Live GPS fix | Ticketed photo with a GPS fix | No fix `-35` (blocks Gold) |
| GPS reads | 3 or more | Fewer than 3 `-10` |
| Pin distance | `<= 50 m` from the lot pin | `51 to 200 m` `-14`, `> 200 m` `-28` (flagged) |
| No pin: live vs. EXIF GPS | `<= 50 m` apart | `51 to 200 m` `-14`, `> 200 m` `-28` (blocks Gold) |
| GPS accuracy | `< 50 m`, strong | `50 to 99 m` fair `-8` (still Gold-eligible), `>= 100 m` weak `-18` (blocks Gold) |
| Spoof signals | Natural jitter, believable speed | Zero jitter `-22`, impossible speed `-25` (both flagged) |
| Capture mode | Live camera + valid ticket | Offline ticket `-12`, older reusable pass `-12`, gallery `-12` |
| EXIF metadata | Intact, or SmartLand's camera | Stripped (gallery only) `-4`, stale `-6`, edited `-10` (flagged) |
| Visual dedupe | Unique (`Hamming > 6`) | Cross-listing match `<= 6` `-45` (flagged) |
| AI label | None | Labeled AI-made by `media_check.py` `-50` (flagged) |

Two subscores split the same deductions, each 0 to 100: `location_score` (location, pin, GPS fix, reads, accuracy, jitter, speed) and `integrity_score` (capture mode, EXIF, duplicates, AI). They're sealed in the Evidence Bundle and shown with the score.

How the rules apply in practice:

- **Gold.** A live photo with a one-time ticket and a live GPS fix, scoring 85 or more, with nothing that blocks Gold: no fix, weak accuracy (100 m or more), more than 200 m from the pin or from its own EXIF GPS, zero jitter, impossible speed, no location, an edit, an AI label, or a duplicate. A live photo at 69 m accuracy with no EXIF scores 92 and is Gold. At 120 m it scores 82 and is Silver, shown as 79.
- **Score bands follow the tier.** Gold is held between 85 and 100, Silver between 55 and 79, and Flagged below 55, so the number never disagrees with the badge. An offline ticket alone scores 88 before banding, and shows as Silver 79. A gallery photo with no location scores 34 (`-12 -4 -50`) and is flagged.
- **SmartLand's own camera has no EXIF.** It makes the photo from the live camera picture, so the file never has camera details. For a photo with a ticket, missing EXIF costs nothing: the ticket and the GPS prove more than EXIF would. It costs 4 points only for photos without a ticket. A stripped gallery photo has no location either, since gallery photos are never placed by the phone's GPS, so it's flagged anyway.
- **Live Trust Preview.** `frontend/src/lib/trust.ts` mirrors `preview_live_score()` in `listing_rules.py`, which runs `photo_trust()` itself, so the camera's preview and the sealed score agree for the same GPS reads. The preview's GPS stays on the phone.
- **Ticket rules.** Each ticket works once, only for its listing and the person it was issued to. A reused ticket gets HTTP 409, an expired one 410, and someone else's 422. A ticket is spent only after the file is known to be a real photo. The ticket's own mode decides the capture mode, so a live ticket can't count as offline, or the reverse. A photo whose camera time is more than 10 minutes before its ticket counts as a gallery photo.
- **GPS reads.** The camera page collects up to 5 reads over the last 8 seconds with `watchPosition()`. Every read within 0.2 m of the others counts as zero jitter (mock GPS). Speed is measured from the listing's last located photo, ignoring movement inside both photos' GPS error. Gallery photos are placed by their EXIF GPS, never by where the phone is at upload.
- **Also flagged:** files labeled as AI-made, and photos with nothing to show where they were taken. A future camera time counts as stale.
- **Never HTTP 500.** A file that can't be decoded gets a 422 with a plain reason, and malformed GPS reads or times are ignored.

#### Evidence Bundle and privacy

The checks build a private Evidence Bundle for each photo: the original's SHA-256, the public copy's SHA-256, the dHash, the EXIF summary and EXIF GPS, the live GPS reads, accuracy, distance to the pin, the ticket, capture time, tier, score, flags, and any duplicate listing ids. It's kept in the `photos` table. The listing's public record gets the photo's `sha256`, `public_sha256`, `dhash`, `nonce_id`, `capture_mode`, `captured_at`, `accuracy_m`, `distance_to_pin_m`, `trust_tier`, `photo_trust_score`, `flags`, and `evidence_sha256`, the SHA-256 of the whole bundle. So the raw GPS and EXIF stay private, while changing any of them breaks the seal. `GET /api/listings/{id}/photos/{photo}/verification` re-checks the chain from `GENESIS` (and the HMAC signatures when `AUDIT_HMAC_SECRET` is set), the file's SHA-256, and the bundle's digest, and returns the sealed tier, score, `location_score`, and `integrity_score`. Photos sealed before the subscores existed get them worked out from their flags.

`VerifyOnOpen` (`frontend/src/components/VerifyOnOpen.tsx`) is the buyer's check. It calls that endpoint and shows three results: the photo and its Evidence Bundle match what was sealed (`file_matches`, `evidence_matches`), the record is unbroken from `GENESIS` (`chain_intact`), and the photo is sealed (`sealed`, and `signed` with `AUDIT_HMAC_SECRET`). If any fails, it shows a warning. With `requireVerifyClick`, the photo stays frosted until the buyer taps "Verify and open", for proof views and shared photos. Without it, as on the listing page, the photo shows at once with a "Verify" button. No place name is looked up from the GPS: there's no reverse geocoding and no outside call.

The original upload is kept privately under `photos/` as evidence. Buyers only get the public copy: turned upright, re-saved without EXIF, XMP, or text chunks, with its color profile kept. Photos added before this existed have their EXIF taken out when they're served.

Everything runs on Pillow, with no OpenCV and no paid service. The tests are in `backend/tests/test_photo_verify.py`.

## Run it

Use three terminals from the repo root. The commands are for Windows. On macOS or Linux, use `venv/bin/python`.

```bash
# 1. AI service
cd ai-microservice
venv/Scripts/python -m uvicorn main:app --port 8002

# 2. Backend
cd backend
venv/Scripts/python -m uvicorn main:app --port 3000

# 3. Web app
cd frontend
npm install
npm run dev        # http://localhost:3001
```

Build for production with `npm run build` in `frontend/`. Output goes to `frontend/dist/`.

### Business accounts, leads, the team workspace, and performance

The full plan is in `docs/business-suite.md`.

- **Business accounts.** Brokerages, developers, and agencies create one from Account. Members have one of four roles: owner, admin, member, or guest. Owners and admins invite people by copying a one-time link that expires in 7 days. Brokerages give the broker's PRC license, shown on every listing posted for the business.
- **Leads.** A buyer taps "Message the seller" on a listing. The message becomes a lead on the business's board at `/business/leads`, or on the seller's own board for listings posted as themselves. Buyers who were signed in read replies at `/messages`. Contact details are cleared 2 years after a lead closes (Data Privacy Act of 2012).
- **Team chat and tasks.** Each business has a workspace at `/business/workspace`: #general plus channels owners and admins add, direct messages between two teammates, and @mentions. Open chats check for new messages every 4 seconds while the tab is visible; the nav badge counts new direct messages and mentions. Tasks at `/business/tasks` have an assignee, a due date, and an optional link to a lead or listing. Guests can read but not post. Owners and admins can't read other people's direct messages.
- **Performance.** `/business/performance` shows visits and inquiries per listing over 7, 30, or 90 days, and where they came from. Sellers copy tagged share links for Facebook, TikTok, Instagram, YouTube, Messenger, or a flyer QR code from their listing. Visits are daily totals with nothing that identifies a visitor, and visits from the seller's own team don't count.

Run the backend tests from `backend/` with `venv\Scripts\python -m pytest` (install `requirements-dev.txt` first).

## Deploy

`./deploy.ps1` deploys the AI service and the web app to Cloud Run. Set `SMARTLAND_JWT_SECRET` in your shell first, so sign-ins survive new deploys, and `SMARTLAND_ADMIN_EMAILS` to the reviewers' emails.

Cloud Run's disk is wiped on every deploy and whenever the app sits idle, and it isn't shared between instances. The script runs the web app on one instance, because the database is one SQLite file.

### Keep data between deploys

Without a bucket, the database and uploads sit in `/tmp` and reset often. With one, they last:

- **Database.** [Litestream](https://litestream.io) copies every change to `gs://<bucket>/db` within about a second, and restores the database from there when the app starts (`backend/start.sh`).
- **Uploaded files.** Listing documents and listing photos go straight to `gs://<bucket>/uploads/` (photos under `uploads/photos/`), named by their SHA-256 (`backend/storage.py`). The bucket stays private: files are served only through the backend, which checks who's asking. Listing videos go to Cloudflare R2 instead (`backend/video_storage.py`).

One-time setup (this creates a paid resource, a few cents a month at SmartLand's size):

```powershell
gcloud storage buckets create gs://smartland-data-510911 --project smartland-510911 --location asia-southeast1 --uniform-bucket-level-access --public-access-prevention
$sa = "$(gcloud projects describe smartland-510911 --format 'value(projectNumber)')-compute@developer.gserviceaccount.com"
gcloud storage buckets add-iam-policy-binding gs://smartland-data-510911 --member "serviceAccount:$sa" --role roles/storage.objectAdmin
$env:SMARTLAND_BUCKET = "smartland-data-510911"
./deploy.ps1
```

| Setting | What it does |
|---|---|
| `DATABASE_PATH` | Where the SQLite file lives. Default `backend/smartland.db` |
| `UPLOAD_DIR` | Folder for uploaded files when no bucket is set. Default `uploads/` next to the database |
| `STORAGE_BUCKET` | Keep uploaded files in this Cloud Storage bucket instead (`STORAGE_PREFIX`, default `uploads`) |
| `LITESTREAM_REPLICA_URL` | Copy the database here, for example `gcs://my-bucket/db` |

With `SMARTLAND_BUCKET` set, `deploy.ps1` sets exactly these on the web app:

```
DATABASE_PATH=/data/smartland.db
STORAGE_BUCKET=<bucket>
LITESTREAM_REPLICA_URL=gcs://<bucket>/db
```

When the app starts, it logs a warning that begins "Data won't last" if the database or uploads are under `/tmp`, or if it runs on Cloud Run without Litestream or a bucket. Check the first lines of the Cloud Run logs after a deploy.

## Design

The UI follows `DESIGN.md`: the Apple design system plus SmartLand rules for dark mode, status colors, accessibility, motion, and copy. Tokens live in `frontend/src/styles/tokens.css`. Components use token classes only.

Icons are from [Lucide](https://lucide.dev) (ISC licence). Motion uses [GSAP](https://gsap.com) under its standard no-charge licence.
