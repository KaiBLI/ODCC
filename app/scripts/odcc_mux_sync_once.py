#!/usr/bin/env python3
import sys
from pathlib import Path
APP=Path("/home/odr/opendab-control-center")
sys.path.insert(0, str(APP/"scripts"))
from odcc_mux_sync import sync_once
from core.codec_rules import InvalidServicesError
try:
    changed, count = sync_once()
except InvalidServicesError as e:
    print("SYNC REFUSED: invalid services; dabmux.conf kept")
    for line in e.errors:
        print("  " + line)
    sys.exit(1)
print("SYNC COMPLETE:", count, "services")
print("dabmux.conf changed:", changed)
