#!/usr/bin/env bash
set -euo pipefail
echo "=========================================================="
echo " ODCC v0.5.0-beta.2 UNIVERSAL SERVER PREFLIGHT"
echo "=========================================================="
. /etc/os-release
[[ "${ID:-}" == "debian" ]] || { echo "ERROR: Debian vereist."; exit 1; }
[[ "${VERSION_ID:-}" == "13" ]] || { echo "ERROR: Debian 13 vereist; gevonden ${VERSION_ID:-onbekend}."; exit 1; }
ARCH="$(dpkg --print-architecture)"
case "$ARCH" in
 amd64) PLATFORM="Intel/AMD 64-bit PC/server" ;;
 arm64) PLATFORM="ARM64 server/Raspberry Pi" ;;
 *) echo "ERROR: architectuur $ARCH niet ondersteund. Ondersteund: amd64, arm64."; exit 1 ;;
esac
echo "OK: OS: ${PRETTY_NAME}"
echo "OK: Architectuur: $ARCH"
echo "OK: Platform: $PLATFORM"
FREE_KB="$(df -Pk / | awk 'NR==2 {print $4}')"
[[ "${FREE_KB:-0}" -ge 1048576 ]] || { echo "ERROR: minimaal 1 GB vrije schijfruimte vereist."; exit 1; }
echo "OK: vrije schijfruimte"
