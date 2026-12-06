"""One ODR-DabMux per ensemble: config names, files, programs and per-ensemble ports."""
import copy
import importlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests import core_alias  # noqa: F401  (registers app.core.* as core.*)

from core import ensembles as ens  # noqa: E402
from core.dabmux import generate_dabmux  # noqa: E402
from core.project import migrate_project  # noqa: E402


def _service(name, port, sid, **kw):
    s = {"name": name, "shortlabel": name[:8], "service_id": sid, "bitrate": 96, "protection": 3,
         "pty": 10, "language": 9, "zmq_port": port,
         "encoder": {"source_url": "http://x/" + name, "codec": "aacplus", "bitrate": 96, "channels": 2}}
    s.update(kw)
    return s


def _two():
    """Two migrated ensembles: A (default ports) and B (suggested ports)."""
    p = {"multiplexes": [
        {"id": "default", "label": "Lokaal A", "shortlabel": "LokaalA", "ensemble_id": "0x8040",
         "services": [_service("One", 9001, "0x1001")]},
        {"label": "Regio B", "shortlabel": "RegioB", "ensemble_id": "0x8041",
         "services": [_service("Two", 9002, "0x1001")]},
    ]}
    migrate_project(p)
    return p


class MigrationTests(unittest.TestCase):
    def test_placeholder_id_becomes_the_label_and_first_mux_keeps_its_ports(self):
        p = _two()
        a, b = p["multiplexes"]
        self.assertEqual((a["id"], b["id"]), ("lokaal-a", "regio-b"))
        self.assertEqual(a["ports"], {"management": 12720, "telnet": 12721, "zmq_remote": 12722, "output": 9088})
        self.assertEqual(b["ports"], {"management": 12730, "telnet": 12731, "zmq_remote": 12732, "output": 9098})
        self.assertEqual(ens.ensemble_errors(p), [])

    def test_a_real_id_is_kept(self):
        p = {"multiplexes": [{"id": "odccmux", "label": "ODCC DAB", "services": []}]}
        migrate_project(p)
        self.assertEqual(ens.conf_path(p["multiplexes"][0]).name, "dabmux-odccmux.conf")

    def test_default_is_kept_once_ports_exist(self):
        # Chosen by the user after the upgrade, not the old placeholder.
        p = {"next_service_number": 1,
             "multiplexes": [{"id": "default", "label": "X", "ports": dict(ens.DEFAULT_PORTS), "services": []}]}
        self.assertFalse(migrate_project(p))
        self.assertEqual(p["multiplexes"][0]["id"], "default")


class GenerateTests(unittest.TestCase):
    def test_each_ensemble_gets_its_own_ports(self):
        b = _two()["multiplexes"][1]
        conf = generate_dabmux(b)
        for line in ("managementport 12730", "telnetport 12731", 'zmqendpoint "tcp://*:12732"',
                     'zmq "zmq+tcp://*:9098"', 'inputfile "tcp://*:9002"'):
            self.assertIn(line, conf)

    def test_supervisor_programs(self):
        conf = ens.supervisor_config(_two())
        self.assertIn("[program:odr-dabmux-lokaal-a]\ncommand=/usr/bin/odr-dabmux "
                      "/home/odr/config/dabmux-lokaal-a.conf", conf.replace("\\", "/"))
        self.assertIn("[program:odr-dabmux-regio-b]", conf)
        self.assertIn("dabmux-regio-b.err", conf)


class ClashTests(unittest.TestCase):
    def assertError(self, project, text):
        errors = ens.ensemble_errors(project)
        self.assertTrue(any(text in e for e in errors), errors)

    def test_same_port_in_two_ensembles(self):
        p = _two()
        p["multiplexes"][1]["ports"]["output"] = 9088
        self.assertError(p, "Regio B: zmq output port: port 9088 is already used by Lokaal A: zmq output port")

    def test_mux_port_against_another_ensembles_service_input(self):
        p = _two()
        p["multiplexes"][1]["ports"]["telnet"] = 9001
        self.assertError(p, "port 9001 is already used by Lokaal A: input of service 1 (One)")

    def test_service_inputs_must_differ_across_ensembles(self):
        p = _two()
        p["multiplexes"][1]["services"][0]["zmq_port"] = 9001
        self.assertError(p, "Regio B: input of service 1 (Two): port 9001 is already used")

    def test_reserved_and_bad_ports(self):
        p = _two()
        p["multiplexes"][1]["ports"]["management"] = 8090
        p["multiplexes"][1]["ports"]["telnet"] = "abc"
        self.assertError(p, "port 8090 is used by the ODCC web interface")
        self.assertError(p, "'abc' is not a port number")

    def test_names_and_ensemble_ids(self):
        p = _two()
        p["multiplexes"][1]["id"] = "lokaal-a"
        p["multiplexes"][1]["ensemble_id"] = "0x8040"
        self.assertError(p, "config name 'lokaal-a' is already used by Lokaal A")
        self.assertError(p, "ensemble ID 0x8040 is already used by Lokaal A")
        p["multiplexes"][1]["id"] = "Bad Name"
        self.assertError(p, "config name 'Bad Name' is not valid")

    def test_service_id_is_unique_within_an_ensemble_only(self):
        p = _two()  # both ensembles have a 0x1001: fine
        self.assertEqual(ens.ensemble_errors(p), [])
        p["multiplexes"][0]["services"].append(_service("Dup", 9003, "0x1001"))
        self.assertError(p, "Lokaal A: service 2 (Dup) has service ID 0x1001, already used by service 1")

    def test_suggestions_avoid_everything_in_use(self):
        p = _two()
        self.assertEqual(ens.suggest_ports(p)["management"], 12740)
        self.assertEqual(ens.suggest_input_port(p), 9003)


class SupervisorActionTests(unittest.TestCase):
    def test_only_well_formed_mux_programs_are_allowed(self):
        sup = importlib.import_module("app.core.supervisor")
        with mock.patch.object(sup.subprocess, "check_output", return_value="ok") as call:
            self.assertEqual(sup.supervisor_action("restart", "odr-dabmux-regio-b"), "ok")
            self.assertIn("Invalid process", sup.supervisor_action("restart", "odr-dabmux-x;reboot"))
            self.assertIn("Invalid process", sup.supervisor_action("restart", "odcc-mux-sync"))
        self.assertEqual(call.call_count, 1)


class MuxSyncTests(unittest.TestCase):
    def setUp(self):
        self.sync = importlib.import_module("app.scripts.odcc_mux_sync")
        self.tmp = tempfile.TemporaryDirectory()
        self.d = d = Path(self.tmp.name)
        (d / "config").mkdir()
        self.project = d / "project.json"
        self.run = mock.MagicMock(return_value=mock.Mock(stdout="ok"))
        self.patches = [
            mock.patch.object(self.sync, "PROJECT", self.project),
            mock.patch.object(self.sync, "LOG", d / "mux-sync.log"),
            mock.patch.object(self.sync, "run", self.run),
            mock.patch.object(ens, "CONFIG_DIR", d / "config"),
            mock.patch.object(ens, "LEGACY_CONF", d / "config" / "dabmux.conf"),
            mock.patch.object(ens, "SUPERVISOR_CONF", d / "odcc-dabmux.conf"),
            mock.patch.object(ens, "LEGACY_SUPERVISOR_CONF", d / "odr-dabmux.conf"),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def _write(self, project):
        self.project.write_text(json.dumps(project), encoding="utf-8")

    def _supervisorctl_calls(self):
        return [c.args[1:] for c in self.run.call_args_list]

    def test_upgrade_from_single_mux(self):
        legacy = {"multiplexes": [{"id": "default", "label": "Lokaal A", "shortlabel": "LokaalA",
                                   "services": [_service("One", 9001, "0x1001")]}]}
        self._write(legacy)
        (self.d / "config" / "dabmux.conf").write_text("ON AIR\n")
        (self.d / "odr-dabmux.conf").write_text("[program:odr-dabmux]\n")
        changed, count, invalid = self.sync.sync_once()
        conf = (self.d / "config" / "dabmux-lokaal-a.conf").read_text()
        self.assertIn("managementport 12720", conf)  # same ports as before
        self.assertFalse((self.d / "odr-dabmux.conf").exists(), "old program must go: it holds the ports")
        self.assertIn("[program:odr-dabmux-lokaal-a]", (self.d / "odcc-dabmux.conf").read_text())
        self.assertEqual(self._supervisorctl_calls(), [("reread",), ("update",)])
        # New to supervisor, so `update` starts it: no extra restart.
        self.assertEqual((changed, count, invalid), ([], 1, []))
        saved = json.loads(self.project.read_text())["multiplexes"][0]
        self.assertEqual((saved["id"], saved["ports"]["output"]), ("lokaal-a", 9088))

    def test_upgrade_with_invalid_services_keeps_the_running_config(self):
        legacy = {"multiplexes": [{"id": "default", "label": "Lokaal A", "shortlabel": "LokaalA", "services": [
            _service("Bad", 9001, "0x1001", broadcast_mode="dab", bitrate=48, protection_profile="EEP_A",
                     encoder={"source_url": "x", "codec": "mp2", "bitrate": 48, "channels": 2,
                              "stereo_mode": "joint"})]}]}
        self._write(legacy)
        (self.d / "config" / "dabmux.conf").write_text("ON AIR\n")
        changed, _, invalid = self.sync.sync_once()
        self.assertEqual((changed, len(invalid)), ([], 1))
        # The on-air config moved to the new name, and the new program runs it.
        self.assertEqual((self.d / "config" / "dabmux-lokaal-a.conf").read_text(), "ON AIR\n")
        self.assertIn("[program:odr-dabmux-lokaal-a]", (self.d / "odcc-dabmux.conf").read_text())

    def test_one_bad_ensemble_does_not_hold_up_the_other(self):
        p = _two()
        p["multiplexes"][0]["services"][0].update(bitrate=48, broadcast_mode="dab", protection_profile="EEP_A",
                                                  encoder={"source_url": "x", "codec": "mp2", "bitrate": 48,
                                                           "channels": 2, "stereo_mode": "joint"})
        self._write(p)
        changed, _, invalid = self.sync.sync_once()
        self.assertEqual([i["ensemble"] for i in invalid], ["Lokaal A"])
        self.assertFalse((self.d / "config" / "dabmux-lokaal-a.conf").exists())
        self.assertTrue((self.d / "config" / "dabmux-regio-b.conf").exists())
        sup = (self.d / "odcc-dabmux.conf").read_text()
        self.assertIn("odr-dabmux-regio-b", sup)
        self.assertNotIn("odr-dabmux-lokaal-a", sup, "no program for an ensemble without a config file")

    def test_clash_writes_nothing(self):
        p = _two()
        p["multiplexes"][1]["ports"]["output"] = 9088
        self._write(p)
        with self.assertRaises(ens.EnsembleConfigError):
            self.sync.sync_once()
        self.assertEqual(list((self.d / "config").iterdir()), [])
        self.run.assert_not_called()

    def test_only_the_changed_ensemble_is_restarted(self):
        p = _two()
        self._write(p)
        self.sync.sync_once()  # first run registers both
        p2 = copy.deepcopy(p)
        p2["multiplexes"][1]["label"] = "Regio C"
        p2["multiplexes"][1]["shortlabel"] = "RegioC"
        self._write(p2)
        changed, _, _ = self.sync.sync_once()
        self.assertEqual(changed, ["odr-dabmux-regio-b"])


if __name__ == "__main__":
    unittest.main()
