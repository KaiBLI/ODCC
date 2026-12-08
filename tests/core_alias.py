"""Let daemon scripts' "from core.x import ..." work in tests.

On the server the scripts put the install folder (app/) on sys.path and import core.*.
Don't add app/ to sys.path here: app/ has no __init__.py, so with app/ anywhere on the path
"import app" finds app/app.py (FastAPI) instead of the package, breaking other test modules.
Instead, register each app.core module under its core.* name too, so both names share one
module (and one InvalidServicesError class). Import this before importing a script.
"""
import importlib
import sys

for _name in ("project", "protection", "codec_rules", "capacity", "dabmux", "audioenc_config",
              "pad_dashboard", "dls_rotation", "schedule", "components", "dabmux_rc", "reconfig"):
    importlib.import_module(f"app.core.{_name}")

for _name, _mod in list(sys.modules.items()):
    if _name == "app.core" or _name.startswith("app.core."):
        sys.modules.setdefault(_name[len("app."):], _mod)
