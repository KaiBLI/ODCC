#!/usr/bin/env python3
"""Write every ensemble's dabmux-<id>.conf and odr-dabmux-<id> program now (Generate button, install.sh).

Exit status 1 if anything was refused; ensembles without problems are still written.
"""
import sys
from pathlib import Path
APP=Path("/home/odr/opendab-control-center")
sys.path.insert(0, str(APP/"scripts"))
from odcc_mux_sync import sync_once, restart_mux
from core.codec_rules import describe_invalid
from core.ensembles import EnsembleConfigError

restart = "--restart" in sys.argv[1:]
try:
    changed, count, invalid = sync_once()
except EnsembleConfigError as e:
    print("SYNC REFUSED: ensembles clash; all mux config kept")
    for line in e.errors:
        print("  " + line)
    sys.exit(1)
if restart:
    for program in changed:
        restart_mux(program)
print("SYNC COMPLETE:", count, "services")
print("changed:", ", ".join(changed) or "nothing")
if invalid:
    print("SYNC REFUSED for ensembles with invalid services; they keep their running config:")
    for item in invalid:
        print("  " + describe_invalid(item))
    sys.exit(1)
