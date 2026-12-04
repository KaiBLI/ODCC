#!/bin/bash
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "Gebruik sudo ./uninstall.sh"; exit 1; }
echo "ODCC wordt verwijderd; configuratie en backups blijven behouden."
for f in /etc/supervisor/conf.d/odcc-*.conf /etc/supervisor/conf.d/opendab-control-center.conf /etc/supervisor/conf.d/odr-dabmux.conf; do [ -e "$f" ] && rm -f "$f"; done
rm -f /etc/sudoers.d/odcc
supervisorctl reread || true; supervisorctl update || true
[ -d /home/odr/opendab-control-center ] && mv /home/odr/opendab-control-center "/home/odr/opendab-control-center.removed-$(date +%Y%m%d-%H%M%S)"
echo "ODCC verwijderd; ODR Debian-pakketten zijn behouden."
