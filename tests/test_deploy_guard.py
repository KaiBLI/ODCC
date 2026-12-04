"""Deploying must refuse a project with invalid services and leave the running config alone."""
import importlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests import core_alias  # noqa: E402,F401  (registers app.core.* as core.*)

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
        self.ens = sys.modules["core.ensembles"]
        self.tmp = tempfile.TemporaryDirectory()
        d = Path(self.tmp.name)
        self.project = d / "project.json"
        (d / "config").mkdir()
        # The project below gets config name "t" (from its label), so its file is dabmux-t.conf.
        self.conf = d / "config" / "dabmux-t.conf"
        self.conf.write_text("RUNNING CONFIG\n", encoding="utf-8")
        self.run = mock.MagicMock(return_value=mock.Mock(stdout=""))
        # odr-dabmux-t is already registered with supervisor, as on a running system.
        (d / "odcc-dabmux.conf").write_text("[program:odr-dabmux-t]\ncommand=old\n", encoding="utf-8")
        self.patches = [
            mock.patch.object(self.mux_sync, "PROJECT", self.project),
            mock.patch.object(self.mux_sync, "LOG", d / "mux-sync.log"),
            mock.patch.object(self.mux_sync, "run", self.run),
            mock.patch.object(self.ens, "CONFIG_DIR", d / "config"),
            mock.patch.object(self.ens, "LEGACY_CONF", d / "config" / "dabmux.conf"),
            mock.patch.object(self.ens, "SUPERVISOR_CONF", d / "odcc-dabmux.conf"),
            mock.patch.object(self.ens, "LEGACY_SUPERVISOR_CONF", d / "odr-dabmux.conf"),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def test_sync_once_refuses_and_keeps_dabmux_conf(self):
        self.project.write_text(json.dumps(_project(GOOD, BAD)), encoding="utf-8")
        changed, _, invalid = self.mux_sync.sync_once()
        self.assertEqual(changed, [])
        self.assertEqual([(i["index"], i["name"]) for i in invalid], [(2, "Bad")])
        self.assertEqual(self.conf.read_text(encoding="utf-8"), "RUNNING CONFIG\n")

    def test_sync_once_writes_valid_project(self):
        self.project.write_text(json.dumps(_project(GOOD)), encoding="utf-8")
        changed, count, invalid = self.mux_sync.sync_once()
        self.assertEqual((changed, count, invalid), (["odr-dabmux-t"], 1, []))
        self.assertIn("type dabplus", self.conf.read_text(encoding="utf-8"))

    def test_daemon_logs_refusal_once_and_does_not_restart_mux(self):
        self.project.write_text(json.dumps(_project(GOOD, BAD)), encoding="utf-8")
        sleeps = []

        def fake_sleep(_):
            sleeps.append(1)
            if len(sleeps) >= 3:
                raise _StopLoop

        with mock.patch.object(self.mux_sync, "restart_mux") as restart,                 mock.patch.object(self.mux_sync, "log") as log,                 mock.patch.object(self.mux_sync.time, "sleep", side_effect=fake_sleep):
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
