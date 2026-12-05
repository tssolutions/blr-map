#!/usr/bin/env bash
# Copy the app, the plan filter, OTP, the JDK, and the built graph to the
# container that serves them, and start the services there. Run this on the
# machine that built the graph, as a user who can log in to the container and
# use sudo with no password.
#
# Usage: deploy/deploy.sh [host]     The default host is blr-map.
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)
HOST="${1:-blr-map}"

for needed in build/otp/graph.obj .tools/otp.jar .tools/jdk/bin/java; do
  if [ ! -e "$ROOT/$needed" ]; then
    echo "Missing $needed. Do the build steps in README.md first." >&2
    exit 1
  fi
done

ssh "$HOST" 'sudo bash -s' < "$ROOT/deploy/setup.sh"

copy() {
  rsync -a --delete --chown=root:root --rsync-path="sudo rsync" "$@"
}
copy "$ROOT/app/" "$HOST:/opt/blr-map/app/"
copy "$ROOT/scripts/plan_filter.py" "$HOST:/opt/blr-map/plan_filter.py"
copy "$ROOT/.tools/jdk/" "$HOST:/opt/blr-map/jdk/"
copy "$ROOT/.tools/otp.jar" "$HOST:/opt/blr-map/otp.jar"
copy "$ROOT/build/otp/graph.obj" "$ROOT/otp/router-config.json" "$HOST:/opt/blr-map/graph/"
copy "$ROOT/deploy/Caddyfile" "$HOST:/etc/caddy/Caddyfile"
copy "$ROOT/deploy/blr-otp.service" "$HOST:/etc/systemd/system/blr-otp.service"
copy "$ROOT/deploy/blr-plan.service" "$HOST:/etc/systemd/system/blr-plan.service"

ssh "$HOST" 'sudo systemctl daemon-reload &&
  sudo systemctl enable -q blr-otp blr-plan caddy &&
  sudo systemctl restart blr-otp blr-plan &&
  sudo systemctl reload-or-restart caddy'

echo "Waiting for OTP to load the graph"
# The check runs on the container. A firewall between this machine and the
# container can block port 8000. It asks for one trip through the web server
# and the plan filter. The filter answers 502 until OTP is ready.
if ssh "$HOST" 'for _ in $(seq 1 60); do
    curl -sf -o /dev/null http://127.0.0.1:8000/otp/plan \
      -H "Content-Type: application/json" \
      -d "{\"from\":{\"label\":\"A\",\"lat\":33.7726,\"lon\":-84.3655},\"to\":{\"label\":\"B\",\"lat\":33.7284,\"lon\":-84.404},\"time\":\"$(date +%Y-%m-%dT%H:%M:%S%:z)\"}" && exit 0
    sleep 3
  done
  exit 1'; then
  echo "The app answers on port 8000 of $HOST"
  exit 0
fi
echo "OTP did not answer in 3 minutes. Read: ssh $HOST sudo journalctl -u blr-otp -n 50" >&2
exit 1
