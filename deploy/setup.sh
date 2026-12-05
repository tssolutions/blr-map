#!/usr/bin/env bash
# Prepare a Debian container to serve the app. Run as root inside the
# container. deploy.sh runs this script on each deploy, so it must be safe to
# run again.
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive

if ! command -v caddy > /dev/null || ! command -v rsync > /dev/null || ! command -v curl > /dev/null \
  || ! command -v python3 > /dev/null; then
  apt-get update -q
  apt-get install -y -q caddy rsync ca-certificates curl python3
fi

# OTP and the plan filter run as this user. It owns no files; root owns /opt/blr-map.
id blr > /dev/null 2>&1 || adduser --system --group --no-create-home --home /opt/blr-map blr
install -d -o root -g root -m 755 /opt/blr-map /opt/blr-map/app /opt/blr-map/graph /opt/blr-map/jdk
