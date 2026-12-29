"""Download the data of the address search into data/addresses/.

- fulton.csv, dekalb.csv: the address points that the two counties publish,
  with the columns number, street, city, zip, lat, and lon. OpenStreetMap has
  few addresses outside Fulton County.
- tiger-*.zip: the streets and their ranges of house numbers in the other
  counties, from the US Census Bureau (public domain). Gwinnett County does
  not permit others to publish its address points, and the terms of Clayton
  County and Cobb County are not clear, so do not add those files here.
- places.csv: restaurants, shops, and other places from Overture Maps.

A file that exists is skipped. Delete the file to get new data.

Run with:  uv run --no-project --with duckdb==1.4.3 scripts/fetch_addresses.py
"""
import csv
import json
import shutil
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

DST = Path(__file__).resolve().parent.parent / "data" / "addresses"

# The fields of each service: number, the parts of the street name, city, and ZIP code.
SOURCES = {
    "fulton": {
        "url": "https://services1.arcgis.com/AQDHTHDrZzfsFsB5/arcgis/rest/services/Address_Points/FeatureServer/0",
        "number": "StNumber", "city": "PrefCity", "zip": "Zip",
        "street": ["PreMod", "PreDir", "PreType", "Name", "PostType", "PostDir", "PostMod"],
    },
    "dekalb": {
        "url": "https://services2.arcgis.com/IxVN2oUE9EYLSnPE/arcgis/rest/services/Address/FeatureServer/0",
        "number": "ADDRNUM", "city": "POSTAL_CIT", "zip": "ZIPCODE", "street": ["FULLNAME"],
    },
}
TIGER_YEAR = 2026
TIGER_URL = "https://www2.census.gov/geo/tiger/TIGER{year}/ADDRFEAT/tl_{year}_{county}_addrfeat.zip"
TIGER_COUNTIES = {
    "cherokee": "13057", "clayton": "13063", "cobb": "13067", "coweta": "13077", "douglas": "13097",
    "fayette": "13113", "forsyth": "13117", "gwinnett": "13135", "henry": "13151", "paulding": "13223",
    "rockdale": "13247",
}
BBOX = (-84.75, 33.45, -84.05, 34.12)  # the same box as in scripts/extract_osm.py
OVERTURE_CATALOG = "https://stac.overturemaps.org/catalog.json"
MIN_CONFIDENCE = 0.9  # Overture's own estimate, from 0 to 1, that the place exists.
WORKERS = 4  # The services are public. Do not send them more requests at one time.


def ask(url, **query):
    query["f"] = "json"
    request = urllib.request.Request(
        f"{url}?{urllib.parse.urlencode(query)}", headers={"User-Agent": "address-import"})
    for wait in (2, 8, None):
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                answer = json.load(response)
            if "error" not in answer:
                return answer
            problem = answer["error"]
        except (OSError, ValueError) as error:
            problem = error
        if wait is None:
            raise SystemExit(f"{url}: {problem}")
        time.sleep(wait)


def text(value):
    return " ".join(str(value if value is not None else "").split())


def fetch(county, source):
    url = source["url"]
    info = ask(url)
    size = info["maxRecordCount"]
    key = next(f["name"] for f in info["fields"] if f["type"] == "esriFieldTypeOID")
    total = ask(f"{url}/query", where="1=1", returnCountOnly="true")["count"]
    fields = [source["number"], *source["street"], source["city"], source["zip"]]

    def page(offset):
        return ask(f"{url}/query", where="1=1", outFields=",".join(fields), orderByFields=key, outSR=4326,
                   geometryPrecision=6, resultOffset=offset, resultRecordCount=size)["features"]

    part = DST / f"{county}.csv.part"
    seen = written = 0
    with ThreadPoolExecutor(WORKERS) as pool, open(part, "w", newline="", encoding="utf-8") as f:
        out = csv.writer(f)
        out.writerow(["number", "street", "city", "zip", "lat", "lon"])
        for features in pool.map(page, range(0, total, size)):
            seen += len(features)
            for feature in features:
                a, point = feature["attributes"], feature.get("geometry") or {}
                number = text(a[source["number"]])
                street = " ".join(filter(None, (text(a[k]) for k in source["street"])))
                if number in ("", "0") or not street or not isinstance(point.get("x"), (int, float)):
                    continue
                out.writerow([number, street, text(a[source["city"]]), text(a[source["zip"]]), point["y"], point["x"]])
                written += 1
    if seen < total:
        raise SystemExit(f"{county}: the service gave {seen} of {total} points")
    part.rename(DST / f"{county}.csv")
    print(f"{county}: {written} of {total} points have an address", flush=True)


def fetch_tiger(name, county):
    url = TIGER_URL.format(year=TIGER_YEAR, county=county)
    part = DST / f"tiger-{name}.zip.part"
    with urllib.request.urlopen(url, timeout=60) as response, open(part, "wb") as f:
        shutil.copyfileobj(response, f)
    part.rename(DST / f"tiger-{name}.zip")
    print(f"tiger-{name}: {(DST / f'tiger-{name}.zip').stat().st_size // 1024} KB", flush=True)


def fetch_places():
    import duckdb  # Only this step needs the package.

    with urllib.request.urlopen(OVERTURE_CATALOG, timeout=60) as response:
        release = json.load(response)["latest"]
    west, south, east, north = BBOX
    db = duckdb.connect()
    db.execute("INSTALL httpfs; LOAD httpfs; SET s3_region = 'us-west-2'; SET memory_limit = '2GB'")
    part = DST / "places.csv.part"
    # A place is a point, so its box is its position.
    count = db.execute(f"""
        COPY (
            SELECT names.primary AS name, basic_category AS category, confidence,
                addresses[1].freeform AS address, addresses[1].locality AS city, addresses[1].postcode AS zip,
                round(bbox.ymin, 6) AS lat, round(bbox.xmin, 6) AS lon
            FROM read_parquet('s3://overturemaps-us-west-2/release/{release}/theme=places/type=place/*')
            WHERE bbox.xmin BETWEEN {west} AND {east} AND bbox.ymin BETWEEN {south} AND {north}
                AND confidence >= {MIN_CONFIDENCE} AND names.primary IS NOT NULL
                AND coalesce(operating_status, 'open') <> 'permanently_closed'
            ORDER BY id
        ) TO '{part}' (FORMAT csv, HEADER)""").fetchone()[0]
    part.rename(DST / "places.csv")
    print(f"places: {count} from Overture release {release}", flush=True)


def main():
    DST.mkdir(parents=True, exist_ok=True)
    if not (DST / "places.csv").exists():
        fetch_places()
    for name, county in TIGER_COUNTIES.items():
        if not (DST / f"tiger-{name}.zip").exists():
            fetch_tiger(name, county)
    for county, source in SOURCES.items():
        if not (DST / f"{county}.csv").exists():
            fetch(county, source)


if __name__ == "__main__":
    main()
