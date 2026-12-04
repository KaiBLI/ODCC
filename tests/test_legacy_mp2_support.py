import tempfile
import unittest
from pathlib import Path

from app.core.dabmux import generate_dabmux, normalize_broadcast_mode
from app.core.dabmux_parser import parse_dabmux_conf


class LegacyMp2SupportTests(unittest.TestCase):
    def test_mixed_per_service_subchannel_types(self):
        mux = {
            "services": [
                {
                    "name": "Legacy",
                    "shortlabel": "LEGACY",
                    "service_id": "0x1001",
                    "bitrate": 96,
                    "protection": 3,
                    "zmq_port": 9001,
                    "broadcast_mode": "dab",
                    "encoder": {"codec": "mp2"},
                },
                {
                    "name": "Modern",
                    "shortlabel": "MODERN",
                    "service_id": "0x1002",
                    "bitrate": 96,
                    "protection": 3,
                    "zmq_port": 9002,
                    "broadcast_mode": "dabplus",
                    "encoder": {"codec": "aacplus"},
                },
            ]
        }

        conf = generate_dabmux(mux)
        # ODR-DabMux has no "dab" type: MP2 subchannels are "type audio".
        self.assertIn("type audio\n", conf)
        self.assertNotIn("type dab\n", conf)
        self.assertIn("type dabplus\n", conf)
        self.assertEqual(normalize_broadcast_mode(mux["services"][0]), "dab")
        self.assertEqual(normalize_broadcast_mode(mux["services"][1]), "dabplus")

    def test_mp2_codec_infers_legacy_mode_for_old_project_data(self):
        service = {"encoder": {"codec": "mp2"}}
        self.assertEqual(normalize_broadcast_mode(service), "dab")

    def test_transmission_mode_is_not_read_as_broadcast_mode(self):
        # transmission_mode is DAB transmission mode I-IV, not the codec family.
        self.assertEqual(normalize_broadcast_mode({"transmission_mode": "dab"}), "dabplus")
        self.assertEqual(normalize_broadcast_mode({"transmission_mode": 1, "encoder": {"codec": "mp2"}}), "dab")

    def test_import_preserves_per_service_subchannel_type(self):
        conf = """general {
    tist false
}
ensemble {
    id 0x8037
    ecc 0xE3
    label \"Mixed\"
    shortlabel \"Mixed\"
}
services {
    srv_radio1 {
        label \"Legacy\"
        shortlabel \"LEGACY\"
        id 0x1001
        pty 10
        language 9
    }
    srv_radio2 {
        label \"Modern\"
        shortlabel \"MODERN\"
        id 0x1002
        pty 10
        language 9
    }
}
subchannels {
    sub_radio1 {
        type audio
        inputfile \"tcp://*:9001\"
        bitrate 96
        id 1
        protection 3
    }
    sub_radio2 {
        type dabplus
        inputfile \"tcp://*:9002\"
        bitrate 96
        id 2
        protection 3
    }
}
components {
}
outputs {
}
"""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "dabmux.conf"
            path.write_text(conf, encoding="utf-8")
            parsed = parse_dabmux_conf(path)

        self.assertEqual(parsed["services"][0]["broadcast_mode"], "dab")
        self.assertEqual(parsed["services"][1]["broadcast_mode"], "dabplus")


if __name__ == "__main__":
    unittest.main()
