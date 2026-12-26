"""Builds data/bir_zonal.sqlite, the BIR zonal value lookup the service reads.

Source: BetterGov's copy of the BIR zonal value schedules (CC0-1.0, no account):
https://huggingface.co/datasets/bettergovph/bir-zonal-values

The service reads the SQLite file with the standard library only, so the
production image never needs pyarrow. This script does, once, on your machine:

    pip install -r requirements-etl.txt
    python scripts/build_bir_index.py                       # RDO 103 (Agusan del Norte)
    python scripts/build_bir_index.py --rdo 103 --rdo 104   # several RDOs
    python scripts/build_bir_index.py --rdo all             # nationwide, about 735,000 rows
    python scripts/build_bir_index.py --parquet entries_in_force.parquet   # a file you downloaded

Quirks in the dataset handled here:
- barangay_name is null for about 24% of rows (downtown Butuan and Cabadbaran
  among them), or unmatched to PSGC. Those rows are keyed by zone_label instead.
- Blank street_subdivision cells continue the street above them in the BIR
  sheet when the row has a vicinity, so they're filled down within the sheet.
- department_order is parsed for its year; rows where it can't be are kept
  with a default year and flagged, and pricing lowers their confidence.
- Rows without a positive value_php_per_sqm are dropped and counted.
"""

import argparse
import re
import sqlite3
import sys
import tempfile
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from reference import DEFAULT_DO_YEAR, norm_place, parse_do_year  # noqa: E402

SOURCE_URL = "https://huggingface.co/datasets/bettergovph/bir-zonal-values/resolve/main/data/entries_in_force.parquet"
OUT = ROOT / "data" / "bir_zonal.sqlite"
COLUMNS = [
    "region_name", "province_name", "municipality_name", "barangay_name", "zone_label", "barangay_match",
    "street_subdivision", "vicinity", "classification", "land_group", "value_php_per_sqm", "rdo",
    "department_order", "source_attachment_url", "source_sheet", "source_row",
]

SCHEMA = """
CREATE TABLE zonal (
    region TEXT, province TEXT, province_key TEXT,
    municipality TEXT, muni_key TEXT, is_city INTEGER,
    -- barangay_name when PSGC matched it, otherwise zone_label
    area_key TEXT, area_source TEXT, zone_key TEXT,
    barangay TEXT, zone_label TEXT,
    street TEXT, street_key TEXT, vicinity TEXT, vicinity_key TEXT,
    classification TEXT, land_group TEXT, value REAL,
    do_ref TEXT, do_year INTEGER, do_year_parsed INTEGER,
    rdo TEXT, source_url TEXT
);
CREATE INDEX zonal_muni ON zonal (muni_key);
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
"""


def _text(v) -> str:
    return "" if v is None else str(v).strip()


def _rdo_number(rdo: str) -> str | None:
    m = re.search(r"RDO No\.\s*(\d+)", rdo or "")
    return m.group(1) if m else None


def rows_from(parquet: Path, rdos: set[str] | None):
    import pyarrow.parquet as pq  # build-time only

    table = pq.read_table(parquet, columns=COLUMNS)
    records = table.to_pylist()
    if rdos is not None:
        records = [r for r in records if _rdo_number(r["rdo"]) in rdos]
    # Fill blank streets down within each sheet, in the sheet's own order
    records.sort(key=lambda r: (_text(r["source_attachment_url"]), _text(r["source_sheet"]), r["source_row"] or 0))
    last_street: dict[tuple, str] = {}
    for r in records:
        sheet = (_text(r["source_attachment_url"]), _text(r["source_sheet"]), _text(r["municipality_name"]), _text(r["zone_label"]))
        street = _text(r["street_subdivision"])
        if street:
            last_street[sheet] = street
        elif _text(r["vicinity"]):
            r["street_subdivision"] = last_street.get(sheet, "")
        yield r


def build(parquet: Path, out: Path, rdos: set[str] | None) -> dict:
    tmp = out.with_suffix(".tmp")
    tmp.unlink(missing_ok=True)
    con = sqlite3.connect(tmp)
    con.executescript(SCHEMA)
    kept = dropped = by_zone = unparsed = 0
    batch = []
    for r in rows_from(parquet, rdos):
        value = r["value_php_per_sqm"]
        municipality = _text(r["municipality_name"])
        if value is None or not value > 0 or not municipality:
            dropped += 1
            continue
        barangay, zone = _text(r["barangay_name"]), _text(r["zone_label"])
        if barangay and r["barangay_match"] != "unmatched":
            area_key, area_source = norm_place(barangay), "barangay"
        else:
            area_key, area_source = norm_place(zone), "zone_label"
            by_zone += 1
        year = parse_do_year(_text(r["department_order"]))
        unparsed += year is None
        street, vicinity = _text(r["street_subdivision"]), _text(r["vicinity"])
        batch.append((
            _text(r["region_name"]), _text(r["province_name"]), norm_place(_text(r["province_name"])),
            municipality, norm_place(municipality), int(bool(re.search(r"^city of\b|\bcity$", municipality.lower()))),
            area_key, area_source, norm_place(zone), barangay or None, zone or None,
            street or None, norm_place(street) or None, vicinity or None, norm_place(vicinity) or None,
            _text(r["classification"]).upper(), _text(r["land_group"]).lower() or "other", float(value),
            _text(r["department_order"]) or None, year or DEFAULT_DO_YEAR, int(year is not None),
            _text(r["rdo"]), _text(r["source_attachment_url"]) or None,
        ))
        kept += 1
        if len(batch) >= 5000:
            con.executemany(f"INSERT INTO zonal VALUES ({','.join('?' * 23)})", batch)
            batch.clear()
    con.executemany(f"INSERT INTO zonal VALUES ({','.join('?' * 23)})", batch)
    if kept == 0:
        con.close()
        tmp.unlink()
        raise SystemExit("No rows matched. Check the --rdo numbers.")
    stats = {
        "source": SOURCE_URL,
        "license": "CC0-1.0 (BetterGov PH, from BIR zonal value schedules)",
        "built_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "rdos": "all" if rdos is None else ",".join(sorted(rdos, key=int)),
        "rows": str(kept),
        "dropped_nonpositive": str(dropped),
        "keyed_by_zone_label": str(by_zone),
        "do_year_unparsed": str(unparsed),
    }
    con.executemany("INSERT INTO meta VALUES (?, ?)", stats.items())
    con.commit()
    con.execute("VACUUM")
    con.close()
    tmp.replace(out)
    return stats


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--parquet", type=Path, help="Local copy of entries_in_force.parquet. Downloaded when left out")
    ap.add_argument("--rdo", action="append", help="RDO number to include, or 'all'. Default 103")
    ap.add_argument("--out", type=Path, default=OUT)
    args = ap.parse_args()
    picks = args.rdo or ["103"]
    rdos = None if "all" in picks else {str(int(p)) for p in picks}

    parquet = args.parquet
    if parquet is None:
        parquet = Path(tempfile.mkdtemp(prefix="bir_")) / "entries_in_force.parquet"
        print(f"Downloading {SOURCE_URL}")
        urllib.request.urlretrieve(SOURCE_URL, parquet)
    stats = build(parquet, args.out, rdos)
    print(f"Wrote {args.out}")
    for k, v in stats.items():
        print(f"  {k}: {v}")


if __name__ == "__main__":
    main()
