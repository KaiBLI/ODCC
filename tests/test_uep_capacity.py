import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app.core import capacity
from app.core.dabmux import generate_dabmux
from app.core.dabmux_parser import parse_dabmux_conf
from app.core.dabmux_validator import analyze_dabmux_conf
from app.core.protection import (
    UEP_TABLE,
    protection_error,
    protection_label,
    service_profile,
    subchannel_cu,
    uep_levels,
)


def _svc(**kw):
    base = {"name": "S", "bitrate": 128, "protection": 3, "zmq_port": 9001}
    base.update(kw)
    return base


class UepTableTests(unittest.TestCase):
    def test_table_has_all_64_rows_from_en_300_401_table_6(self):
        self.assertEqual(len(UEP_TABLE), 64)

    def test_known_sizes(self):
        # Spot checks against EN 300 401 Table 6.
        self.assertEqual(UEP_TABLE[(32, 5)], 16)
        self.assertEqual(UEP_TABLE[(32, 1)], 35)
        self.assertEqual(UEP_TABLE[(128, 3)], 96)
        self.assertEqual(UEP_TABLE[(192, 3)], 140)
        self.assertEqual(UEP_TABLE[(384, 1)], 416)

    def test_bitrates_without_every_level(self):
        self.assertEqual(uep_levels(56), [2, 3, 4, 5])
        self.assertEqual(uep_levels(112), [2, 3, 4, 5])
        self.assertEqual(uep_levels(320), [2, 4, 5])
        self.assertEqual(uep_levels(384), [1, 3, 5])
        self.assertEqual(uep_levels(72), [])


class ProtectionRuleTests(unittest.TestCase):
    def test_uep_valid_for_mp2(self):
        self.assertIsNone(protection_error("dab", "UEP", 3, 128))
        self.assertIsNone(protection_error("dab", "UEP", 5, 32))

    def test_uep_rejected_for_dabplus(self):
        self.assertIn("only available for MP2", protection_error("dabplus", "UEP", 3, 128))

    def test_uep_pair_missing_from_table_is_rejected(self):
        # ODR-DabMux would silently fall back to EEP for these.
        self.assertIn("no profile", protection_error("dab", "UEP", 1, 56))
        self.assertIn("no profile", protection_error("dab", "UEP", 3, 72))

    def test_eep_levels_and_eep_b_bitrate(self):
        self.assertIsNone(protection_error("dab", "EEP_A", 3, 72))
        self.assertIn("1-4", protection_error("dabplus", "EEP_A", 5, 96))
        self.assertIn("multiple of 32", protection_error("dabplus", "EEP_B", 3, 80))
        self.assertIsNone(protection_error("dabplus", "EEP_B", 3, 96))

    def test_default_profile_follows_odr_dabmux(self):
        self.assertEqual(service_profile(_svc(broadcast_mode="dab")), "UEP")
        self.assertEqual(service_profile(_svc(encoder={"codec": "mp2"})), "UEP")
        self.assertEqual(service_profile(_svc(broadcast_mode="dabplus")), "EEP_A")
        self.assertEqual(service_profile(_svc(broadcast_mode="dab", protection_profile="eep-a")), "EEP_A")

    def test_labels(self):
        self.assertEqual(protection_label(_svc(broadcast_mode="dab")), "UEP 3")
        self.assertEqual(protection_label(_svc()), "EEP 3-A")
        self.assertEqual(protection_label(_svc(protection_profile="EEP_B", protection=2)), "EEP 2-B")


class CapacityTests(unittest.TestCase):
    def test_eep_sizes_unchanged(self):
        self.assertEqual(subchannel_cu("EEP_A", 3, 96), 72)
        self.assertEqual(subchannel_cu("EEP_A", 1, 96), 144)
        self.assertEqual(subchannel_cu("EEP_B", 1, 32), 27)
        self.assertEqual(capacity.service_cu(_svc(bitrate=96)), 72)

    def test_uep_service_uses_table(self):
        self.assertEqual(capacity.service_cu(_svc(broadcast_mode="dab", bitrate=128, protection=3)), 96)
        self.assertEqual(capacity.service_cu(_svc(broadcast_mode="dab", bitrate=192, protection=3)), 140)

    def test_summary_reports_invalid_services(self):
        services = [
            _svc(name="Legacy", broadcast_mode="dab", bitrate=128, protection=3),
            _svc(name="Broken", broadcast_mode="dab", bitrate=56, protection=1),
            _svc(name="Modern", bitrate=96, protection=3),
        ]
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "project.json"
            import json
            path.write_text(json.dumps({"multiplexes": [{"services": services}]}))
            with mock.patch.object(capacity, "PROJECT", path):
                summary = capacity.get_capacity_summary()
        self.assertEqual(summary["used"], 96 + 0 + 72)
        self.assertEqual(len(summary["errors"]), 1)
        self.assertIn("Broken", summary["errors"][0])
        self.assertEqual(summary["detail"][0]["profile"], "UEP")


class MuxConfigTests(unittest.TestCase):
    def _mux(self):
        return {"services": [
            _svc(name="Legacy", broadcast_mode="dab", bitrate=128, protection=3),
            _svc(name="LegacyEEP", broadcast_mode="dab", protection_profile="EEP_A", bitrate=96, protection=3, zmq_port=9002),
            _svc(name="Modern", bitrate=96, protection=3, zmq_port=9003),
        ]}

    def test_generator_writes_explicit_profile(self):
        conf = generate_dabmux(self._mux())
        subs = conf.split("subchannels {", 1)[1].split("components {", 1)[0]
        self.assertIn("type audio\n", subs)
        self.assertEqual(subs.count("protection-profile UEP\n"), 1)
        self.assertEqual(subs.count("protection-profile EEP_A\n"), 2)

    def test_round_trip_through_parser_and_validator(self):
        conf = generate_dabmux(self._mux())
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "dabmux.conf"
            path.write_text(conf, encoding="utf-8")
            parsed = parse_dabmux_conf(path)
            report = analyze_dabmux_conf(path)

        self.assertEqual([s["broadcast_mode"] for s in parsed["services"]], ["dab", "dab", "dabplus"])
        self.assertEqual([s["protection_profile"] for s in parsed["services"]], ["UEP", "EEP_A", "EEP_A"])
        errors = [c["text"] for c in report["checks"] if c["level"] == "error"]
        self.assertEqual(errors, [])

    def test_parser_applies_odr_dabmux_defaults_when_profile_missing(self):
        conf = generate_dabmux(self._mux()).replace("        protection-profile UEP\n", "").replace(
            "        protection-profile EEP_A\n", "")
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "dabmux.conf"
            path.write_text(conf, encoding="utf-8")
            parsed = parse_dabmux_conf(path)
        # Without protection-profile ODR-DabMux uses UEP for audio and EEP_A for dabplus.
        self.assertEqual([s["protection_profile"] for s in parsed["services"]], ["UEP", "UEP", "EEP_A"])

    def test_validator_flags_bad_type_and_uep(self):
        conf = generate_dabmux(self._mux())
        conf = conf.replace("type audio", "type dab", 1)
        conf = conf.replace("        bitrate 96\n        id 3\n        protection-profile EEP_A",
                            "        bitrate 96\n        id 3\n        protection-profile UEP")
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "dabmux.conf"
            path.write_text(conf, encoding="utf-8")
            report = analyze_dabmux_conf(path)
        errors = " | ".join(c["text"] for c in report["checks"] if c["level"] == "error")
        self.assertIn("onbekend type 'dab'", errors)
        self.assertIn("only available for MP2", errors)
        self.assertFalse(report["ok"])


if __name__ == "__main__":
    unittest.main()
