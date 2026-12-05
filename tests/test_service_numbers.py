"""Services keep a permanent number (radioN), so deleting one never renames the others."""
import copy
import importlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests import core_alias  # noqa: F401  (registers app.core.* as core.*)

from core import audioenc_config, dabmux  # noqa: E402
from core.project import (  # noqa: E402
    load_project, migrate_project, new_service_number, number_at, read_project, service_key,
)


def _service(name, port, **kw):
    s = {"name": name, "shortlabel": name[:8].upper(), "service_id": hex(0x1000 + port % 100),
         "bitrate": 96, "protection": 3, "pty": 10, "language": 9, "zmq_port": port,
         "encoder": {"source_url": f"http://x/{name}", "codec": "aacplus", "bitrate": 96, "channels": 2}}
    s.update(kw)
    return s


def _legacy(*names):
    """A project as saved before service numbers existed."""
    return {"multiplexes": [{"label": "T", "shortlabel": "T", "services": [
        _service(n, 9001 + i) for i, n in enumerate(names)]}]}


def _programs(project):
    conf = audioenc_config.generate_supervisor_config(project)
    return [line[len("[program:"):-1] for line in conf.splitlines() if line.startswith("[program:")]


class MigrationTests(unittest.TestCase):
    def test_existing_services_keep_their_positional_names(self):
        p = _legacy("A", "B", "C")
        self.assertTrue(migrate_project(p))
        self.assertEqual([s["number"] for s in p["multiplexes"][0]["services"]], [1, 2, 3])
        self.assertEqual(p["next_service_number"], 4)
        self.assertEqual(p["multiplexes"][0]["id"], "t")  # config name from the label

    def test_migration_is_stable(self):
        p = _legacy("A", "B")
        migrate_project(p)
        before = copy.deepcopy(p)
        self.assertFalse(migrate_project(p))
        self.assertEqual(p, before)

    def test_duplicate_numbers_are_repaired(self):
        p = _legacy("A", "B", "C")
        for s in p["multiplexes"][0]["services"]:
            s["number"] = 1
        p["next_service_number"] = 2
        migrate_project(p)
        numbers = [s["number"] for s in p["multiplexes"][0]["services"]]
        self.assertEqual(len(set(numbers)), 3)
        self.assertEqual(numbers[0], 1)

    def test_numbers_are_unique_across_ensembles(self):
        p = _legacy("A", "B")
        p["multiplexes"].append({"label": "U", "services": [_service("C", 9010), _service("D", 9011)]})
        migrate_project(p)
        numbers = [s["number"] for m in p["multiplexes"] for s in m["services"]]
        self.assertEqual(numbers, [1, 2, 3, 4])
        self.assertEqual([m["id"] for m in p["multiplexes"]], ["t", "u"])

    def test_read_project_migrates_in_memory_only(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "project.json"
            path.write_text(json.dumps(_legacy("A")))
            self.assertEqual(read_project(path)["multiplexes"][0]["services"][0]["number"], 1)
            self.assertNotIn("number", path.read_text())
            # The web app's load saves it.
            load_project(path)
            self.assertEqual(json.loads(path.read_text())["next_service_number"], 2)


class DeleteTests(unittest.TestCase):
    def setUp(self):
        self.p = _legacy("A", "B", "C")
        migrate_project(self.p)
        del self.p["multiplexes"][0]["services"][1]  # delete B (radio2)

    def test_deleting_a_service_renames_no_other(self):
        self.assertEqual(_programs(self.p), ["odcc-audioenc-radio1", "odcc-audioenc-radio3"])
        conf = audioenc_config.generate_supervisor_config(self.p)
        self.assertIn("/tmp/odcc-audioenc-radio3.stats", conf)
        self.assertNotIn("dls.txt", conf)  # the metadata engine writes DLS, not audioenc
        self.assertIn("-P odcc-pad-radio3", conf)

    def test_mux_blocks_follow_the_number(self):
        conf = dabmux.generate_dabmux(self.p["multiplexes"][0])
        self.assertIn("sub_radio3 {", conf)
        self.assertNotIn("sub_radio2", conf)

    def test_new_service_never_reuses_a_deleted_number(self):
        self.assertEqual(new_service_number(self.p), 4)
        self.assertEqual(new_service_number(self.p), 5)

    def test_unnumbered_service_after_migration_gets_a_fresh_number(self):
        # E.g. an imported service: radio2 belonged to a deleted service, so it isn't reused.
        self.p["multiplexes"][0]["services"].append(_service("D", 9009))
        migrate_project(self.p)
        self.assertEqual(service_key(self.p["multiplexes"][0]["services"][-1]), "radio4")

    def test_position_maps_to_number(self):
        self.assertEqual([number_at(self.p, i) for i in (1, 2, 3)], [1, 3, None])

    def test_encoder_states_use_numbers(self):
        status = ("odcc-audioenc-radio1   RUNNING   pid 1, uptime 0:01:00\n"
                  "odcc-audioenc-radio3   FATAL     Exited too quickly\n")
        rows = audioenc_config.encoder_states(self.p, status)
        self.assertEqual([(r["program"], r["state"]) for r in rows],
                         [("odcc-audioenc-radio1", "RUNNING"), ("odcc-audioenc-radio3", "FATAL")])


class DaemonTests(unittest.TestCase):
    def _write(self, d, project):
        path = Path(d) / "project.json"
        path.write_text(json.dumps(project))
        return path

    def test_stats_receiver_listens_on_numbered_sockets(self):
        receiver = importlib.import_module("app.scripts.audio_stats_receiver")
        p = _legacy("A", "B", "C")
        migrate_project(p)
        del p["multiplexes"][0]["services"][0]
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(receiver, "PROJECT", self._write(d, p)):
            self.assertEqual(receiver.service_numbers(), {2, 3})

    def test_auto_services_pad_config_uses_numbers(self):
        auto = importlib.import_module("app.scripts.odcc_auto_services")
        p = _legacy("A", "B", "C")
        migrate_project(p)
        del p["multiplexes"][0]["services"][0]
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(auto, "PROJECT", self._write(d, p)), \
                mock.patch.object(auto, "padenc_path", return_value="/usr/bin/odr-padenc"):
            _, services = auto.load_project()
            conf = auto.pad_config(services).replace("\\", "/")  # Path separators on Windows
        self.assertEqual([n for n, _ in services], [2, 3])
        self.assertIn("[program:odcc-padenc-radio3]", conf)
        self.assertIn("-o odcc-pad-radio3 -t /home/odr/pad/radio3/dls.txt", conf)
        self.assertNotIn("radio1", conf)


if __name__ == "__main__":
    unittest.main()
