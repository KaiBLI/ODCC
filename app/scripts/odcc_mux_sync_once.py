#!/usr/bin/env python3
import sys
from pathlib import Path
APP=Path("/home/odr/opendab-control-center")
sys.path.insert(0, str(APP/"scripts"))
from odcc_mux_sync import sync_once
changed, count = sync_once()
print("SYNC COMPLETE:", count, "services")
print("dabmux.conf changed:", changed)
