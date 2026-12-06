"""Checks on the subchannel blocks generate_dabmux() writes for ODR-DabMux.

The config is read here with a small, separate reader instead of the app's own
parser, so the generator and parser can't hide each other's mistakes.
"""
import json
import re
import tempfile
import unittest
from pathlib import Path

from app.core.dabmux import generate_dabmux
from app.core.dabmux_parser import parse_dabmux_conf
from app.core.dabmux_validator import analyze_dabmux_conf
from app.core.protection import UEP_TABLE

REPO = Path(__file__).resolve().parent.parent
VALID_SUBCHANNEL_TYPES = {"audio", "dabplus", "data", "packet", "enhancedpacket"}


def subchannel_blocks(conf):
    """{block name: [(key, value), ...]} for each sub_* block in the subchannels section."""
    section = re.search(r"^subchannels \{\n(.*?)^\}", conf, re.S | re.M).group(1)
    blocks = {}
    for name, body in re.findall(r"^    (sub_\w+) \{\n(.*?)^    \}", section, re.S | re.M):
        lines = []
        for line in body.splitlines():
            key, _, value = line.strip().partition(" ")
            lines.append((key, value.strip('"')))
        blocks[name] = lines
    return blocks


def values(lines, key):
    return [v for k, v in lines if k == key]


def svc(name, **kw):
    base = {"name": name, "bitrate": 96, "protection": 3}
    base.update(kw)
    return base


# (service, expected type, expected profile)
CASES = [
    (svc("Mp2Uep", broadcast_mode="dab", bitrate=128), "audio", "UEP"),
    (svc("Mp2EepA", broadcast_mode="dab", protection_profile="EEP_A"), "audio", "EEP_A"),
    (svc("Mp2EepB", broadcast_mode="dab", protection_profile="EEP_B", bitrate=128, protection=2), "audio", "EEP_B"),
    (svc("AacEepA"), "dabplus", "EEP_A"),
    (svc("AacEepB", protection_profile="EEP_B", bitrate=64, protection=4), "dabplus", "EEP_B"),
    # Older project files: no broadcast_mode or profile stored, mode worked out from the codec.
    (svc("OldMp2", bitrate=192, encoder={"codec": "mp2"}), "audio", "UEP"),
    (svc("OldAac", encoder={"codec": "aacplus"}), "dabplus", "EEP_A"),
    (svc("Bare"), "dabplus", "EEP_A"),
    # Spellings the app accepts for the mode and profile.
    (svc("Alias", broadcast_mode="MP2", protection_profile="eep-a"), "audio", "EEP_A"),
]


class SubchannelBlockTests(unittest.TestCase):
    def setUp(self):
        self.mux = {"services": [dict(s, zmq_port=9001 + i) for i, (s, _, _) in enumerate(CASES)]}
        self.conf = generate_dabmux(self.mux)
        self.blocks = subchannel_blocks(self.conf)

    def test_one_block_per_service(self):
        self.assertEqual(len(self.blocks), len(CASES))

    def test_each_block_has_the_expected_lines(self):
        for i, (service, sub_type, profile) in enumerate(CASES, start=1):
            with self.subTest(service["name"]):
                lines = self.blocks[f"sub_radio{i}"]
                for key in ("type", "protection-profile", "protection", "bitrate", "id", "inputfile"):
                    self.assertEqual(len(values(lines, key)), 1, f"{key} should appear exactly once")
                self.assertEqual(values(lines, "type"), [sub_type])
                self.assertEqual(values(lines, "protection-profile"), [profile])
                self.assertEqual(values(lines, "protection"), [str(service["protection"])])
                self.assertEqual(values(lines, "bitrate"), [str(service["bitrate"])])
                self.assertEqual(values(lines, "id"), [str(i)])
                self.assertEqual(values(lines, "inputfile"), [f"tcp://*:{9000 + i}"])

    def test_only_types_odr_dabmux_knows(self):
        found = {values(lines, "type")[0] for lines in self.blocks.values()}
        self.assertLessEqual(found, VALID_SUBCHANNEL_TYPES)
        self.assertNotRegex(self.conf, r"(?m)^\s*type dab\s*$")

    def test_zmq_input_settings_on_every_block(self):
        # ODR-DabMux refuses a ZMQ input without both, for audio and dabplus alike.
        for name, lines in self.blocks.items():
            with self.subTest(name):
                self.assertEqual(len(values(lines, "zmq-buffer")), 1)
                self.assertEqual(len(values(lines, "zmq-prebuffering")), 1)

    def test_components_point_at_existing_subchannels(self):
        components = re.findall(r"^\s*subchannel (sub_\w+)$", self.conf, re.M)
        self.assertEqual(sorted(components), sorted(self.blocks))

    def test_validator_accepts_it(self):
        report = _validate(self.conf)
        self.assertEqual(_errors(report), [])
        self.assertTrue(report["ok"])


class UepTableCoverageTests(unittest.TestCase):
    def test_every_uep_row_generates_and_validates(self):
        services = [svc(f"U{br}-{lvl}", broadcast_mode="dab", bitrate=br, protection=lvl, zmq_port=9001 + i)
                    for i, (br, lvl) in enumerate(sorted(UEP_TABLE))]
        conf = generate_dabmux({"services": services})
        blocks = subchannel_blocks(conf)
        self.assertEqual(len(blocks), 64)
        for lines in blocks.values():
            self.assertEqual(values(lines, "protection-profile"), ["UEP"])
        self.assertEqual(_errors(_validate(conf)), [])

    def test_pairs_outside_the_table_are_flagged(self):
        # ODR-DabMux would quietly use EEP for these, so the validator must catch them.
        bad = [(56, 1), (112, 1), (320, 1), (320, 3), (384, 2), (384, 4), (72, 3)]
        services = [svc(f"B{br}-{lvl}", broadcast_mode="dab", bitrate=br, protection=lvl, zmq_port=9001 + i)
                    for i, (br, lvl) in enumerate(bad)]
        errors = _errors(_validate(generate_dabmux({"services": services})))
        self.assertEqual(len([e for e in errors if "UEP has no profile" in e]), len(bad))


class RoundTripTests(unittest.TestCase):
    def test_generate_parse_generate_is_stable(self):
        mux = {"services": [dict(s, zmq_port=9001 + i) for i, (s, _, _) in enumerate(CASES)]}
        first = generate_dabmux(mux)
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "dabmux.conf"
            path.write_text(first, encoding="utf-8")
            parsed = parse_dabmux_conf(path)
        second = generate_dabmux(parsed)
        self.assertEqual(subchannel_blocks(second), subchannel_blocks(first))


class ExampleProjectTests(unittest.TestCase):
    def test_shipped_example_generates_valid_dabplus_config(self):
        project = json.loads((REPO / "app" / "config" / "project.example.json").read_text(encoding="utf-8"))
        conf = generate_dabmux(project["multiplexes"][0])
        blocks = subchannel_blocks(conf)
        self.assertEqual(len(blocks), 4)
        for lines in blocks.values():
            self.assertEqual(values(lines, "type"), ["dabplus"])
            self.assertEqual(values(lines, "protection-profile"), ["EEP_A"])
        self.assertEqual(_errors(_validate(conf)), [])


class EccCheckTests(unittest.TestCase):
    CONF = "ensemble {\n    ecc %s\n}\n"

    def _ecc_checks(self, ecc, expected=None, country=None):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "dabmux.conf"
            path.write_text(self.CONF % ecc, encoding="utf-8")
            report = analyze_dabmux_conf(path, expected, country)
        return [(c["level"], c["text"]) for c in report["checks"] if "ECC" in c["text"]]

    def test_non_dutch_ecc_matching_country_is_ok(self):
        checks = self._ecc_checks("0xa0", "0xA0", "United States")
        self.assertEqual(checks, [("ok", "ECC 0xa0 matches the ensemble's country (United States)")])

    def test_ecc_not_matching_country_warns(self):
        checks = self._ecc_checks("0xE3", "0xA0", "United States")
        self.assertEqual(checks, [("warn", "ECC is 0xE3, but the ensemble's country (United States) uses 0xA0")])

    def test_ecc_without_ensemble_settings_is_ok(self):
        self.assertEqual(self._ecc_checks("0xE3"), [("ok", "ECC 0xE3")])

    def test_invalid_ecc_is_an_error(self):
        self.assertEqual(self._ecc_checks("zz", "0xA0")[0][0], "error")


def _validate(conf):
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "dabmux.conf"
        path.write_text(conf, encoding="utf-8")
        return analyze_dabmux_conf(path)


def _errors(report):
    return [c["text"] for c in report["checks"] if c["level"] == "error"]


if __name__ == "__main__":
    unittest.main()
