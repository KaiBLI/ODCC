#!/bin/bash
# Swap the ODR-DabMux that ODCC runs between the packaged build and an experimental build.
#
#   sudo ./swap-dabmux.sh experimental [PATH]   run PATH (default /usr/local/bin/odr-dabmux)
#   sudo ./swap-dabmux.sh stock                 back to the packaged /usr/bin/odr-dabmux
#   ./swap-dabmux.sh status                     which build is in place (no root needed)
#
# ODCC starts every ensemble as `/usr/bin/odr-dabmux <conf>` (odr-dabmux-<id> programs, rewritten
# by odcc-mux-sync), so the swap happens at that path: a dpkg diversion moves the packaged binary
# to /usr/bin/odr-dabmux.distrib and /usr/bin/odr-dabmux becomes a symlink to the experimental
# build. apt upgrades keep going to the .distrib file, and ODCC needs no change.
# The symlink follows PATH, so after rebuilding and `make install` a restart is enough.
#
# After the swap, every odr-dabmux program is restarted: a short outage on every ensemble.
#
# Options:
#   --no-restart   swap only; the running muxes pick it up at their next restart
#   -y, --yes      do not ask before restarting
set -Eeuo pipefail

BIN=/usr/bin/odr-dabmux
DISTRIB=/usr/bin/odr-dabmux.distrib
DEFAULT_EXPERIMENTAL=/usr/local/bin/odr-dabmux
RUN_AS=odr          # the user= of the odr-dabmux-<id> programs
WAIT_RUNNING=30     # seconds for the restarted muxes to reach RUNNING

ACTION=""; TARGET=""; RESTART=1; YES=0
while [ $# -gt 0 ]; do
  case "$1" in
    experimental|stock|status) ACTION="$1" ;;
    --no-restart) RESTART=0 ;;
    -y|--yes) YES=1 ;;
    -h|--help) sed -n '2,19p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    -*) echo "Unknown option: $1 (see --help)"; exit 2 ;;
    *) [ "$ACTION" = experimental ] && [ -z "$TARGET" ] || { echo "Unexpected argument: $1 (see --help)"; exit 2; }
       TARGET="$1" ;;
  esac
  shift
done
[ -n "$ACTION" ] || { sed -n '2,19p' "$0" | sed 's/^# \{0,1\}//'; exit 2; }

diverted() { [ "$(dpkg-divert --truename "$BIN")" != "$BIN" ]; }

mux_programs() {
  supervisorctl status 2>/dev/null | awk '$1 ~ /^odr-dabmux(-|$)/ {print $1}'
}

show_status() {
  if diverted; then
    echo "Build:    experimental -> $(readlink -f "$BIN")"
    echo "Packaged: $DISTRIB"
  else
    echo "Build:    stock ($BIN)"
  fi
  if [ "$(id -u)" -eq 0 ]; then
    local progs; progs=$(mux_programs)
    if [ -n "$progs" ]; then
      echo "Muxes:"
      # shellcheck disable=SC2086
      supervisorctl status $progs | sed 's/^/  /'
    fi
  fi
}

restart_muxes() {
  local progs; progs=$(mux_programs)
  if [ -z "$progs" ]; then echo "No odr-dabmux programs in supervisor; nothing to restart."; return 0; fi
  if [ "$RESTART" -eq 0 ]; then
    echo "Not restarted (--no-restart). The muxes run the new build from their next restart."
    return 0
  fi
  echo "Restarting:" $progs
  if [ "$YES" -eq 0 ]; then
    read -r -p "This interrupts every ensemble briefly. Restart now? [y/N] " ok || ok=""
    [[ "$ok" =~ ^[yY] ]] || { echo "Not restarted. Run: sudo supervisorctl restart" $progs; return 0; }
  fi
  # shellcheck disable=SC2086
  supervisorctl restart $progs
  local deadline=$((SECONDS + WAIT_RUNNING)) bad
  while :; do
    # shellcheck disable=SC2086
    bad=$(supervisorctl status $progs | awk '$2 != "RUNNING" {print $1 " " $2}')
    [ -z "$bad" ] && { echo "All muxes RUNNING."; return 0; }
    [ $SECONDS -ge $deadline ] && break
    sleep 2
  done
  echo "Not RUNNING after ${WAIT_RUNNING}s:"; echo "$bad" | sed 's/^/  /'
  echo "Logs: /var/log/supervisor/ (dabmux-<id>.err). To go back: sudo $0 stock -y"
  return 1
}

case "$ACTION" in
  status)
    show_status ;;

  experimental)
    [ "$(id -u)" -eq 0 ] || { echo "Run as root (sudo)."; exit 1; }
    TARGET=$(readlink -f "${TARGET:-$DEFAULT_EXPERIMENTAL}" || true)
    [ -n "$TARGET" ] && [ -f "$TARGET" ] || { echo "No experimental build at ${TARGET:-$DEFAULT_EXPERIMENTAL}"; exit 1; }
    case "$TARGET" in "$BIN"|"$DISTRIB") echo "$TARGET is the packaged build, not an experimental one."; exit 1 ;; esac
    sudo -u "$RUN_AS" test -x "$TARGET" || { echo "User $RUN_AS cannot run $TARGET (check permissions on it and its folders)."; exit 1; }
    missing=$(ldd "$TARGET" 2>/dev/null | grep 'not found' || true)
    [ -z "$missing" ] || { echo "$TARGET is missing libraries:"; echo "$missing"; exit 1; }

    if ! diverted; then
      [ -e "$BIN" ] || { echo "$BIN does not exist: install the packaged odr-dabmux first."; exit 1; }
      dpkg-divert --local --rename --divert "$DISTRIB" --add "$BIN"
    elif [ -e "$BIN" ] && [ ! -L "$BIN" ]; then
      echo "$BIN is a regular file although it is diverted; not touching it. Check it by hand."; exit 1
    fi
    ln -sfn "$TARGET" "$BIN"
    echo "$BIN -> $TARGET"
    restart_muxes ;;

  stock)
    [ "$(id -u)" -eq 0 ] || { echo "Run as root (sudo)."; exit 1; }
    if diverted; then
      if [ -e "$BIN" ] || [ -L "$BIN" ]; then
        [ -L "$BIN" ] || { echo "$BIN is a regular file, not our symlink; not touching it. Check it by hand."; exit 1; }
        rm "$BIN"
      fi
      dpkg-divert --rename --remove "$BIN"
      echo "$BIN is the packaged build again."
    else
      echo "Already on the packaged build."
    fi
    restart_muxes ;;
esac
