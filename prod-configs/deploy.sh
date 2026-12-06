#!/bin/bash
# Deploy this server's production configs into ODCC.
#
#   sudo ./prod-configs/deploy.sh               (from a checkout of this repository, on the server)
#
# Picks prod-configs/odcc/<HOSTNAME>/ from the server's hostname (blihnldab01 -> BLIHNLDAB01), then:
#   1. updates ODCC from this checkout (update.sh, which also backs up ODCC first)
#   2. stops the old odr-audioenc / odr-dabmux / odr-padenc processes that supervisor did not start
#   3. installs that folder's project.json, keeping the current one as project.json.before-prod-import-*
#   4. waits for ODCC to write the dabmux and supervisor configs, checks they match the folder,
#      and checks that every mux, encoder and PAD program is running
#
# Options:
#   --dry-run      show what would happen, change nothing (no root needed)
#   --no-update    skip step 1 (ODCC must already be this version)
#   --host NAME    use NAME instead of this server's hostname
#   -y, --yes      do not ask before going ahead
set -Eeuo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(dirname "$HERE")"
APP=/home/odr/opendab-control-center
CONFIG_DIR=/home/odr/config
CONFD=/etc/supervisor/conf.d
STAMP=$(date +%Y%m%d-%H%M%S)
WAIT_CONFIGS=180   # seconds for odcc-mux-sync / odcc-auto-services to write the configs
WAIT_RUNNING=90    # seconds for the programs to reach RUNNING

DRY=0; UPDATE=1; YES=0; HOST=""
while [ $# -gt 0 ]; do
  case "$1" in
    --dry-run) DRY=1 ;;
    --no-update) UPDATE=0 ;;
    --host) HOST="${2:?--host needs a name}"; shift ;;
    -y|--yes) YES=1 ;;
    -h|--help) sed -n '2,18p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "Unknown option: $1 (see --help)"; exit 2 ;;
  esac
  shift
done

say()  { echo "==> $*"; }
warn() { echo "WARNING: $*"; }
die()  { echo "ERROR: $*" >&2; exit 1; }
trap 'echo "ERROR: deploy stopped at line $LINENO." >&2' ERR

for c in pgrep ps supervisorctl python3 cmp; do
  command -v "$c" >/dev/null || { [ $DRY = 1 ] && [ "$c" != pgrep ] && [ "$c" != ps ]; } || die "$c is missing"
done

# --- which server ------------------------------------------------------------
HOST="${HOST:-$(hostname -s)}"
SERVER="$(printf '%s' "$HOST" | tr '[:lower:]' '[:upper:]')"
SRC="$HERE/odcc/$SERVER"
if [ ! -d "$SRC" ]; then
  echo "ERROR: no production configs for host '$HOST' (looked for $SRC)." >&2
  echo "Configs exist for: $(cd "$HERE/odcc" && ls -d */ 2>/dev/null | tr -d / | tr '\n' ' ')" >&2
  exit 1
fi
PROJECT="$SRC/home/odr/opendab-control-center/config/project.json"
[ -f "$PROJECT" ] || die "$PROJECT is missing"

programs() { sed -n 's/^\[program:\([^]]*\)\]$/\1/p' "$@"; }
mapfile -t EXPECTED < <(programs "$SRC"$CONFD/odcc-dabmux.conf "$SRC"$CONFD/odcc-audioenc.conf \
                                 "$SRC"$CONFD/odcc-padenc.conf)
count() { programs "$SRC$CONFD/$1" | wc -l; }
ENSEMBLES=$(cd "$SRC$CONFIG_DIR" && ls dabmux-*.conf | sed 's/^dabmux-//; s/\.conf$//' | tr '\n' ' ')

# --- processes from the old start scripts --------------------------------------
under_supervisor() {  # is pid $1 (a descendant of) supervisord?
  local p=$1
  while [ -n "$p" ] && [ "$p" -gt 1 ]; do
    case "$(ps -o args= -p "$p" 2>/dev/null)" in *supervisord*) return 0 ;; esac
    p=$(ps -o ppid= -p "$p" 2>/dev/null | tr -d ' ' || true)
  done
  return 1
}
old_processes() {
  local pid
  for pid in $(pgrep -f '(^|/)odr-(audioenc|dabmux|padenc)( |$)' || true); do
    [ "$pid" = "$$" ] && continue
    under_supervisor "$pid" || echo "$pid"
  done
}
mapfile -t OLD < <(old_processes)

echo "Server:     $HOST -> $SRC"
echo "Ensembles:  $ENSEMBLES"
echo "Programs:   $(count odcc-dabmux.conf) odr-dabmux, $(count odcc-audioenc.conf) encoders," \
     "$(count odcc-padenc.conf) PAD encoders"
echo "Update:     $([ $UPDATE = 1 ] && echo "yes, from $REPO" || echo no)"
echo "Old processes to stop (not started by supervisor): ${#OLD[@]}"
for pid in "${OLD[@]}"; do echo "  $pid  $(ps -o args= -p "$pid" 2>/dev/null | cut -c1-110)"; done

# Whatever starts the old setup at boot: reported, not changed.
boot_starters() {
  local u
  for u in root odr; do
    crontab -l -u "$u" 2>/dev/null | grep -v '^\s*#' | grep -E 'odr-(audioenc|dabmux)|-enc\.sh|blaine-dab|streamkey' \
      | sed "s/^/  crontab ($u): /" || true
  done
  [ -f /etc/rc.local ] && grep -nE 'odr-(audioenc|dabmux)|-enc\.sh|blaine-dab' /etc/rc.local | sed 's/^/  \/etc\/rc.local:/' || true
  grep -lE 'odr-(audioenc|dabmux)' /etc/systemd/system/*.service 2>/dev/null | sed 's/^/  systemd unit: /' || true
  grep -lE 'odr-(audioenc|dabmux)' "$CONFD"/*.conf 2>/dev/null | grep -v '/odcc-' | sed 's/^/  supervisor config: /' || true
}
STARTERS="$(boot_starters)"
if [ -n "$STARTERS" ]; then
  warn "these start the old setup at boot; remove or disable them, or it comes back after a reboot:"
  echo "$STARTERS"
fi

if [ $DRY = 1 ]; then
  echo; echo "Dry run: nothing changed."; exit 0
fi
[ "$(id -u)" -eq 0 ] || die "run as root: sudo $0"
if [ $YES = 0 ]; then
  echo
  read -r -p "The old processes stop and these ensembles go on air from ODCC. Continue? [y/N] " a
  case "$a" in y|Y|yes|YES) ;; *) echo "Stopped, nothing changed."; exit 1 ;; esac
fi

# --- 1. update ODCC ------------------------------------------------------------
if [ $UPDATE = 1 ]; then
  say "Updating ODCC (update.sh; the old setup keeps running meanwhile)"
  "$REPO/update.sh" || die "update.sh failed; nothing else was changed and the old setup is still running"
fi
[ -f "$APP/tools/odcc_streamkey.sh" ] || die "ODCC in $APP is too old for these configs (no tools/odcc_streamkey.sh); run without --no-update"

# --- 2. stop the old setup -------------------------------------------------------
mapfile -t OLD < <(old_processes)
if [ ${#OLD[@]} -gt 0 ]; then
  say "Stopping ${#OLD[@]} old process(es)"
  kill "${OLD[@]}" 2>/dev/null || true
  for _ in 1 2 3 4 5 6 7 8 9 10; do
    mapfile -t OLD < <(old_processes); [ ${#OLD[@]} -eq 0 ] && break; sleep 1
  done
  if [ ${#OLD[@]} -gt 0 ]; then kill -9 "${OLD[@]}" 2>/dev/null || true; sleep 1; fi
fi

# --- 3. install the project -------------------------------------------------------
TARGET="$APP/config/project.json"
if [ -f "$TARGET" ]; then
  cp -a "$TARGET" "$TARGET.before-prod-import-$STAMP"
  say "Previous project kept as $TARGET.before-prod-import-$STAMP"
fi
say "Installing $PROJECT"
install -o odr -g odr -m 664 "$PROJECT" "$TARGET.tmp-$STAMP"
mv -f "$TARGET.tmp-$STAMP" "$TARGET"   # one rename: the daemons never read half a file

# --- 4. wait for ODCC, then check ---------------------------------------------------
GENERATED=()
while IFS= read -r f; do GENERATED+=("${f#"$SRC"}"); done \
  < <(find "$SRC$CONFIG_DIR" "$SRC$CONFD" -type f | sort)
differs() { local f; for f in "${GENERATED[@]}"; do cmp -s "$SRC$f" "$f" || echo "$f"; done; }

say "Waiting for odcc-mux-sync and odcc-auto-services to write the configs"
for ((i = 0; i < WAIT_CONFIGS; i += 3)); do [ -z "$(differs)" ] && break; sleep 3; done
DIFF="$(differs)"
if [ -n "$DIFF" ]; then
  warn "after ${WAIT_CONFIGS}s these differ from $SRC (see the odcc-mux-sync and odcc-auto-services logs in $APP/logs):"
  echo "$DIFF" | sed 's/^/  /'
fi
supervisorctl reread >/dev/null; supervisorctl update >/dev/null || true

not_running() {
  local p
  for p in "${EXPECTED[@]}"; do
    supervisorctl status "$p" 2>/dev/null | grep -q ' RUNNING ' || echo "$p"
  done
}
say "Waiting for ${#EXPECTED[@]} programs to run"
RETRIED=0
for ((i = 0; i < WAIT_RUNNING; i += 3)); do
  mapfile -t DOWN < <(not_running)
  [ ${#DOWN[@]} -eq 0 ] && break
  if [ $RETRIED = 0 ] && [ $i -ge 30 ]; then
    # A program that failed while an old process still held its port gave up (FATAL); start it once more.
    for p in "${DOWN[@]}"; do supervisorctl status "$p" 2>/dev/null | grep -q FATAL && supervisorctl start "$p" >/dev/null || true; done
    RETRIED=1
  fi
  sleep 3
done
mapfile -t DOWN < <(not_running)

echo
if [ ${#DOWN[@]} -eq 0 ] && [ -z "$DIFF" ]; then
  echo "Done: $SERVER runs $ENSEMBLES with all ${#EXPECTED[@]} programs RUNNING."
else
  echo "Finished with problems on $SERVER:"
  [ -n "$DIFF" ] && echo "  generated configs differ from $SRC (listed above)"
  for p in "${DOWN[@]}"; do echo "  $(supervisorctl status "$p" 2>&1 | head -1)"; done
  echo "Logs: $APP/logs and /var/log/supervisor. To go back: restore $TARGET.before-prod-import-$STAMP."
fi
NO_SOURCE=$(python3 -c '
import json, sys
p = json.load(open(sys.argv[1]))
print(", ".join("radio%s (%s)" % (s["number"], s["name"]) for m in p["multiplexes"] for s in m["services"]
                if not s.get("encoder", {}).get("source_url")))' "$TARGET" || true)
[ -n "$NO_SOURCE" ] && echo "No encoder until a source URL is entered on the Encoders page: $NO_SOURCE"
[ -n "$STARTERS" ] && warn "the old setup still starts at boot (listed above)."
if [ ${#DOWN[@]} -eq 0 ] && [ -z "$DIFF" ]; then exit 0; else exit 1; fi
