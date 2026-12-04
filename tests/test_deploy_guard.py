"""Deploying must refuse a project with invalid services and leave the running config alone."""
import importlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import app.core.audioenc_config  # noqa: E402,F401
import app.core.codec_rules  # noqa: E402,F401
import app.core.dabmux  # noqa: E402,F401

# The daemon scripts import "core.*", as they do on the server where app/ is on the path.
# Don't add app/ to sys.path here: app/ has no __init__.py, so with app/ anywhere on the path
# "import app" finds app/app.py (FastAPI) instead of the package, breaking other test modules.
# Instead, register each app.core module under its core.* name too, so both names share one
# module (and one InvalidServicesError class).
for _name, _mod in list(sys.modules.items()):
    if _name == "app.core" or _name.startswith("app.core."):
        sys.modules.setdefault(_name[len("app."):], _mod)

from core import audioenc_config  # noqa: E402
from core.codec_rules import InvalidServicesError, invalid_services, require_valid_services  # noqa: E402


def _service(name, **kw):
    base = {"name": name, "shortlabel": name[:8].upper(), "service_id": "0x10%02d" % len(name),
            "bitrate": 96, "protection": 3, "pty": 10, "language": 9, "zmq_port": 9001,
            "encoder": {"source_url": "http://x/stream", "codec": "aacplus", "bitrate": 96, "channels": 2}}
    base.update(kw)
    return base


GOOD = _service("Good")
# Stereo MP2 at 48 kbps: mono-only at 48 kHz.
BAD = _service("Bad", service_id="0x1002", zmq_port=9002, broadcast_mode="dab", bitrate=48,
               protection_profile="EEP_A",
               encoder={"source_url": "http://x/stream", "codec": "mp2", "bitrate": 48, "channels": 2,
                        "stereo_mode": "joint"})


def _project(*services):
    return {"multiplexes": [{"label": "T", "shortlabel": "T", "services": list(services)}]}


class CheckTests(unittest.TestCase):
    def test_lists_only_invalid_services(self):
        found = invalid_services(_project(GOOD, BAD))
        self.assertEqual([(f["index"], f["name"]) for f in found], [(2, "Bad")])
        self.assertIn("mono only", found[0]["error"])

    def test_require_raises_with_readable_errors(self):
        require_valid_services(_project(GOOD))
        with self.assertRaises(InvalidServicesError) as ctx:
            require_valid_services(_project(GOOD, BAD))
        self.assertEqual(len(ctx.exception.errors), 1)
        self.assertTrue(ctx.exception.errors[0].startswith("Service 2 (Bad): "))


class EncoderDeployTests(unittest.TestCase):
    def test_refuses_without_touching_supervisor(self):
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(audioenc_config, "TMP_CONF", Path(d) / "odcc-audioenc.conf"), \
                mock.patch.object(audioenc_config.subprocess, "check_output") as check_call:
            with self.assertRaises(InvalidServicesError):
                audioenc_config.deploy_audioenc_supervisor(_project(GOOD, BAD))
            self.assertFalse((Path(d) / "odcc-audioenc.conf").exists())
            check_call.assert_not_called()

    def test_valid_project_still_deploys(self):
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(audioenc_config, "TMP_CONF", Path(d) / "odcc-audioenc.conf"), \
                mock.patch.object(audioenc_config.subprocess, "check_output") as check_call:
            audioenc_config.deploy_audioenc_supervisor(_project(GOOD))
            self.assertTrue((Path(d) / "odcc-audioenc.conf").exists())
            self.assertEqual(check_call.call_count, 3)


class _StopLoop(Exception):
    pass


class MuxSyncTests(unittest.TestCase):
    def setUp(self):
        self.mux_sync = importlib.import_module("app.scripts.odcc_mux_sync")
        self.tmp = tempfile.TemporaryDirectory()
        d = Path(self.tmp.name)
        self.project = d / "project.json"
        self.conf = d / "dabmux.conf"
        self.conf.write_text("RUNNING CONFIG\n", encoding="utf-8")
        self.patches = [
            mock.patch.object(self.mux_sync, "PROJECT", self.project),
            mock.patch.object(self.mux_sync, "DABMUX_CONF", self.conf),
            mock.patch.object(self.mux_sync, "LOG", d / "mux-sync.log"),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def test_sync_once_refuses_and_keeps_dabmux_conf(self):
        self.project.write_text(json.dumps(_project(GOOD, BAD)), encoding="utf-8")
        with self.assertRaises(InvalidServicesError):
            self.mux_sync.sync_once()
        self.assertEqual(self.conf.read_text(encoding="utf-8"), "RUNNING CONFIG\n")

    def test_sync_once_writes_valid_project(self):
        self.project.write_text(json.dumps(_project(GOOD)), encoding="utf-8")
        changed, count = self.mux_sync.sync_once()
        self.assertTrue(changed)
        self.assertIn("type dabplus", self.conf.read_text(encoding="utf-8"))

    def test_daemon_logs_refusal_once_and_does_not_restart_mux(self):
        self.project.write_text(json.dumps(_project(GOOD, BAD)), encoding="utf-8")
        sleeps = []

        def fake_sleep(_):
            sleeps.append(1)
            if len(sleeps) >= 3:
                raise _StopLoop

        with mock.patch.object(self.mux_sync, "restart_mux") as restart, \
                mock.patch.object(self.mux_sync, "log") as log, \
                mock.patch.object(self.mux_sync.time, "sleep", side_effect=fake_sleep):
            with self.assertRaises(_StopLoop):
                self.mux_sync.main()
        restart.assert_not_called()
        refused = [c for c in log.call_args_list if "SYNC REFUSED" in c.args[0]]
        self.assertEqual(len(refused), 1, "refusal should be logged once, not on every loop")
        self.assertEqual(self.conf.read_text(encoding="utf-8"), "RUNNING CONFIG\n")


class AutoServicesTests(unittest.TestCase):
    def setUp(self):
        self.auto = importlib.import_module("app.scripts.odcc_auto_services")
        self.tmp = tempfile.TemporaryDirectory()
        d = Path(self.tmp.name)
        self.project = d / "project.json"
        self.audioconf = d / "odcc-audioenc.conf"
        self.audioconf.write_text("RUNNING CONFIG\n", encoding="utf-8")
        self.patches = [
            mock.patch.object(self.auto, "PROJECT", self.project),
            mock.patch.object(self.auto, "AUDIOCONF", self.audioconf),
            mock.patch.object(self.auto, "PADCONF", d / "odcc-padenc.conf"),
            mock.patch.object(self.auto, "PADROOT", d / "pad"),
            mock.patch.object(self.auto, "LOG", d / "auto.log"),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def test_sync_refuses_and_keeps_running_config(self):
        self.project.write_text(json.dumps(_project(GOOD, BAD)), encoding="utf-8")
        with mock.patch.object(self.auto, "run") as run, mock.patch.object(self.auto, "log") as log:
            self.auto.sync("test")
        run.assert_not_called()
        self.assertEqual(self.audioconf.read_text(encoding="utf-8"), "RUNNING CONFIG\n")
        self.assertFalse((Path(self.tmp.name) / "odcc-padenc.conf").exists())
        messages = [c.args[0] for c in log.call_args_list]
        self.assertTrue(any("INVALID: Service 2 (Bad)" in m for m in messages))
        self.assertTrue(any("SYNC REFUSED" in m for m in messages))


if __name__ == "__main__":
    unittest.main()
