"""Write app/data/places.json, the list of places that the app can find by itself.

The app searches this list in the browser, so the suggestions appear at once
and accept spelling errors. The list has the MARTA stations and the kinds of
place that people travel to. It has no street addresses, shops, or
restaurants: the app asks the address search service for those.

Each place is a row: [name, description, latitude, longitude, minor, other
names...]. "minor" is 1 for a place that few people travel to, and 0 for the
others.
app/places.js reads the rows. Earlier rows win when two places match equally.

Run with:  uv run --no-project --with osmium==4.3.2 scripts/build_places.py
"""
import csv
import io
import json
import math
import zipfile
from pathlib import Path

import osmium

from extract_osm import BBOX

ROOT = Path(__file__).resolve().parent.parent
OSM = ROOT / "data" / "osm" / "georgia-latest.osm.pbf"
MARTA = ROOT / "data" / "marta" / "google_transit.zip"
DST = ROOT / "app" / "data" / "places.json"

# OpenStreetMap tag -> (description, is a major destination)
KINDS = {
    ("aeroway", "aerodrome"): ("Airport", True),
    ("amenity", "arts_centre"): ("Arts center", False),
    ("amenity", "cinema"): ("Cinema", False),
    ("amenity", "college"): ("College", True),
    ("amenity", "community_centre"): ("Community center", False),
    ("amenity", "conference_centre"): ("Conference center", True),
    ("amenity", "courthouse"): ("Courthouse", False),
    ("amenity", "events_venue"): ("Event venue", False),
    ("amenity", "exhibition_centre"): ("Exhibition center", True),
    ("amenity", "hospital"): ("Hospital", True),
    ("amenity", "library"): ("Library", False),
    ("amenity", "marketplace"): ("Market", False),
    ("amenity", "music_venue"): ("Music venue", False),
    ("amenity", "school"): ("School", False),
    ("amenity", "theatre"): ("Theater", False),
    ("amenity", "townhall"): ("Town hall", False),
    ("amenity", "university"): ("University", True),
    ("building", "apartments"): ("Apartments", False),
    ("building", "hospital"): ("Hospital", True),
    ("building", "university"): ("University building", False),
    ("landuse", "cemetery"): ("Cemetery", False),
    ("landuse", "residential"): ("Residential area", False),
    ("landuse", "retail"): ("Shopping area", False),
    ("leisure", "garden"): ("Garden", False),
    ("leisure", "nature_reserve"): ("Nature reserve", False),
    ("leisure", "park"): ("Park", False),
    ("leisure", "stadium"): ("Stadium", True),
    ("place", "city"): ("City", True),
    ("place", "hamlet"): ("Community", False),
    ("place", "neighbourhood"): ("Neighborhood", False),
    ("place", "suburb"): ("Neighborhood", False),
    ("place", "town"): ("City", True),
    ("place", "village"): ("City", True),
    ("shop", "mall"): ("Shopping mall", True),
    ("tourism", "aquarium"): ("Aquarium", True),
    ("tourism", "attraction"): ("Attraction", False),
    ("tourism", "gallery"): ("Gallery", False),
    ("tourism", "hotel"): ("Hotel", False),
    ("tourism", "museum"): ("Museum", True),
    ("tourism", "theme_park"): ("Theme park", True),
    ("tourism", "zoo"): ("Zoo", True),
}
# A place of another kind is in the list if it has a Wikipedia or Wikidata
# tag and one of these keys. Ponce City Market is a building of this type.
NOTABLE_KEYS = {"amenity", "building", "historic", "leisure", "office", "shop", "tourism"}
NOT_A_DESTINATION = {"artwork", "memorial", "monument", "parking", "atm", "fast_food", "information"}

# The middle of the airfield is 1.6 km from the terminal and its station.
# The value is the MARTA station, a description, and more names.
AT_STATION = {
    "Hartsfield–Jackson Atlanta International Airport": (
        "AIRPORT STATION", "Airport, domestic terminal at the MARTA station", ["Atlanta Airport", "ATL"]),
}
SAME_PLACE = 1000  # metres. Two objects of one name inside this distance are one place.
WORDS = {"SEC": "SEC", "MCPHERSON": "McPherson"}


def metres(a, b):
    k = math.cos(math.radians(33.76))
    return math.hypot((a[1] - b[1]) * 111320 * k, (a[0] - b[0]) * 110950)


def title(name):
    return " ".join("-".join(WORDS.get(p, p.capitalize()) for p in w.split("-")) for w in name.split())


def marta_stations():
    """Return {name in the MARTA file: (latitude, longitude)} for the rail stations and the park-and-ride lots."""
    with zipfile.ZipFile(MARTA) as z, z.open("stops.txt") as f:
        return {
            row["stop_name"].strip(): (float(row["stop_lat"]), float(row["stop_lon"]))
            for row in csv.DictReader(io.TextIOWrapper(f, encoding="utf-8-sig"))
            if row["location_type"] == "1"
        }


def describe(tags):
    """Return (description, is major) for the tags of an object, or None if it is not for the list."""
    notable = "wikidata" in tags or "wikipedia" in tags
    for tag in tags:
        if (tag.k, tag.v) in KINDS:
            text, major = KINDS[(tag.k, tag.v)]
            return text, major or notable
    if notable:
        for tag in tags:
            if tag.k in NOTABLE_KEYS and tag.v not in NOT_A_DESTINATION:
                return "Place", True
    return None


def centre(obj):
    """Return the (latitude, longitude) of a node, or of the middle of an area. None if it has no position."""
    if obj.is_node():
        return obj.location.lat, obj.location.lon
    points = [n.location for ring in obj.outer_rings() for n in ring if n.location.valid()]
    if not points:
        return None
    lats, lons = [p.lat for p in points], [p.lon for p in points]
    return (min(lats) + max(lats)) / 2, (min(lons) + max(lons)) / 2


def osm_places():
    """Yield (is major, name, description, position, other names) for each place in the box."""
    named = osmium.filter.KeyFilter("name")
    for obj in osmium.FileProcessor(str(OSM)).with_areas(named).with_filter(named):
        if not (obj.is_node() or obj.is_area()):
            continue
        kind = describe(obj.tags)
        at = kind and centre(obj)
        if not at or not (BBOX[1] <= at[0] <= BBOX[3] and BBOX[0] <= at[1] <= BBOX[2]):
            continue
        name = obj.tags["name"]
        others = [obj.tags[k] for k in ("alt_name", "short_name", "official_name") if k in obj.tags]
        yield kind[1], name, kind[0], at, [o for text in others for o in text.split(";")]


def main():
    stations = marta_stations()
    if len(stations) < 38:
        raise SystemExit(f"the MARTA file has {len(stations)} stations, and MARTA has 38 rail stations")
    rows = []
    for name, at in sorted(stations.items()):
        rail = name.endswith(" STATION")
        short = title(name.removesuffix(" STATION"))
        if rail:
            rows.append((f"{short} station", "MARTA rail station", at, True, [f"{short} MARTA station"]))
        else:
            rows.append((short, "Park-and-ride lot", at, True, []))
    for name, (station, text, others) in AT_STATION.items():
        rows.append((name, text, stations[station], True, others))

    seen = {}
    for name, _, at, _, _ in rows:
        seen.setdefault(name.lower(), []).append(at)
    # Major places first, so that they also stay when two objects have one name.
    for major, name, text, at, others in sorted(osm_places(), key=lambda p: (not p[0], p[1], p[3])):
        spots = seen.setdefault(name.lower(), [])
        if name in AT_STATION or any(metres(at, spot) < SAME_PLACE for spot in spots):
            continue
        spots.append(at)
        rows.append((name, text, at, major, others))

    data = [[name, text, round(at[0], 5), round(at[1], 5), int(not major), *others]
            for name, text, at, major, others in rows]
    lines = ",\n".join(json.dumps(row, ensure_ascii=False, separators=(",", ":")) for row in data)
    DST.write_text(f"[\n{lines}\n]\n", encoding="utf-8")
    print(f"wrote {len(data)} places to {DST} ({DST.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
