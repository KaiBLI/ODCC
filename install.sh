#!/bin/bash
set -Eeuo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"; APP=/home/odr/opendab-control-center; BACKROOT=/home/odr/backups; STAMP=$(date +%Y%m%d-%H%M%S)
trap 'echo "ERROR: installatie gestopt op regel $LINENO."' ERR
[ "$(id -u)" -eq 0 ] || { echo "Gebruik: sudo ./install.sh"; exit 1; }
echo "=========================================================="; echo " ODCC v0.5.0-beta.3a UNIVERSAL PC / SERVER INSTALLER"; echo "=========================================================="
"$HERE/preflight.sh"; export DEBIAN_FRONTEND=noninteractive
apt-get update
# ODR-AudioEnc is packaged by Debian in the non-free component.
# Add a dedicated ODCC source file only when the package has no candidate.
if ! apt-cache policy odr-audioenc 2>/dev/null | grep -q 'Candidate: [^()]'; then
  echo "INFO: odr-audioenc heeft geen APT candidate; Debian non-free wordt ingeschakeld."
  . /etc/os-release
  CODENAME="${VERSION_CODENAME:-trixie}"
  cat > /etc/apt/sources.list.d/odcc-non-free.sources <<EOF
Types: deb
URIs: http://deb.debian.org/debian
Suites: ${CODENAME} ${CODENAME}-updates
Components: non-free
Signed-By: /usr/share/keyrings/debian-archive-keyring.gpg

Types: deb
URIs: http://security.debian.org/debian-security
Suites: ${CODENAME}-security
Components: non-free
Signed-By: /usr/share/keyrings/debian-archive-keyring.gpg
EOF
  apt-get update
fi

if ! apt-cache show odr-audioenc >/dev/null 2>&1; then
cat >/etc/apt/sources.list.d/odcc-nonfree.sources <<'ODCCSOURCE'
Types: deb
URIs: https://deb.debian.org/debian
Suites: trixie trixie-updates
Components: non-free
Signed-By: /usr/share/keyrings/debian-archive-keyring.gpg
ODCCSOURCE
apt-get update
fi
apt-get install -y python3 python3-venv python3-pip supervisor ffmpeg curl ca-certificates rsync sudo odr-dabmux odr-audioenc odr-padenc
for x in odr-dabmux odr-audioenc odr-padenc ffmpeg supervisorctl; do command -v "$x" >/dev/null || { echo "ERROR: $x ontbreekt"; exit 1; }; done
ffmpeg -hide_banner -h filter=alimiter 2>&1 | grep -q '^Filter alimiter$' || { echo "ERROR: FFmpeg alimiter ontbreekt"; exit 1; }
id odr >/dev/null 2>&1 || useradd --create-home --shell /bin/bash odr
mkdir -p "$BACKROOT"
if [ -d "$APP" ]; then B="$BACKROOT/portable-install-$STAMP"; mkdir -p "$B"; cp -a "$APP" "$B/opendab-control-center"; mkdir -p "$B/config"; cp -a /home/odr/config/dabmux*.conf "$B/config/" 2>/dev/null || true; cp -a /etc/supervisor/conf.d "$B/supervisor-conf.d"; echo "Backup: $B"; fi
OLD_PROJECT=""; if [ -f "$APP/config/project.json" ]; then OLD_PROJECT=$(mktemp); cp "$APP/config/project.json" "$OLD_PROJECT"; fi
mkdir -p "$APP" /home/odr/config /home/odr/logs /home/odr/pad /home/odr/timeshift "$APP/logs"
# run/ (live audio levels, encoder bitrates), logs/ and everything ODCC saves in config/ are created on
# the server, not shipped: --delete must not remove them. config/ holds the project, the scheduler state,
# the uploaded logo and theme (config/branding/), the audio gains, and whatever ODCC saves there later,
# so the whole folder is protected (P) rather than file by file. Files the repo ships in config/ are still
# copied in; project.json and the scheduler state are never overwritten.
rsync -a --delete --filter='P /config/**' --exclude config/project.json --exclude config/scheduler-state.json --exclude /run/ --exclude /logs/ "$HERE/app/" "$APP/"
mkdir -p "$APP/config" "$APP/logs"
if [ -n "$OLD_PROJECT" ]; then cp "$OLD_PROJECT" "$APP/config/project.json"; rm -f "$OLD_PROJECT"; else cp "$HERE/app/config/project.example.json" "$APP/config/project.json"; fi
rm -rf "$APP/venv"
python3 -m venv "$APP/venv"
"$APP/venv/bin/pip" install --upgrade pip
"$APP/venv/bin/pip" install --requirement "$HERE/requirements.txt"
"$APP/venv/bin/pip" check
supervisorctl stop odcc-audio-limiter-manager >/dev/null 2>&1 || true
rm -f /etc/supervisor/conf.d/odcc-audio-limiter-manager.conf "$APP/tools/odcc_audio_limiter_manager.py" "$APP/config/audio-limiter.json"
for f in "$HERE"/supervisor/*.conf; do install -m 0644 "$f" /etc/supervisor/conf.d/; done
install -m 0440 "$HERE/supervisor/odcc-sudoers" /etc/sudoers.d/odcc; visudo -cf /etc/sudoers.d/odcc >/dev/null
# One ODR-DabMux per ensemble: write each dabmux-<id>.conf and its odr-dabmux-<id> program.
# The same guarded sync as the daemon: an ensemble with invalid services keeps its running config,
# and on the first install of this version the old dabmux.conf becomes the first ensemble's config
# and the old single odr-dabmux program is replaced (a short mux restart).
"$APP/venv/bin/python" "$APP/scripts/odcc_mux_sync_once.py" || echo "WARN: mux config niet (volledig) bijgewerkt, zie hierboven"
chown -R odr:odr /home/odr/opendab-control-center /home/odr/config /home/odr/logs /home/odr/pad /home/odr/backups
chown odr:odr /home/odr/timeshift   # timeshift recordings (core/timeshift.py); the recorders run as odr
chmod +x "$APP"/scripts/*.py "$APP"/tools/*.py 2>/dev/null || true
supervisorctl reread; supervisorctl update; supervisorctl restart opendab-control-center || supervisorctl start opendab-control-center
# The odcc-* helper daemons run code from $APP, and `update` only restarts programs whose supervisor
# config changed, so restart them to load what was just installed. The odr-dabmux-* programs and the encoders keep running.
for prog in $(sed -n 's/^\[program:\(odcc-[^]]*\)\]$/\1/p' "$HERE"/supervisor/odcc-*.conf); do
  supervisorctl restart "$prog" || supervisorctl start "$prog" || echo "WARN: $prog kon niet herstarten"
done
sleep 3; "$HERE/healthcheck.sh"
IP=$(hostname -I | awk '{print $1}'); echo "=========================================================="; echo " INSTALLATIE GESLAAGD"; echo " GUI: http://${IP:-127.0.0.1}:8090"; echo "=========================================================="
