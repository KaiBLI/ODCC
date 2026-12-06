"""Secondary service components: on-air schedules, dabmux.conf output, import, checks and
the encoder wrapper that switches between the live and fallback streams."""
import importlib.util
import re
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from tests import core_alias  # noqa: F401

from core import audioenc_config  # noqa: E402
from core.components import component_errors, component_order, insert_position  # noqa: E402
from core.dabmux import generate_dabmux  # noqa: E402
from core.dabmux_parser import parse_dabmux_conf  # noqa: E402
from core.dabmux_validator import analyze_dabmux_conf  # noqa: E402
from core.ensembles import ensemble_errors  # noqa: E402
from core.schedule import (  # noqa: E402
    ScheduleError, describe_slot, is_on_air, next_off_air, next_on_air, normalize_schedule,
    offair_text, status,
)

TOOL = Path(__file__).resolve().parent.parent / "app" / "tools" / "odcc_schedule_exec.py"
_spec = importlib.util.spec_from_file_location("odcc_schedule_exec", TOOL)
schedule_exec = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(schedule_exec)

# 2027-01-02 is a Saturday.
SAT = datetime(2027, 1, 2)


def at(day_offset, hh, mm=0):
    return SAT + timedelta(days=day_offset, hours=hh, minutes=mm)


def scheduled(*slots, enabled=True, **kw):
    s = {"name": "Sports Extra", "number": 7, "primary": 1,
         "schedule": {"enabled": enabled, "slots": [dict(x) for x in slots]},
         "fallback_url": "https://example.org/fallback.mp3"}
    s.update(kw)
    return s


WEEKEND = {"days": [5, 6], "start": "14:00", "end": "18:00"}


class ScheduleTests(unittest.TestCase):
    def test_inside_and_outside_a_slot(self):
        s = scheduled(WEEKEND)
        self.assertTrue(is_on_air(s, at(0, 14)))
        self.assertTrue(is_on_air(s, at(1, 17, 59)))
        self.assertFalse(is_on_air(s, at(0, 18)))   # the end time is not included
        self.assertFalse(is_on_air(s, at(0, 13, 59)))
        self.assertFalse(is_on_air(s, at(2, 15)))   # Monday

    def test_disabled_schedule_is_always_on_air(self):
        self.assertTrue(is_on_air(scheduled(WEEKEND, enabled=False), at(2, 3)))
        self.assertTrue(is_on_air({"name": "Plain"}, at(2, 3)))

    def test_enabled_schedule_without_slots_is_always_off_air(self):
        s = scheduled()
        self.assertFalse(is_on_air(s, at(0, 15)))
        self.assertIsNone(next_on_air(s, at(0, 15)))
        self.assertEqual(status(s, at(0, 15))["text"], "Off air, nothing scheduled")

    def test_overnight_slot_runs_past_midnight(self):
        s = scheduled({"days": [4], "start": "22:00", "end": "02:00"})   # Friday night
        self.assertTrue(is_on_air(s, at(-1, 23)))
        self.assertTrue(is_on_air(s, at(0, 1, 30)))   # Saturday early morning
        self.assertFalse(is_on_air(s, at(0, 2)))
        self.assertFalse(is_on_air(s, at(0, 23)))     # Saturday isn't a start day

    def test_full_day_when_start_equals_end(self):
        s = scheduled({"days": [5], "start": "00:00", "end": "00:00"})
        self.assertTrue(is_on_air(s, at(0, 0)))
        self.assertTrue(is_on_air(s, at(0, 23, 59)))
        self.assertFalse(is_on_air(s, at(1, 0)))

    def test_every_two_weeks_counts_from_the_start_date(self):
        s = scheduled(dict(WEEKEND, every_weeks=2, **{"from": "2027-01-02"}))
        self.assertTrue(is_on_air(s, at(0, 15)))
        self.assertFalse(is_on_air(s, at(7, 15)))
        self.assertTrue(is_on_air(s, at(14, 15)))

    def test_from_and_until_limit_the_dates(self):
        s = scheduled(dict(WEEKEND, **{"from": "2027-01-03", "until": "2027-01-09"}))
        self.assertFalse(is_on_air(s, at(0, 15)))    # before "from"
        self.assertTrue(is_on_air(s, at(1, 15)))
        self.assertTrue(is_on_air(s, at(7, 15)))     # the until date is included
        self.assertFalse(is_on_air(s, at(8, 15)))

    def test_next_on_and_off_air(self):
        s = scheduled(WEEKEND)
        self.assertEqual(next_on_air(s, at(0, 9)), at(0, 14))
        self.assertEqual(next_on_air(s, at(0, 19)), at(1, 14))
        self.assertEqual(next_on_air(s, at(1, 19)), at(7, 14))
        self.assertEqual(next_off_air(s, at(0, 15)), at(0, 18))

    def test_touching_slots_join_up(self):
        s = scheduled({"days": [5], "start": "14:00", "end": "16:00"},
                      {"days": [5], "start": "16:00", "end": "18:00"})
        self.assertEqual(next_off_air(s, at(0, 15)), at(0, 18))

    def test_status_and_offair_text(self):
        s = scheduled(WEEKEND)
        self.assertEqual(status(s, at(0, 15))["text"], "On air until today 18:00")
        self.assertEqual(status(s, at(-2, 15))["text"], "Off air, back Sat 14:00")
        self.assertEqual(offair_text(s, at(0, 9)), "Sports Extra is off air. Back today 14:00")
        s["offair_text"] = "Live sport returns {next}"
        self.assertEqual(offair_text(s, at(0, 19)), "Live sport returns tomorrow 14:00")

    def test_normalize_rejects_bad_slots(self):
        for slot, message in [
            ({"days": [], "start": "14:00", "end": "15:00"}, "at least one day"),
            ({"days": [7], "start": "14:00", "end": "15:00"}, "Monday"),
            ({"days": [1], "start": "25:00", "end": "15:00"}, "not a time"),
            ({"days": [1], "start": "14:00", "end": "15:00", "every_weeks": 0}, "1 to 52"),
            ({"days": [1], "start": "14:00", "end": "15:00", "from": "2027-02-01", "until": "2027-01-01"},
             "before"),
        ]:
            with self.subTest(message):
                with self.assertRaisesRegex(ScheduleError, message):
                    normalize_schedule({"enabled": True, "slots": [slot]})

    def test_normalize_cleans_form_values(self):
        clean = normalize_schedule({"enabled": True, "slots": [
            {"days": ["6", "5", "5"], "start": "9:05", "end": "18:00", "every_weeks": "2"}]})
        self.assertEqual(clean["slots"][0], {"days": [5, 6], "start": "09:05", "end": "18:00",
                                             "every_weeks": 2, "from": "", "until": ""})
        self.assertEqual(describe_slot(clean["slots"][0]), "Sat, Sun 09:05-18:00, every 2 weeks")


def _mux():
    return {"label": "Test", "ecc": "0xA0", "ports": {}, "services": [
        {"name": "Main", "shortlabel": "MAIN", "number": 1, "service_id": "0xC001", "pty": 4,
         "language": 9, "bitrate": 96, "protection": 3, "zmq_port": 9001},
        {"name": "Other", "shortlabel": "OTHER", "number": 2, "service_id": "0xC002",
         "bitrate": 64, "protection": 3, "zmq_port": 9002},
        # Listed out of order on purpose: dabmux.conf must still put it under Main.
        {"name": "Main Sport", "shortlabel": "MainSpt", "number": 3, "primary": 1,
         "bitrate": 64, "protection": 3, "zmq_port": 9003,
         "schedule": {"enabled": True, "slots": [dict(WEEKEND)]},
         "fallback_url": "https://example.org/fallback.mp3"},
    ]}


def _blocks(conf, section, prefix):
    body = re.search(rf"^{section} \{{\n(.*?)^\}}", conf, re.S | re.M).group(1)
    return {name: dict(l.strip().split(" ", 1) for l in b.strip().splitlines())
            for name, b in re.findall(rf"^    ({prefix}\w+) \{{\n(.*?)^    \}}", body, re.S | re.M)}


class DabmuxConfTests(unittest.TestCase):
    def setUp(self):
        self.conf = generate_dabmux(_mux())

    def test_secondary_component_has_no_service_block(self):
        self.assertEqual(list(_blocks(self.conf, "services", "srv_")), ["srv_radio1", "srv_radio2"])

    def test_components_follow_their_primary_with_a_label(self):
        comps = _blocks(self.conf, "components", "comp_")
        self.assertEqual(list(comps), ["comp_radio1", "comp_radio3", "comp_radio2"])
        self.assertEqual(comps["comp_radio3"]["service"], "srv_radio1")
        self.assertEqual(comps["comp_radio3"]["subchannel"], "sub_radio3")
        self.assertEqual(comps["comp_radio3"]["label"], '"Main Sport"')
        self.assertEqual(comps["comp_radio3"]["shortlabel"], '"MainSpt"')
        # Only secondary components may carry a label (EN 300 401 V2.1.1).
        self.assertNotIn("label", comps["comp_radio1"])

    def test_every_component_has_its_own_subchannel(self):
        subs = _blocks(self.conf, "subchannels", "sub_")
        self.assertEqual(list(subs), ["sub_radio1", "sub_radio3", "sub_radio2"])
        self.assertEqual([s["id"] for s in subs.values()], ["1", "2", "3"])
        self.assertEqual(subs["sub_radio3"]["inputfile"], '"tcp://*:9003"')

    def test_without_secondaries_the_output_is_unchanged(self):
        mux = _mux()
        mux["services"] = mux["services"][:2]
        conf = generate_dabmux(mux)
        self.assertEqual(list(_blocks(conf, "components", "comp_")), ["comp_radio1", "comp_radio2"])
        self.assertNotIn("label \"Main\"\n        figtype", conf)

    def test_validator_accepts_more_components_than_services(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "dabmux.conf"
            path.write_text(self.conf, encoding="utf-8")
            report = analyze_dabmux_conf(path)
        texts = [(c["level"], c["text"]) for c in report["checks"]]
        self.assertIn(("ok", "1 secondary component(s) found"), texts)
        self.assertFalse([t for level, t in texts if level != "ok" and "component" in t], texts)

    def test_import_round_trip(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "dabmux.conf"
            path.write_text(self.conf, encoding="utf-8")
            parsed = parse_dabmux_conf(path)["services"]
        self.assertEqual([s["name"] for s in parsed], ["Main", "Main Sport", "Other"])
        self.assertEqual(parsed[1]["primary_ref"], 0)
        self.assertEqual(parsed[1]["zmq_port"], 9003)
        self.assertEqual(parsed[1]["bitrate"], 64)
        self.assertNotIn("service_id", parsed[1])
        self.assertEqual(parsed[2]["zmq_port"], 9002)


class ComponentTests(unittest.TestCase):
    def test_order_and_insert_position(self):
        services = _mux()["services"]
        self.assertEqual([(s["number"], p and p["number"]) for s, p in component_order(services)],
                         [(1, None), (3, 1), (2, None)])
        ordered = [services[0], services[2], services[1]]
        self.assertEqual(insert_position(ordered, ordered[0]), 2)

    def test_valid_mux_has_no_errors(self):
        self.assertEqual(component_errors(_mux()), [])
        self.assertEqual([e for e in ensemble_errors({"multiplexes": [_mux()]}) if "component" in e], [])

    def test_errors(self):
        mux = _mux()
        sec = mux["services"][2]
        sec["primary"] = 99
        sec["fallback_url"] = ""
        sec["schedule"]["slots"][0]["start"] = "nope"
        mux["services"][1]["schedule"] = {"enabled": True, "slots": []}
        errors = " | ".join(component_errors(mux))
        self.assertIn("primary service (number 99) is not in this ensemble", errors)
        self.assertIn("needs a fallback stream", errors)
        self.assertIn("time slot 1: start 'nope' is not a time", errors)
        self.assertIn("only secondary components can have an on-air schedule", errors)

    def test_fallback_must_be_a_url(self):
        mux = _mux()
        mux["services"][2]["fallback_url"] = "/srv/file.wav"
        self.assertIn("must be a URL", " ".join(component_errors(mux)))


ENC = ["/usr/bin/odr-audioenc", "-v", "http://live/stream", "-C", "3000", "--sbr",
       "-b", "64", "-o", "tcp://127.0.0.1:9003"]


class ScheduleExecTests(unittest.TestCase):
    def test_encoder_command_goes_through_the_wrapper(self):
        s = _mux()["services"][2]
        s["encoder"] = {"source_url": "http://live/stream", "codec": "aacplus", "bitrate": 64}
        cmd = audioenc_config.audioenc_command(s, 3)
        self.assertTrue(cmd.startswith("/usr/bin/python3 " + audioenc_config.SCHEDULE_EXEC + " --radio 3 -- "))
        self.assertIn("/usr/bin/odr-audioenc -v http://live/stream", cmd)

    def test_unscheduled_encoder_command_is_unchanged(self):
        s = {"name": "x", "encoder": {"source_url": "http://live/stream"}}
        self.assertTrue(audioenc_config.audioenc_command(s, 3).startswith("/usr/bin/odr-audioenc "))

    def test_on_air_keeps_the_live_input(self):
        s = scheduled(WEEKEND)
        cmd, state = schedule_exec.choose(ENC, s, False, at(0, 15))
        self.assertEqual((cmd, state), (ENC, "on-air"))

    def test_off_air_swaps_in_the_fallback(self):
        s = scheduled(WEEKEND)
        cmd, state = schedule_exec.choose(ENC, s, False, at(0, 9))
        self.assertEqual(state, "off-air")
        self.assertEqual(cmd, ["/usr/bin/odr-audioenc", "-v", "https://example.org/fallback.mp3", "-C", "3000",
                               "--sbr", "-b", "64", "-o", "tcp://127.0.0.1:9003"])

    def test_off_air_replaces_a_file_input_too(self):
        enc = ["/usr/bin/python3", "/x/limiter.py", "--radio", "3", "--",
               "/usr/bin/odr-audioenc", "-i", "/srv/live.wav", "-f", "wav", "-b", "64"]
        cmd = schedule_exec.replace_input(enc, "https://fb")
        self.assertEqual(cmd, ["/usr/bin/python3", "/x/limiter.py", "--radio", "3", "--",
                               "/usr/bin/odr-audioenc", "-v", "https://fb", "-C", "3000", "-b", "64"])

    def test_stream_key_only_on_the_live_stream(self):
        s = scheduled(WEEKEND)
        cmd, _ = schedule_exec.choose(ENC, s, True, at(0, 15))
        self.assertIn("skey=", cmd[2])
        cmd, _ = schedule_exec.choose(ENC, s, True, at(0, 9))
        self.assertEqual(cmd[2], "https://example.org/fallback.mp3")

    def test_without_fallback_stays_on_the_live_input(self):
        s = scheduled(WEEKEND, fallback_url="")
        self.assertEqual(schedule_exec.choose(ENC, s, False, at(0, 9)), (ENC, "on-air"))


if __name__ == "__main__":
    unittest.main()
