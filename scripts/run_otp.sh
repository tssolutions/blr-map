#!/usr/bin/env bash
# Serve the graph in build/otp/ on http://localhost:8080.
# Run scripts/build_graph.sh first.
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)
GRAPH="$ROOT/build/otp"
HEAP="${OTP_HEAP:-4G}"

cp "$ROOT/otp/router-config.json" "$GRAPH/"
# The default address of OTP is each network interface. The debug page and
# the APIs of OTP have no access control, so use the loopback address only.
exec "$ROOT/.tools/jdk/bin/java" "-Xmx$HEAP" -jar "$ROOT/.tools/otp.jar" \
  --load --serve --bindAddress 127.0.0.1 "$GRAPH"
