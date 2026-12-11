"""How a service's encoder reaches its input: ODCC wires its own, an external one is left alone."""
import time
import unittest

from tests import core_alias  # noqa: F401

from core import audioenc_config as ac  # noqa: E402
from core import now_playing as np  # noqa: E402
from tests.test_now_playing import Base, svc  # noqa: E402


def service(number, port, **enc):
    return {"number": number, "name": f"S{number}", "bitrate": 96, "protection": 3,
            "broadcast_mode": "dabplus", "zmq_port": port,
            "encoder": {"source_url": f"http://radio/{number}", "codec": "aacplus", "bitrate": 96, **enc}}


class OutputTests(unittest.TestCase):
    def test_output_always_follows_the_input_port(self):
        # A stale output_url from an old config, pointing at the wrong port, is ignored.
        s = service(3, 9007, output_url="tcp://127.0.0.1:9999")
        s["output_url"] = "tcp://127.0.0.1:9998"
        self.assertEqual(ac.encoder_defaults(s, 3)["output_url"], "tcp://127.0.0.1:9007")
        self.assertTrue(ac.audioenc_command(s, 3).endswith("-o tcp://127.0.0.1:9007"))

    def test_external_encoder_gets_no_program(self):
        s = service(2, 9002, external=True)
        self.assertTrue(ac.is_external(s))
        self.assertIsNone(ac.audioenc_command(s, 2))
        conf = ac.generate_supervisor_config({"multiplexes": [{"services": [service(1, 9001), s]}]})
        self.assertIn("[program:odcc-audioenc-radio1]", conf)
        self.assertNotIn("[program:odcc-audioenc-radio2]", conf)
        self.assertIn("odcc-audioenc-radio2 skipped: an external encoder feeds this service", conf)

    def test_states_and_summary_name_external_encoders(self):
        project = {"multiplexes": [{"services": [service(1, 9001), service(2, 9002, external=True)]}]}
        status = "odcc-audioenc-radio1   RUNNING   pid 1, uptime 0:01:00\n"
        rows = ac.encoder_states(project, status)
        self.assertEqual([r["state"] for r in rows], ["RUNNING", "EXTERNAL"])
        summary = ac.deploy_summary(project, status)
        self.assertIn("Deployed 1 encoder program(s).", summary)
        self.assertIn("External encoder: radio2.", summary)


class NowPlayingTests(Base):
    def test_external_encoder_is_not_reported_stopped(self):
        self.station_dir(1, auto={"ok": True, "artist": "A", "title": "B", "updated": int(time.time())})
        s = np.station({}, svc(1, encoder={"external": True}), {"odcc-padenc-radio1": {"state": "RUNNING"}})
        self.assertEqual(s["status"], "on_air")


if __name__ == "__main__":
    unittest.main()
