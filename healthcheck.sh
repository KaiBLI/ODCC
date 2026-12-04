#!/bin/bash
set -u
fail=0
check(){ if eval "$2"; then echo "OK: $1"; else echo "FOUT: $1"; fail=1; fi; }
check "odr-dabmux" "command -v odr-dabmux >/dev/null"
check "odr-audioenc" "command -v odr-audioenc >/dev/null"
check "odr-padenc" "command -v odr-padenc >/dev/null"
check "FFmpeg alimiter" "ffmpeg -hide_banner -h filter=alimiter 2>&1 | grep -q '^Filter alimiter$'"
check "oude limiter-manager afwezig" "! supervisorctl status odcc-audio-limiter-manager >/dev/null 2>&1"
check "WebGUI Supervisor" "supervisorctl status opendab-control-center 2>/dev/null | grep -q RUNNING"
check "WebGUI HTTP" "curl -fsS http://127.0.0.1:8090/ >/dev/null"
check "Encoders HTTP" "curl -fsS http://127.0.0.1:8090/encoders >/dev/null"
check "Limiter API" "curl -fsS http://127.0.0.1:8090/api/audioenc/limiters | python3 -m json.tool >/dev/null"
exit "$fail"
