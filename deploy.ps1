# Deploys SmartLand to Cloud Run: the AI service first, then the web app (frontend + backend).
# Usage: ./deploy.ps1   (needs gcloud signed in with access to the project, and billing enabled)

param(
  [string]$Project = "smartland-510911",
  [string]$Region = "asia-southeast1",
  [string]$JwtSecret = $env:SMARTLAND_JWT_SECRET,
  # Comma-separated emails of the people who review listing documents
  [string]$AdminEmails = $env:SMARTLAND_ADMIN_EMAILS,
  # OAuth client ID for "Sign in with Google" (Google Cloud Console > APIs & Services > Credentials)
  [string]$GoogleClientId = $env:SMARTLAND_GOOGLE_CLIENT_ID,
  # Cloud Storage bucket that keeps the database and uploaded files between
  # deploys. The script never creates it: see "Keep data between deploys" in README.md.
  [string]$Bucket = $env:SMARTLAND_BUCKET
)

$ErrorActionPreference = "Stop"
$root = $PSScriptRoot

gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com --project $Project
if ($LASTEXITCODE) { exit $LASTEXITCODE }

# The nearby-places database is built locally and isn't in git. Without it the
# report's "What's nearby" card falls back to OpenStreetMap alone.
if (-not (Test-Path "$root/ai-microservice/data/places_ph.sqlite")) {
  Write-Warning "ai-microservice/data/places_ph.sqlite is missing. Build it first: cd ai-microservice; pip install -r requirements-etl.txt; python -m etl.build_places"
}

# The land valuation must pass its checks (BIR lookups, legal floor, fallbacks) before it ships
$aiPython = "$root/ai-microservice/venv/Scripts/python.exe"
if (-not (Test-Path $aiPython)) { $aiPython = "python" }
& $aiPython "$root/ai-microservice/scripts/validate_valuation.py"
if ($LASTEXITCODE) { Write-Error "Valuation checks failed; not deploying"; exit $LASTEXITCODE }

gcloud run deploy smartland-ai --source "$root/ai-microservice" --project $Project --region $Region `
  --allow-unauthenticated --memory 512Mi --max-instances 3 --quiet
if ($LASTEXITCODE) { exit $LASTEXITCODE }

# The client ID isn't secret and is usually already in backend/.env for local use
if (-not $GoogleClientId -and (Test-Path "$root/backend/.env")) {
  $line = Select-String -Path "$root/backend/.env" -Pattern '^\s*GOOGLE_CLIENT_ID\s*=\s*(.+)$' | Select-Object -First 1
  if ($line) { $GoogleClientId = $line.Matches[0].Groups[1].Value.Trim() }
}
if (-not $GoogleClientId) {
  Write-Warning "SMARTLAND_GOOGLE_CLIENT_ID is not set and backend/.env has no GOOGLE_CLIENT_ID. Sign in with Google will be hidden."
} else {
  Write-Host "Sign in with Google: $GoogleClientId"
}
if (-not $AdminEmails) {
  Write-Warning "SMARTLAND_ADMIN_EMAILS is not set. Nobody can review listing documents."
}
if (-not $JwtSecret) {
  Write-Warning "SMARTLAND_JWT_SECRET is not set. Everyone will be signed out on every restart."
  $bytes = New-Object byte[] 32
  [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
  $JwtSecret = [Convert]::ToBase64String($bytes)
}

$aiUrl = gcloud run services describe smartland-ai --project $Project --region $Region --format "value(status.url)"

# Where the database and uploaded files live
if ($Bucket) {
  gcloud storage buckets describe "gs://$Bucket" --project $Project --format "value(name)" | Out-Null
  if ($LASTEXITCODE) {
    Write-Error "Bucket gs://$Bucket doesn't exist or this account can't see it. Create it first (README.md, Keep data between deploys)."
    exit 1
  }
  Write-Host "Database and uploads are kept in gs://$Bucket"
  $storageVars = "DATABASE_PATH=/data/smartland.db;STORAGE_BUCKET=$Bucket;LITESTREAM_REPLICA_URL=gcs://$Bucket/db"
} else {
  Write-Warning "SMARTLAND_BUCKET is not set. Accounts, listings, and uploads reset on every deploy and whenever the app sits idle."
  $storageVars = "DATABASE_PATH=/tmp/smartland.db;UPLOAD_DIR=/tmp/uploads"
}

# Listing videos go to Cloudflare R2. The keys come from your Windows user
# settings by name, so their values never sit in this file or in git.
function Get-Setting($name) {
  $value = [Environment]::GetEnvironmentVariable($name)
  if (-not $value) { $value = [Environment]::GetEnvironmentVariable($name, "User") }
  return $value
}
$r2Names = "R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY", "R2_BUCKET"
$r2Missing = $r2Names | Where-Object { -not (Get-Setting $_) }
if ($r2Missing) {
  Write-Warning "Listing videos stay off. Missing: $($r2Missing -join ', ')"
  $videoVars = "VIDEO_STORAGE=off"
} else {
  Write-Host "Listing videos are stored in R2 bucket $(Get-Setting 'R2_BUCKET')"
  $videoVars = ($r2Names | ForEach-Object { "$_=$(Get-Setting $_)" }) -join ";"
  $videoVars = "VIDEO_STORAGE=r2;$videoVars"
}

# Huddles and live tours go through LiveKit Cloud. Same rule: values come from your settings by name.
$lkNames = "LIVEKIT_URL", "LIVEKIT_API_KEY", "LIVEKIT_API_SECRET"
$lkMissing = $lkNames | Where-Object { -not (Get-Setting $_) }
if ($lkMissing) {
  Write-Warning "Huddles and live tours stay off. Missing: $($lkMissing -join ', ')"
  $callVars = ""
} else {
  Write-Host "Huddles and live tours use LiveKit at $(Get-Setting 'LIVEKIT_URL')"
  $callVars = ";" + (($lkNames | ForEach-Object { "$_=$(Get-Setting $_)" }) -join ";")
}

# One instance: accounts live in a SQLite file, which instances can't share
gcloud run deploy smartland-web --source "$root" --project $Project --region $Region `
  --allow-unauthenticated --memory 512Mi --max-instances 1 --quiet `
  --set-env-vars "^;^AI_SERVICE_URL=$aiUrl/predict;CORS_ORIGIN=*;JWT_SECRET=$JwtSecret;$storageVars;ADMIN_EMAILS=$AdminEmails;GOOGLE_CLIENT_ID=$GoogleClientId;$videoVars$callVars"
if ($LASTEXITCODE) { exit $LASTEXITCODE }

$webUrl = gcloud run services describe smartland-web --project $Project --region $Region --format "value(status.url)"
Write-Host "SmartLand is live at $webUrl"
