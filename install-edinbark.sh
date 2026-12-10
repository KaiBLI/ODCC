#!/bin/bash
# Install or update EDInbark's stream server, for listening to stations on the Now Playing page.
#
#   sudo ./install-edinbark.sh            build and install (or update) it, and start it
#   sudo ./install-edinbark.sh --remove   stop it and take it away
#
# EDInbark (https://github.com/KaiBLI/Edinbark, GPLv2) is a separate program: ODCC only talks to it
# over HTTP. Its stream server reads an ensemble's EDI output, decodes a station (DAB+ or DAB/MP2) and
# serves it as AAC; ODCC relays that to the browser (core/listen.py). It is built from source with
# Rust (installed for the odr user with rustup if missing): the first build takes a few minutes.
#
# It runs under supervisor as edinbark-stream-server, on 127.0.0.1:9002 only, and may read EDI from
# 127.0.0.1 only. Each ensemble to listen to needs its EDI TCP output on (Multiplex page).
set -Eeuo pipefail

REPO=https://github.com/KaiBLI/Edinbark.git
BRANCH=main
RUN_AS=odr
SRC=/home/$RUN_AS/src/Edinbark
BIN=/usr/local/bin/edinbark-stream-server
CONF=/etc/supervisor/conf.d/edinbark-stream-server.conf
PROGRAM=edinbark-stream-server
LOGDIR=/home/odr/opendab-control-center/logs
PORT=9002

[ "$(id -u)" -eq 0 ] || { echo "Run as root: sudo $0 $*"; exit 1; }

if [ "${1:-}" = "--remove" ]; then
  supervisorctl stop "$PROGRAM" >/dev/null 2>&1 || true
  rm -f "$CONF" "$BIN"
  supervisorctl reread >/dev/null; supervisorctl update
  echo "EDInbark stream server removed (sources left in $SRC)."
  exit 0
fi

as_user() { sudo -u "$RUN_AS" -H bash -lc "$1"; }

echo "== Packages"
apt-get update
apt-get install -y git curl ca-certificates build-essential pkg-config cmake ffmpeg

echo "== Rust (for $RUN_AS)"
if ! as_user 'command -v cargo >/dev/null || [ -x "$HOME/.cargo/bin/cargo" ]'; then
  as_user 'curl --proto "=https" --tlsv1.2 -sSf https://sh.rustup.rs | sh -s -- -y --profile minimal'
fi
as_user '"$HOME/.cargo/bin/rustup" update stable >/dev/null 2>&1 || true'

echo "== Sources ($SRC)"
if [ -d "$SRC/.git" ]; then
  as_user "git -C '$SRC' fetch --depth 1 origin '$BRANCH' && git -C '$SRC' reset --hard 'origin/$BRANCH'"
else
  as_user "mkdir -p '$(dirname "$SRC")' && git clone --depth 1 --branch '$BRANCH' '$REPO' '$SRC'"
fi
as_user "git -C '$SRC' log --oneline -1"

echo "== Build (a few minutes the first time)"
as_user "cd '$SRC' && \"\$HOME/.cargo/bin/cargo\" build --release --package edinbark-stream-server"
install -m 0755 "$SRC/target/release/edinbark-stream-server" "$BIN"

echo "== Supervisor ($PROGRAM)"
mkdir -p "$LOGDIR"
cat > "$CONF" <<EOF
[program:$PROGRAM]
command=$BIN --host 127.0.0.1 --port $PORT --allow 127.0.0.1
user=$RUN_AS
autostart=true
autorestart=true
startsecs=2
startretries=999
stopasgroup=true
killasgroup=true
stdout_logfile=$LOGDIR/$PROGRAM.stdout.log
stderr_logfile=$LOGDIR/$PROGRAM.stderr.log
EOF
supervisorctl reread >/dev/null
supervisorctl update
supervisorctl restart "$PROGRAM" >/dev/null 2>&1 || supervisorctl start "$PROGRAM"

for _ in $(seq 1 10); do
  if curl -fsS "http://127.0.0.1:$PORT/api/v1/health" >/dev/null 2>&1; then
    echo "EDInbark stream server is running on 127.0.0.1:$PORT."
    echo "Switch on each ensemble's EDI TCP output (Multiplex page) to listen to its stations on Now Playing."
    exit 0
  fi
  sleep 1
done
echo "WARN: the stream server did not answer on port $PORT: see $LOGDIR/$PROGRAM.stderr.log"
exit 1
