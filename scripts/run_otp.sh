#!/usr/bin/env bash
# Serve the graph in build/otp/ on http://localhost:8080.
# Run scripts/build_graph.sh first.
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)
GRAPH="$ROOT/build/otp"
HEAP="${OTP_HEAP:-4G}"

cp "$ROOT/otp/router-config.json" "$GRAPH/"
exec "$ROOT/.tools/jdk/bin/java" "-Xmx$HEAP" -jar "$ROOT/.tools/otp.jar" --load --serve "$GRAPH"
