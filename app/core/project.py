import json
import os
import tempfile
from pathlib import Path

DEFAULT_PROJECT = {
    "name": "OpenDAB Control Center",
    "version": "0.30",
    "multiplexes": [{
        "id": "default",
        "label": "OpenDAB",
        "shortlabel": "OPENDAB",
        "channel": "7B",
        "ensemble_id": "0x8040",
        "ecc": "0xE3",
        "international_table": 1,
        "local_time_offset": "auto",
        "services": []
    }]
}

def load_project(path: Path):
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        save_project(path, DEFAULT_PROJECT)
    return json.loads(path.read_text())

def save_project(path: Path, data):
    """Atomic project save in the same directory; avoids EXDEV and partial writes."""
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(data, indent=4, ensure_ascii=False) + "\n"

    fd, tmp_name = tempfile.mkstemp(
        prefix=path.name + ".",
        suffix=".tmp",
        dir=str(path.parent)
    )
    tmp = Path(tmp_name)

    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(payload)
            f.flush()
            os.fsync(f.fileno())

        os.chmod(tmp, 0o664)
        os.replace(tmp, path)
    finally:
        try:
            tmp.unlink()
        except FileNotFoundError:
            pass

def save_text(path: Path, text: str, mode=0o664):
    """Atomic text save in the target directory."""
    path.parent.mkdir(parents=True, exist_ok=True)

    fd, tmp_name = tempfile.mkstemp(
        prefix=path.name + ".",
        suffix=".tmp",
        dir=str(path.parent)
    )
    tmp = Path(tmp_name)

    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())

        os.chmod(tmp, mode)
        os.replace(tmp, path)
    finally:
        try:
            tmp.unlink()
        except FileNotFoundError:
            pass
