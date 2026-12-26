# SmartLand AI service

This FastAPI service finds a place in the Philippines, measures what's around it, and estimates the land price per sqm, a growth score, and an investment grade. It runs on port 8002. The backend (`../backend`) is its only caller.

## In one paragraph

Estimating provincial land value in the Philippines usually forces buyers, brokers, and lenders to pick between outdated government tax sheets, noisy social media asking prices, or black-box AI guesses nobody can defend. SmartLand's valuation engine solves that with deterministic, auditable math: it starts from the official BIR zonal value for the exact barangay and land type, updates it to today using official Bangko Sentral ng Pilipinas property trends and PSA regional inflation and GDP data, adjusts for local road and amenity access, and returns a calibrated peso-per-square-meter range with a 0 to 100 confidence score and full government citations.

## How we calculate

1. **Official BIR base (legal floor).** We start from the BIR's published zonal value for the barangay or zone and land type. Our estimate never drops below this legal floor.
2. **Time catch-up.** BIR schedules are often years old. We grow them forward to today using BSP residential property trends (60%), PSA regional inflation (30%), and construction material costs (10%).
3. **Economic momentum.** We adjust gently for regional and national economic growth (70% regional GRDP, 30% national GDP).
4. **Zonal-to-market gap.** Zonal values are set for taxes and run below what land sells for. A transparent market-gap multiplier turns them into a realistic market range: a low (`p10`), middle (`p50`), and high (`p90`) price.
5. **Local site quality.** Better road and amenity access raises the price by up to 30%. Remote interior lots go down by up to 25%.
6. **Confidence score (0 to 100).** Every estimate is scored on how recent the BIR Department Order is and how exact the location match is, so nobody guesses blind.

Where BIR has no schedule for a town yet, the estimate comes from nearby reference prices instead (see below), and the confidence score says so.

## Run it

```bash
cd ai-microservice
python -m venv venv
venv/Scripts/python -m pip install -r requirements.txt   # macOS or Linux: venv/bin/python
venv/Scripts/python -m uvicorn main:app --port 8002
```

The service needs internet access for the public APIs below. It has no models to train or download.

## Endpoints

| Method | Path | What it does |
|---|---|---|
| GET | `/locate?q=Sabang, Lipa` | Finds the place and fills in all eight scoring factors, with the source of each |
| GET | `/locate?lat=13.94&lon=121.16` | The same for a spot pinned on the map. The place keeps the pinned coordinates and is named with a Nominatim reverse lookup |
| POST | `/predict` | Scores price and growth from the factors and the coordinates |
| GET | `/offices?town=Lipa&province=Batangas&lat=13.94&lon=121.16` | Finds the city or municipal hall, BIR office, and Registry of Deeds near a lot with Nominatim. Results, including misses, are cached for 7 days |
| GET | `/nearby?lat=13.94&lon=121.16` | Lists hospitals, schools, supermarkets, malls, 7-Eleven, carinderias and restaurants, Jollibee, McDonald's, Mang Inasal, resorts, car rentals, and computer shops around a lot. Each kind has a count within its radius, the nearest 5, and the nearest one even outside the radius. Returns `{categories, partial}`: if Overpass isn't back within 2 seconds, it answers from the Overture copy with `partial: true`, and asking again shortly gets the full list |
| GET | `/reverse?lat=13.94&lon=121.16` | Names a pinned spot (barangay, town, province) without measuring around it |
| GET | `/health` | Health check |
| GET | `/models/info` | Describes the model and data sources |

`/predict` takes the eight factors (`infrastructure_score`, `typhoon_risk`, `gdp_growth`, `population_growth`, `proximity_to_mall`, `proximity_to_school`, `proximity_to_hospital`, `distance_to_amenities`), plus `news_text`, `lat`, `lon`, `place_kind` (`center` or `site`), and `measured`. For the BIR zonal value it also takes `municipality`, `barangay`, `province`, `street`, and `land_class` (a BIR code such as `RR`, `CR`, `A14`, `I`, or `residential`, `commercial`, `agricultural`, `industrial`; default `residential`). The backend fills the place names from `/locate`. Without a BIR match the price comes from the reference prices, and without `lat` and `lon` too, from a national town median with `low` confidence.

## Where the data comes from

| Factor | Source | File |
|---|---|---|
| Coordinates, barangay, city, province, region | OpenStreetMap Nominatim. Falls back to `data/reference_prices.csv` when Nominatim can't be reached | `data_collectors/geocoder.py` |
| Nearest mall, school, hospital, town center; infrastructure score | OpenStreetMap Overpass. One survey per point (about 110 m), sent to every working mirror at once; the first good answer wins | `data_collectors/osm_collector.py` |
| Nearby places | The same Overpass survey, merged with a local copy of Overture Maps Places (`data/places_ph.sqlite`). The same place in both is listed once | `data_collectors/places_db.py`, `osm_collector.py` |
| Elevation | Open-Meteo. The backend replaces it with the PostGIS 30 m terrain model when PostgreSQL is connected | `data_collectors/geocoder.py` |
| Typhoon and flood risk | Regional exposure from `data/regions.csv`, raised for ground below 15 m | `pricing.py` |
| GDP and population growth | `data/regions.csv` | `reference.py` |
| News | Google News RSS, last 12 months, filtered to roads, airports, malls, floods, and similar topics | `data_collectors/news_collector.py` |

Results are cached in memory: places and Overpass surveys for 7 days, news for 6 hours. Public Overpass mirrors often queue for 15 to 25 seconds, so `/locate` waits at most 15 seconds for the survey. Past that, it estimates distances from how far the point is from the closest reference town, and the survey keeps running so `/nearby` finds it cached. A mirror that fails is skipped for 5 minutes. Each factor reports its source as `openstreetmap`, `region`, or `estimate`.

Chains are matched by `brand:wikidata` and by exact brand or name spellings (see `CHAINS` in `osm_collector.py`). Regex searches on names make Overpass scan the whole planet and time out.

## Nearby places database

OpenStreetMap is missing many businesses in the Philippines, especially outside big cities. Around Cabadbaran, for example, it has no 7-Eleven at all, while there are three within 2 km. [Overture Maps Places](https://docs.overturemaps.org/guides/places/) merges business listings from Meta, Microsoft, and others, and has them. It's free under CDLA-Permissive-2.0, and the report credits it.

`etl/build_places.py` copies the Philippine part (about 175,000 places in the kinds the card shows, 40 MB) into `data/places_ph.sqlite`:

```bash
pip install -r requirements-etl.txt     # DuckDB, only needed for this step
python -m etl.build_places              # about a minute, reads Overture's public S3 bucket
```

The file isn't in git. Build it before deploying; `deploy.ps1` warns when it's missing. Without it, the card uses OpenStreetMap alone. Overture publishes a new release monthly; pass a release name such as `2026-09-23.1` to use a specific one.

Places scored below Overture's confidence of 0.6 are left out, 0.4 for restaurants, resorts, car rentals, and computer shops, which come from thinner sources. A place nobody has listed anywhere still won't show, so the report links to a Google Maps search too.

## How the price is estimated

`pricing.estimate_price` picks one of two methods.

**BIR zonal valuation** (`method: bir-zonal-macro-v1`), when `/predict` gets a `municipality` that `data/bir_zonal.sqlite` covers:

```
p50 = Z_BIR(t0) x M_time x M_econ x M_gap x M_site      p10 and p90 use the low and high M_gap
estimate >= Z_BIR(t0) and p10 >= Z_BIR(t0)               the legal floor, always
```

| Term | What it is | Where to change it |
|---|---|---|
| `Z_BIR(t0)` | Zonal value per sqm. Matched from most to least exact: the street or vicinity; the barangay; the BIR zone (`zone_label`) when the barangay isn't named; the municipality. At each level, the exact class code (`RR`, `CR`, `A14`, `I`) first, then the land group. When several rows match, it uses their median | `reference.BirIndex.lookup` |
| `t0` | July 1 of the year in the Department Order (`DO 064-2022` is 2022) | `reference.parse_do_year` |
| `M_time` | Growth from `t0` to today, month by month: 60% BSP RPPI (NCR or outside NCR), 30% PSA CPI, 10% PSA construction materials prices | `data/macro_indices.json` |
| `M_econ` | `1 + 2 x (0.7 x regional GRDP + 0.3 x national GDP - 5) / 100`, clamped to 0.90 to 1.25 | `ECON_*` in `pricing.py` |
| `M_gap` | 1.35 to 1.90 for commercial land in a city, 1.20 to 1.55 for everything else. `p50` uses the geometric middle | `GAP_RANGES` in `pricing.py` |
| `M_site` | Roads and amenities against what's typical at that distance, 0.75 to 1.30 | `_site_multiplier` |

`confidence_score` starts at 100 and loses points in three places:

- **Department Order age:** 5 per year, up to 45. It loses the full 45 when the year can't be read.
- **Match precision:** 0 for a street, 5 for a barangay, 10 for a BIR zone, 20 for the municipality, and 25 with no BIR match. It loses 5 more when the class code wasn't found, up to 25 in all.
- **Distance:** half a point per km past 8 km from the closest reference locality, up to 15. Without BIR, 1 point per km, up to 30.

`confidence` is `high` from 70, `medium` from 45, and `low` below.

**Comparables** (`method: comparables-v2`), when there's no BIR match, the index is missing or unreadable, or no municipality was sent:

1. Take the five reference localities closest to the point. Drop any whose log price is more than 3 scaled median absolute deviations from the others, but always keep the closest. Average the rest in log space, weighted by inverse squared distance.
2. Beyond 4 km from the closest one, pull the estimate toward a floor, fading over 18 km: ₱300 to ₱2,500 for open land, ₱1,500 to ₱6,000 for the center of a town with no reference price.
3. Compare the site's factors with what's typical at that distance. Better roads and closer amenities raise the price, and worse ones lower it, by at most -25% or +30%.

Here `confidence` is `high` within 8 km of a reference locality with measured map data, `medium` within 25 km, and `low` beyond that.

`/predict` keeps every field it always had (`predicted_price_sqm`, `price_low`, `price_high`, `confidence`, `comps`, and the rest). It adds `p10`, `p50`, `p90`, `bir_zonal_floor`, `bir_do_ref`, `bir_do_year`, `bir_match_tier` (`street`, `barangay`, `zone_label`, `municipality`, or `static_fallback`), `bir_match` (the matched municipality, zone, class, RDO, and BIR source file), `multipliers` (`m_time`, `m_econ`, `m_gap`, `m_site`, and the gap range used), and `confidence_score`. With `static_fallback` the BIR fields are null. The backend passes them on in the report's `valuation`.

The growth score (0 to 100) is a weighted sum of infrastructure, regional GDP growth, population growth, access to amenities, typhoon and flood risk, and the tone of the news. Grades: above 80 is A+, above 60 is A to B+, above 40 is B to C, and the rest is C-.

## Reference data

`data/reference_prices.csv` lists 84 localities with typical asking-price ranges per sqm for residential lots. `data/regions.csv` holds regional typhoon exposure and approximate PSA growth figures. Both are starting points compiled for this project. They are not official BIR zonal values or appraisals. The price uses them only where `data/bir_zonal.sqlite` has no match.

To improve the estimates, edit the CSV files and restart the service. Add more localities near the areas people check most, and replace the ranges with zonal values or recent sales when you have them. Check regional figures against [psa.gov.ph](https://psa.gov.ph).

## BIR zonal values

`data/bir_zonal.sqlite` holds BIR zonal values from [BetterGov PH's dataset](https://huggingface.co/datasets/bettergovph/bir-zonal-values) (CC0-1.0, public domain, no account needed), which is compiled from the BIR's published schedules. It's in git and ships in the image. The service reads it with Python's built-in `sqlite3`, so production never needs `pyarrow`. The current file covers RDO 103 (Agusan del Norte, 5,150 rows: Butuan, Cabadbaran, and 10 towns).

To rebuild it, or to add RDOs:

```bash
pip install -r requirements-etl.txt
python scripts/build_bir_index.py                       # RDO 103; downloads the 4.5 MB Parquet file
python scripts/build_bir_index.py --rdo 103 --rdo 104   # several RDOs
python scripts/build_bir_index.py --rdo all             # nationwide, about 735,000 rows
```

What the build handles:

- About 1 in 4 rows has no `barangay_name`, or one that didn't match PSGC. Downtown Cabadbaran's `POBLACION 1-12` and Butuan's district zones are among them. Those rows are keyed by `zone_label`. A numbered zone covers its range, so "Poblacion 5" finds `POBLACION 1-12`.
- Names are normalized: lowercase, no punctuation or bracketed notes, no leading "City of" or trailing "City". "Cabadbaran", "Cabadbaran City", and "City of Cabadbaran" are the same place. The map's "Agao Pob. (Bgy. 3)" finds BIR's "AGAO (DISTRICT 1)".
- Blank street cells continue the street above them in the BIR sheet, so they're filled down.
- The Department Order year is read with `(19|20)\d{2}`. When it can't be, the row gets year 2010 and the lowest Department Order score.
- Rows without a value above zero are dropped and counted.

Where BIR has no match, the index file is missing or corrupt, or a lookup fails, the price falls back to `reference_prices.csv`. It never errors.

`data/macro_indices.json` holds the BSP RPPI, PSA CPI, PSA construction materials, PSA GRDP, and national GDP figures, each with its source and how exact it is. Each value is a year-on-year percent keyed by year (`2024`), quarter (`2025-Q1`), or month (`2025-03`), and the most precise one wins. Past the last period, the last rate carries on. Several values are approximate or assumed, and the file says which. Replace them with the official releases as they come out. To use a region's own CPI, add a series named after the region (as in `regions.csv`). The valuation never downloads anything and calls no paid APIs.

## Checks before deploying

```bash
venv/Scripts/python scripts/validate_valuation.py       # deploy.ps1 runs this and stops if it fails
venv/Scripts/python -m pip install -r requirements-dev.txt
venv/Scripts/python -m pytest tests                     # the same checks plus unit tests
```

The checks cover:

- Cabadbaran's `POBLACION 1-12` zone
- Butuan residential and commercial lookups
- "Cabadbaran" against "City of Cabadbaran"
- The legal floor: `estimate >= Z_BIR` and `p10 >= Z_BIR`
- The fallback to reference prices when a town is missing or the index is absent or corrupt, with `/predict` still answering 200
- That the valuation code imports no network libraries and `pyarrow` never loads

## Other folders

- `etl/import_geodata.py` loads the DEM rasters in `geodata/rasters/` into PostGIS (`ph.dem30`). The backend reads elevation from that table.
- `etl/build_places.py` builds the nearby places database (see above).
- `utils/dem_downloader.py` downloads more DEM tiles.

## Configuration

| Variable | Default | Use |
|---|---|---|
| `NOMINATIM_URL` | public Nominatim | Point at your own Nominatim server for heavy use |
| `NOMINATIM_EMAIL` | none | Contact email sent to Nominatim, as its usage policy asks |
| `SMARTLAND_USER_AGENT` | `SmartLand/1.0 (...)` | User agent for all outgoing requests |

The public Nominatim and Overpass servers allow light use only. For production traffic, run your own or use a paid provider.
