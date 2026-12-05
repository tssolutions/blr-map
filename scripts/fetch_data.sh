#!/usr/bin/env bash
# Download the MARTA GTFS file and the OpenStreetMap data into data/
# (git-ignored), then cut the OpenStreetMap data down to metro Atlanta.
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)
DATA="$ROOT/data"
MARTA_URL="https://itsmarta.com/google_transit_feed/google_transit.zip"
OSM_URL="https://download.geofabrik.de/north-america/us/georgia-latest.osm.pbf"

mkdir -p "$DATA/marta" "$DATA/osm"

if [ ! -f "$DATA/marta/google_transit.zip" ]; then
  echo "Downloading the MARTA GTFS file"
  curl -fsSL -o "$DATA/marta/google_transit.zip.part" "$MARTA_URL"
  mv "$DATA/marta/google_transit.zip.part" "$DATA/marta/google_transit.zip"
fi

if [ ! -f "$DATA/osm/georgia-latest.osm.pbf" ]; then
  echo "Downloading the OpenStreetMap data for Georgia (approximately 360 MB)"
  curl -fsSL -o "$DATA/osm/georgia-latest.osm.pbf.part" "$OSM_URL"
  mv "$DATA/osm/georgia-latest.osm.pbf.part" "$DATA/osm/georgia-latest.osm.pbf"
fi

if [ ! -f "$DATA/osm/atlanta.osm.pbf" ]; then
  echo "Cutting out metro Atlanta"
  uv run -q --no-project --with osmium==4.3.2 python "$ROOT/scripts/extract_osm.py" \
    "$DATA/osm/georgia-latest.osm.pbf" "$DATA/osm/atlanta.osm.pbf"
fi
ls -l "$DATA/marta" "$DATA/osm"
