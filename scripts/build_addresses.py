"""Build build/addresses.db, the file that scripts/address_search.py reads.

The inputs are the files in data/addresses/. scripts/fetch_addresses.py
downloads them.

Tables:
- entry: each street of each city, and each place. The ids are in order of
  importance, and a search depends on that.
- entry_text: the full-text index of the names and the cities in entry.
- number: each known house number. block: the first and the last house number
  on one side of a block, for the counties with no known house numbers.
- block_cell: the grid squares that a block touches. word: each indexed word.
Positions are whole numbers of 0.00001 degree.

Run with:  uv run --no-project --with pyshp==3.0.3 scripts/build_addresses.py
"""
import csv
import math
import sqlite3
import struct
from collections import Counter, defaultdict
from pathlib import Path

from address_search import DIRECTIONS, SHORT, along, cell, index_words, metres
from fetch_addresses import BBOX, TIGER_COUNTIES

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "data" / "addresses"
DST = ROOT / "build" / "addresses.db"
CENTRE = (33.765, -84.392)
POINT_COUNTIES = ("fulton", "dekalb")

LONG = {brief: long.title() for long, brief in reversed(SHORT.items())
        if brief.isalpha() and brief not in DIRECTIONS | {"st", "pt", "jr"}} | {"st": "Street", "pt": "Point"}
# People do not travel to these, or the point is an office with no visitors.
NOT_A_DESTINATION = {
    "atm", "home_service", "technical_service", "professional_service",
    "building_or_construction_service", "corporate_or_business_office", "real_estate_service",
}
MAJOR = {
    "airport", "amusement_park", "aquarium", "college_university", "hospital", "library", "museum", "park",
    "performing_arts_venue", "shopping_mall", "sport_stadium", "stadium_arena", "theatre_venue", "zoo",
}
SAME_PLACE = 150  # metres. Two places of one name inside this distance are one place.


def tidy_street(name):
    """Write a street name with long street types: "MAIN ST NE" becomes "Main Street NE"."""
    out = []
    for i, word in enumerate(name.split()):
        low = word.lower()
        if low in DIRECTIONS:
            out.append(low.upper())
        elif i and low in LONG:
            out.append(LONG[low])
        else:
            out.append(word.capitalize() if word.isupper() and len(word) > 2 else word)
    return " ".join(out)


def tidy_city(name):
    return name.title() if name.isupper() else name


def in_box(lat, lon):
    return BBOX[1] <= lat <= BBOX[3] and BBOX[0] <= lon <= BBOX[2]


def whole(degrees):
    return round(degrees * 1e5)


class Street:
    def __init__(self):
        self.names, self.numbers, self.blocks = Counter(), {}, []


def read_points(streets):
    for county in POINT_COUNTIES:
        with open(SRC / f"{county}.csv", newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                lat, lon = float(row["lat"]), float(row["lon"])
                if not row["number"].isdigit() or not in_box(lat, lon):
                    continue
                name, city = tidy_street(row["street"]), tidy_city(row["city"]) or "Fulton County"
                street = streets[(" ".join(index_words(name)), city)]
                street.names[name] += 1
                # Each apartment has a point. The first point is enough.
                street.numbers.setdefault(int(row["number"]), (lat, lon))


def read_blocks(streets, city_of_zip):
    import shapefile  # Only this step needs the package. The tests do not.

    for county in TIGER_COUNTIES:
        with shapefile.Reader(str(SRC / f"tiger-{county}.zip")) as reader:
            for item in reader.iterShapeRecords(fields=[
                    "FULLNAME", "LFROMHN", "LTOHN", "RFROMHN", "RTOHN", "ZIPL", "ZIPR"]):
                record, points = item.record, [(lat, lon) for lon, lat in item.shape.points]
                if not record["FULLNAME"] or not all(in_box(*p) for p in points):
                    continue
                name = tidy_street(record["FULLNAME"])
                for side in "LR":
                    first, last = record[f"{side}FROMHN"] or "", record[f"{side}TOHN"] or ""
                    if first.isdigit() and last.isdigit():
                        city = city_of_zip.get(record[f"ZIP{side}"]) or f"{county.title()} County"
                        street = streets[(" ".join(index_words(name)), city)]
                        street.names[name] += 1
                        street.blocks.append((int(first), int(last), points))


def read_places():
    with open(SRC / "places.csv", newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    votes = defaultdict(Counter)
    for row in rows:
        if row["city"] and row["zip"]:
            votes[row["zip"][:5]][tidy_city(row["city"])] += 1
    city_of_zip = {code: count.most_common(1)[0][0] for code, count in votes.items()}

    kept = defaultdict(list)
    for row in sorted(rows, key=lambda r: -float(r["confidence"])):
        words = index_words(row["name"])
        if not words or row["category"] in NOT_A_DESTINATION or row["category"].startswith("b2b"):
            continue
        at = float(row["lat"]), float(row["lon"])
        same_name = kept[" ".join(words)]
        if all(metres(*at, *other["at"]) > SAME_PLACE for other in same_name):
            same_name.append({**row, "at": at})
    return [place for group in kept.values() for place in group], city_of_zip


def importance(base, at):
    return base - 0.01 * metres(*at, *CENTRE) / 1000


def write(streets, places, path):
    """Write the file.

    streets: {(words of the name, city): Street}.
    places: rows of places.csv, each with its position in "at".
    path: the output file, which the function replaces.
    Returns {table: number of rows}.
    """
    entries = []  # (importance, kind, name, sub, area, position, Street or None)
    for (_, city), street in streets.items():
        spots = list(street.numbers.values()) or [along(p, 0.5) for _, _, p in street.blocks]
        middle = sum(a for a, _ in spots) / len(spots), sum(o for _, o in spots) / len(spots)
        at = min(spots, key=lambda spot: metres(*spot, *middle))
        size = len(street.numbers) or 10 * len(street.blocks)
        name = street.names.most_common(1)[0][0]
        entries.append((importance(0.6 + 0.1 * math.log10(size), at), "street", name, city, city, at, street))
    for place in places:
        sub = ", ".join(filter(None, (place["address"], tidy_city(place["city"]))))
        area = f"{place['address']} {place['city']}"
        base = 0.9 if place["category"] in MAJOR else 0.5
        entries.append((importance(base, place["at"]), "place", place["name"], sub, area, place["at"], None))
    entries.sort(key=lambda e: (-e[0], e[2], e[3]))

    part = path.with_suffix(".part")
    part.unlink(missing_ok=True)
    path.parent.mkdir(exist_ok=True)
    db = sqlite3.connect(part)
    db.executescript("""
        PRAGMA journal_mode = OFF; PRAGMA synchronous = OFF;
        CREATE TABLE entry (id INTEGER PRIMARY KEY, kind TEXT, name TEXT, sub TEXT, words TEXT, area TEXT,
            lat INTEGER, lon INTEGER);
        CREATE VIRTUAL TABLE entry_text USING fts5 (text, content = '', detail = none, prefix = '1 2 3');
        CREATE TABLE number (street INTEGER, number INTEGER, lat INTEGER, lon INTEGER, cell INTEGER,
            PRIMARY KEY (street, number)) WITHOUT ROWID;
        CREATE TABLE block (id INTEGER PRIMARY KEY, street INTEGER, first INTEGER, last INTEGER, line BLOB);
        CREATE TABLE block_cell (cell INTEGER, block INTEGER, PRIMARY KEY (cell, block)) WITHOUT ROWID;
        CREATE TABLE word (word TEXT PRIMARY KEY, count INTEGER) WITHOUT ROWID;
    """)
    words_seen, block_id = Counter(), 0
    for i, (_, kind, name, sub, area, at, street) in enumerate(entries, 1):
        words, area_words = index_words(name), index_words(area)
        words_seen.update({*words, *area_words})
        db.execute("INSERT INTO entry VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                   (i, kind, name, sub, " ".join(words), " ".join(area_words), whole(at[0]), whole(at[1])))
        db.execute("INSERT INTO entry_text (rowid, text) VALUES (?, ?)", (i, " ".join(words + area_words)))
        if not street:
            continue
        db.executemany("INSERT INTO number VALUES (?, ?, ?, ?, ?)",
                       ((i, n, whole(a), whole(o), cell(a, o)) for n, (a, o) in street.numbers.items()))
        for first, last, points in street.blocks:
            block_id += 1
            flat = [whole(v) for point in points for v in point]
            db.execute("INSERT INTO block VALUES (?, ?, ?, ?, ?)",
                       (block_id, i, first, last, struct.pack(f"<{len(flat)}i", *flat)))
            steps = 1 + int(sum(metres(*a, *b) for a, b in zip(points, points[1:])) // 100)
            cells = {cell(*along(points, s / steps)) for s in range(steps + 1)}
            db.executemany("INSERT INTO block_cell VALUES (?, ?)", ((c, block_id) for c in cells))
    db.executemany("INSERT INTO word VALUES (?, ?)", words_seen.items())
    db.executescript("""
        CREATE INDEX number_cell ON number (cell);
        CREATE INDEX block_street ON block (street);
        INSERT INTO entry_text (entry_text) VALUES ('optimize');
        ANALYZE;
    """)
    db.commit()
    count = {t: db.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in ("entry", "number", "block", "word")}
    db.execute("VACUUM")
    db.close()
    part.rename(path)
    return count


def main():
    places, city_of_zip = read_places()
    streets = defaultdict(Street)
    read_points(streets)
    read_blocks(streets, city_of_zip)
    count = write(streets, places, DST)
    print(f"wrote {DST} ({DST.stat().st_size // 2**20} MB): {len(streets)} streets, {len(places)} places,"
          f" {count['number']} house numbers, {count['block']} block sides, {count['word']} words")


if __name__ == "__main__":
    main()
