#!/usr/bin/env bash
# Download the JDK and the OpenTripPlanner jar into .tools/ (git-ignored).
# Nothing is installed on the system.
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)
TOOLS="$ROOT/.tools"

# OTP 2.10.0 is compiled for Java 25.
OTP_VERSION=2.10.0
OTP_SHA256=5a5d1efd30b19295418ac49ad048c5f5cac341af63dd41d5e2ae5ad9e7b37885
OTP_URL="https://repo1.maven.org/maven2/org/opentripplanner/otp-shaded/$OTP_VERSION/otp-shaded-$OTP_VERSION.jar"

JDK_RELEASE="jdk-25.0.5.1+2"
JDK_FILE="OpenJDK25U-jdk_x64_linux_hotspot_25.0.5.1_2.tar.gz"
JDK_SHA256=760f91b22c3efc9bd1b64ff950598231be82928cc807e30691a0e7a2995a62c0
JDK_URL="https://github.com/adoptium/temurin25-binaries/releases/download/${JDK_RELEASE//+/%2B}/$JDK_FILE"

mkdir -p "$TOOLS"

if [ ! -x "$TOOLS/jdk/bin/java" ]; then
  echo "Downloading $JDK_FILE"
  curl -fsSL -o "$TOOLS/$JDK_FILE" "$JDK_URL"
  echo "$JDK_SHA256  $TOOLS/$JDK_FILE" | sha256sum -c -
  rm -rf "$TOOLS/jdk" && mkdir "$TOOLS/jdk"
  tar -xzf "$TOOLS/$JDK_FILE" -C "$TOOLS/jdk" --strip-components=1
  rm "$TOOLS/$JDK_FILE"
fi
"$TOOLS/jdk/bin/java" -version

if [ ! -f "$TOOLS/otp.jar" ]; then
  echo "Downloading otp-shaded-$OTP_VERSION.jar"
  curl -fsSL -o "$TOOLS/otp.jar.part" "$OTP_URL"
  echo "$OTP_SHA256  $TOOLS/otp.jar.part" | sha256sum -c -
  mv "$TOOLS/otp.jar.part" "$TOOLS/otp.jar"
fi
echo "OTP $OTP_VERSION is at $TOOLS/otp.jar"
