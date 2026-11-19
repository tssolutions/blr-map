#!/usr/bin/env bash
# Build the OTP graph in build/otp/ from the Beltline feed, the MARTA feed
# with infill stops, and the OpenStreetMap data for metro Atlanta.
# Run scripts/fetch_tools.sh and scripts/fetch_data.sh first.
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)
GRAPH="$ROOT/build/otp"
JAVA="$ROOT/.tools/jdk/bin/java"
# The build of metro Atlanta needs approximately 5 GB.
HEAP="${OTP_BUILD_HEAP:-8G}"

mkdir -p "$GRAPH"
python3 "$ROOT/scripts/build_feed.py"
python3 "$ROOT/scripts/check_feed.py"
python3 "$ROOT/scripts/patch_marta.py"

# OTP finds its inputs by file name: "gtfs" in a zip name, and ".osm.pbf".
cp "$ROOT/build/beltline-gtfs.zip" "$GRAPH/beltline-gtfs.zip"
ln -sf "$ROOT/data/osm/atlanta.osm.pbf" "$GRAPH/atlanta.osm.pbf"
cp "$ROOT/otp/build-config.json" "$ROOT/otp/router-config.json" "$GRAPH/"

"$JAVA" "-Xmx$HEAP" -jar "$ROOT/.tools/otp.jar" --build --save "$GRAPH"
ls -l "$GRAPH/graph.obj"
