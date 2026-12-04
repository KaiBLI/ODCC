#!/bin/bash
set -euo pipefail
[ "$(id -u)" -eq 0 ] || { echo "Gebruik sudo ./backup.sh"; exit 1; }
D=/home/odr/backups/manual-$(date +%Y%m%d-%H%M%S); mkdir -p "$D"
[ -d /home/odr/opendab-control-center/config ] && cp -a /home/odr/opendab-control-center/config "$D/app-config"
[ -d /home/odr/pad ] && cp -a /home/odr/pad "$D/pad"
[ -d /home/odr/config ] && cp -a /home/odr/config "$D/odr-config"
cp -a /etc/supervisor/conf.d "$D/supervisor-conf.d"
echo "Backup gemaakt: $D"
