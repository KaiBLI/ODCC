#!/bin/bash
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
echo "ODCC portable update: automatische backup + installer."
exec "$HERE/install.sh"
