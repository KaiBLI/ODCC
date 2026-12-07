"""Secondary service components and on-air hours: schedules, dabmux.conf output, import,
checks, capacity, the ODR-DabMux remote control client and the scheduler."""
import importlib.util
import json
import re
import socket
import tempfile
import threading
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

from tests import core_alias  # noqa: F401

from core import audioenc_config  # noqa: E402
from core.capacity import get_capacity_summary, peak_on_air, service_cu  # noqa: E402
from core.components import component_errors, component_order, insert_position  # noqa: E402
from core.dabmux import generate_dabmux, subchannel_name  # noqa: E402
from core.dabmux_parser import parse_dabmux_conf  # noqa: E402
from core.dabmux_rc import RemoteControl, RemoteControlError  # noqa: E402
from core.dabmux_validator import analyze_dabmux_conf  # noqa: E402
from core.ensembles import ensemble_errors  # noqa: E402
from core.schedule import (  # noqa: E402
    ScheduleError, describe_slot, is_on_air, is_scheduled, next_off_air, next_on_air,
    normalize_schedule, status, windows,
)

SCRIPT = Path(__file__).resolve().parent.parent / "app" / "scripts" / "odcc_scheduler.py"
_spec = importlib.util.spec_from_file_location("odcc_scheduler", SCRIPT)
scheduler = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(scheduler)

# 2027-01-02 is a Saturday.
SAT = datetime(2027, 1, 2)


def at(day_offset, hh, mm=0):
    return SAT + timedelta(days=day_offset, hours=hh, minutes=mm)


def weekend():
    return {"days": [5, 6], "start": "14:00", "end": "18:00"}


def scheduled(*slots, always_on=False, **kw):
    s = {"name": "Daily Service", "number": 7, "primary": 1,
         "schedule": {"always_on": always_on, "slots": [dict(x) for x in slots]}}
    s.update(kw)
    return s


class ScheduleTests(unittest.TestCase):
    def test_inside_and_outside_a_slot(self):
        s = scheduled(weekend())
        self.assertTrue(is_on_air(s, at(0, 14)))
        self.assertTrue(is_on_air(s, at(1, 17, 59)))
        self.assertFalse(is_on_air(s, at(0, 18)))   # the end time is not included
        self.assertFalse(is_on_air(s, at(0, 13, 59)))
        self.assertFalse(is_on_air(s, at(2, 15)))   # Monday

    def test_24_7_is_the_default(self):
        self.assertTrue(is_on_air({"name": "Plain"}, at(2, 3)))
        self.assertFalse(is_scheduled({"name": "Plain"}))
        s = scheduled(weekend(), always_on=True)
        self.assertTrue(is_on_air(s, at(2, 3)))     # slots are kept but not used
        self.assertEqual(status(s, at(2, 3))["text"], "On air 24/7")

    def test_early_branch_enabled_flag_still_reads(self):
        self.assertTrue(is_scheduled({"schedule": {"enabled": True, "slots": []}}))
        self.assertFalse(is_scheduled({"schedule": {"enabled": False, "slots": []}}))

    def test_scheduled_without_slots_is_always_off_air(self):
        s = scheduled()
        self.assertFalse(is_on_air(s, at(0, 15)))
        self.assertIsNone(next_on_air(s, at(0, 15)))
        self.assertEqual(status(s, at(0, 15))["text"], "Off air, nothing scheduled")

    def test_overnight_slot_runs_past_midnight(self):
        s = scheduled({"days": [4], "start": "22:00", "end": "02:00"})   # Friday night
        self.assertTrue(is_on_air(s, at(-1, 23)))
        self.assertTrue(is_on_air(s, at(0, 1, 30)))
        self.assertFalse(is_on_air(s, at(0, 2)))
        self.assertFalse(is_on_air(s, at(0, 23)))

    def test_full_day_when_start_equals_end(self):
        s = scheduled({"days": [5], "start": "00:00", "end": "00:00"})
        self.assertTrue(is_on_air(s, at(0, 0)))
        self.assertTrue(is_on_air(s, at(0, 23, 59)))
        self.assertFalse(is_on_air(s, at(1, 0)))

    def test_every_two_weeks_counts_from_the_start_date(self):
        s = scheduled(dict(weekend(), every_weeks=2, **{"from": "2027-01-02"}))
        self.assertTrue(is_on_air(s, at(0, 15)))
        self.assertFalse(is_on_air(s, at(7, 15)))
        self.assertTrue(is_on_air(s, at(14, 15)))

    def test_from_and_until_limit_the_dates(self):
        s = scheduled(dict(weekend(), **{"from": "2027-01-03", "until": "2027-01-09"}))
        self.assertFalse(is_on_air(s, at(0, 15)))
        self.assertTrue(is_on_air(s, at(1, 15)))
        self.assertTrue(is_on_air(s, at(7, 15)))
        self.assertFalse(is_on_air(s, at(8, 15)))

    def test_next_on_and_off_air(self):
        s = scheduled(weekend())
        self.assertEqual(next_on_air(s, at(0, 9)), at(0, 14))
        self.assertEqual(next_on_air(s, at(0, 19)), at(1, 14))
        self.assertEqual(next_on_air(s, at(1, 19)), at(7, 14))
        self.assertEqual(next_off_air(s, at(0, 15)), at(0, 18))

    def test_touching_slots_join_up(self):
        s = scheduled({"days": [5], "start": "14:00", "end": "16:00"},
                      {"days": [5], "start": "16:00", "end": "18:00"})
        self.assertEqual(next_off_air(s, at(0, 15)), at(0, 18))
        self.assertEqual(windows(s, at(0, 0), at(1, 0)), [(at(0, 14), at(0, 18))])

    def test_status(self):
        s = scheduled(weekend())
        self.assertEqual(status(s, at(0, 15))["text"], "On air until today 18:00")
        self.assertEqual(status(s, at(-2, 15))["text"], "Off air, back Sat 14:00")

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
                    normalize_schedule({"always_on": False, "slots": [slot]})

    def test_normalize_cleans_form_values(self):
        clean = normalize_schedule({"always_on": False, "slots": [
            {"days": ["6", "5", "5"], "start": "9:05", "end": "18:00", "every_weeks": "2"}]})
        self.assertEqual(clean["slots"][0], {"days": [5, 6], "start": "09:05", "end": "18:00",
                                             "every_weeks": 2, "from": "", "until": ""})
        self.assertEqual(describe_slot(clean["slots"][0]), "Sat, Sun 09:05-18:00, every 2 weeks")


def _mux():
    return {"id": "test", "label": "Test", "ecc": "0xE1", "ports": {"telnet": 12721}, "services": [
        {"name": "Radio 4", "shortlabel": "Radio 4", "number": 1, "service_id": "0xC224", "pty": 3,
         "language": 9, "bitrate": 96, "protection": 3, "zmq_port": 9001},
        {"name": "Other", "shortlabel": "Other", "number": 2, "service_id": "0xC002",
         "bitrate": 64, "protection": 3, "zmq_port": 9002},
        # Listed out of order on purpose: dabmux.conf must still put it under Radio 4.
        {"name": "Daily Service", "shortlabel": "Daily", "number": 3, "primary": 1,
         "bitrate": 64, "protection": 3, "zmq_port": 9003,
         "schedule": {"always_on": False, "slots": [weekend()]}},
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
        self.assertEqual(comps["comp_radio3"]["label"], '"Daily Service"')
        self.assertEqual(comps["comp_radio3"]["shortlabel"], '"Daily"')
        self.assertNotIn("label", comps["comp_radio1"])

    def test_every_component_has_its_own_subchannel(self):
        subs = _blocks(self.conf, "subchannels", "sub_")
        self.assertEqual(list(subs), ["sub_radio1", "sub_radio3", "sub_radio2"])
        self.assertEqual([s["id"] for s in subs.values()], ["1", "2", "3"])
        self.assertEqual(subs["sub_radio3"]["inputfile"], '"tcp://*:9003"')
        self.assertEqual(subchannel_name(_mux()["services"][2]), "sub_radio3")

    def test_without_secondaries_the_output_is_unchanged(self):
        mux = _mux()
        mux["services"] = mux["services"][:2]
        self.assertEqual(list(_blocks(generate_dabmux(mux), "components", "comp_")),
                         ["comp_radio1", "comp_radio2"])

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
        self.assertEqual([s["name"] for s in parsed], ["Radio 4", "Daily Service", "Other"])
        self.assertEqual(parsed[1]["primary_ref"], 0)
        self.assertEqual(parsed[1]["zmq_port"], 9003)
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
        mux["services"][2]["primary"] = 99
        mux["services"][1]["schedule"] = {"always_on": False, "slots": [{"days": [1], "start": "x", "end": "1:00"}]}
        errors = " | ".join(component_errors(mux))
        self.assertIn("primary service (number 99) is not a primary service", errors)
        self.assertIn("service 2 (Other): schedule time slot 1: start 'x' is not a time", errors)

    def test_primaries_can_be_scheduled_too(self):
        mux = _mux()
        mux["services"][1]["schedule"] = {"always_on": False, "slots": [weekend()]}
        self.assertEqual(component_errors(mux), [])

    def test_secondary_cannot_have_secondaries(self):
        mux = _mux()
        mux["services"][0]["primary"] = 2      # Radio 4 under Other, but Daily Service is under Radio 4
        self.assertIn("has secondary components of its own", " ".join(component_errors(mux)))


class EncoderConfigTests(unittest.TestCase):
    def test_scheduled_encoder_does_not_autostart(self):
        project = {"multiplexes": [_mux()]}
        for s in project["multiplexes"][0]["services"]:
            s["encoder"] = {"source_url": f"http://live/{s['number']}", "autostart": True}
        conf = audioenc_config.generate_supervisor_config(project)
        blocks = dict(re.findall(r"\[program:(\S+)\]\n(?:.*\n)*?autostart=(\w+)", conf))
        self.assertEqual(blocks, {"odcc-audioenc-radio1": "true", "odcc-audioenc-radio2": "true",
                                  "odcc-audioenc-radio3": "false"})

    def test_scheduled_encoder_command_is_the_plain_one(self):
        s = _mux()["services"][2]
        s["encoder"] = {"source_url": "http://live/stream"}
        self.assertTrue(audioenc_config.audioenc_command(s, 3).startswith("/usr/bin/odr-audioenc "))


class CapacityTests(unittest.TestCase):
    def test_on_air_off_air_and_peak(self):
        mux = _mux()
        cu = [service_cu(s) for s in mux["services"]]
        summary = get_capacity_summary(0, {"multiplexes": [mux]}, now=at(2, 9))   # Monday morning
        self.assertEqual(summary["used"], sum(cu))
        self.assertEqual(summary["on_air_cu"], cu[0] + cu[1])
        self.assertEqual(summary["off_air_cu"], cu[2])
        self.assertEqual(summary["peak_on_air_cu"], sum(cu))
        self.assertEqual(summary["peak_on_air_at"], "Sat 14:00")
        self.assertFalse(summary["peak_over_capacity"])
        self.assertEqual(summary["scheduled_services"], 1)

    def test_peak_counts_only_overlaps(self):
        a = dict(scheduled({"days": [0], "start": "10:00", "end": "12:00"}), bitrate=96, protection=3, name="A")
        b = dict(scheduled({"days": [0], "start": "12:00", "end": "14:00"}), bitrate=96, protection=3, name="B")
        c = dict(scheduled({"days": [0], "start": "11:00", "end": "13:00"}), bitrate=64, protection=3, name="C")
        peak, when, names = peak_on_air([a, b, c], at(0, 0))
        self.assertEqual(peak, service_cu(a) + service_cu(c))
        self.assertEqual(when, at(2, 11))
        self.assertEqual(sorted(names), ["A", "C"])


class FakeDabMux:
    """A telnet remote control that behaves like ODR-DabMux's (banner, "> " prompt,
    replies without a line ending)."""

    def __init__(self, inputs):
        self.inputs = dict(inputs)        # subchannel -> enabled
        self.commands = []
        self.server = socket.socket()
        self.server.bind(("127.0.0.1", 0))
        self.server.listen(5)
        self.port = self.server.getsockname()[1]
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self):
        while True:
            try:
                conn, _ = self.server.accept()
            except OSError:
                return
            with conn:
                conn.sendall(b"ODR-DabMux Remote Control CLI\nWrite 'help' for help.\n**********\n> ")
                buf = b""
                done = False
                while not done:
                    try:
                        chunk = conn.recv(1024)
                    except OSError:
                        break
                    if not chunk:
                        break
                    buf += chunk
                    while b"\n" in buf:
                        line, buf = buf.split(b"\n", 1)
                        cmd = line.decode().strip()
                        self.commands.append(cmd)
                        if cmd == "quit":
                            conn.sendall(b"Goodbye")
                            done = True
                            break
                        conn.sendall(self.reply(cmd.split(" ")).encode() + b"> ")

    def reply(self, parts):
        if parts[0] == "get" and len(parts) == 3:
            if parts[1] not in self.inputs:
                return f"Module name '{parts[1]}' unknown"
            return "true" if self.inputs[parts[1]] else "false"
        if parts[0] == "set" and len(parts) == 4:
            if parts[1] not in self.inputs:
                return f"Module name '{parts[1]}' unknown"
            if parts[3] not in ("0", "1"):
                return "Value not understood, specify 0 or 1."
            self.inputs[parts[1]] = parts[3] == "1"
            return "ok"
        return "Message not understood"

    def close(self):
        self.server.close()


class RemoteControlTests(unittest.TestCase):
    def setUp(self):
        self.mux = FakeDabMux({"sub_radio3": True})
        self.addCleanup(self.mux.close)

    def test_get_and_set_enable(self):
        with RemoteControl(self.mux.port) as rc:
            self.assertTrue(rc.input_enabled("sub_radio3"))
            rc.set_input_enabled("sub_radio3", False)
            self.assertFalse(rc.input_enabled("sub_radio3"))
        self.assertFalse(self.mux.inputs["sub_radio3"])
        self.assertIn("set sub_radio3 enable 0", self.mux.commands)

    def test_errors_are_raised(self):
        with RemoteControl(self.mux.port) as rc:
            with self.assertRaisesRegex(RemoteControlError, "unknown"):
                rc.set_input_enabled("sub_nope", True)
            with self.assertRaisesRegex(RemoteControlError, "unknown"):
                rc.input_enabled("sub_nope")


class SchedulerTests(unittest.TestCase):
    """The scheduler's decisions, with supervisorctl and the clock faked."""

    def setUp(self):
        self.dabmux = FakeDabMux({"sub_radio1": True, "sub_radio2": True, "sub_radio3": True})
        self.addCleanup(self.dabmux.close)
        mux = _mux()
        mux["ports"]["telnet"] = self.dabmux.port
        self.project = {"multiplexes": [mux]}
        self.programs = {f"odcc-audioenc-radio{n}": "RUNNING" for n in (1, 2, 3)}
        self.calls = []
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for p in (mock.patch.object(scheduler, "STATE", Path(tmp.name) / "state.json"),
                  mock.patch.object(scheduler, "LOG", Path(tmp.name) / "log.txt"),
                  mock.patch.object(scheduler, "supervisorctl", self.fake_supervisorctl)):
            p.start()
            self.addCleanup(p.stop)
        self.s = scheduler.Scheduler()
        self.s.project = self.project
        self.s.reload = lambda: None

    def fake_supervisorctl(self, *args):
        self.calls.append(args)
        if args[0] == "status":
            return "\n".join(f"{n} {st} pid 1" for n, st in self.programs.items())
        verb, name = args
        self.programs[name] = "RUNNING" if verb == "start" else "STOPPED"
        return f"{name}: {'started' if verb == 'start' else 'stopped'}"

    def tick(self, when):
        with mock.patch.object(scheduler, "datetime", mock.Mock(now=mock.Mock(return_value=when))):
            self.s.last_action.clear()
            self.s.tick()

    def test_off_air_disables_input_and_stops_encoder(self):
        self.tick(at(2, 9))     # Monday: Daily Service off air
        self.assertFalse(self.dabmux.inputs["sub_radio3"])
        self.assertEqual(self.programs["odcc-audioenc-radio3"], "STOPPED")
        # 24/7 services are left alone.
        self.assertTrue(self.dabmux.inputs["sub_radio1"])
        self.assertEqual(self.programs["odcc-audioenc-radio1"], "RUNNING")
        self.assertNotIn(("stop", "odcc-audioenc-radio1"), self.calls)

    def test_on_air_starts_encoder_and_enables_input(self):
        self.tick(at(2, 9))
        self.tick(at(7, 14, 1))  # the next Saturday, 14:01
        self.assertTrue(self.dabmux.inputs["sub_radio3"])
        self.assertEqual(self.programs["odcc-audioenc-radio3"], "RUNNING")

    def test_mux_restart_is_corrected(self):
        self.tick(at(2, 9))
        self.dabmux.inputs["sub_radio3"] = True      # ODR-DabMux restarted: inputs start enabled
        self.tick(at(2, 9, 1))
        self.assertFalse(self.dabmux.inputs["sub_radio3"])

    def test_back_to_24_7_restarts_what_the_scheduler_stopped(self):
        self.tick(at(2, 9))
        self.project["multiplexes"][0]["services"][2]["schedule"]["always_on"] = True
        self.tick(at(2, 9, 1))
        self.assertTrue(self.dabmux.inputs["sub_radio3"])
        self.assertEqual(self.programs["odcc-audioenc-radio3"], "RUNNING")
        self.assertEqual(self.s.stopped, set())

    def test_state_file(self):
        self.tick(at(2, 9))
        state = json.loads(scheduler.STATE.read_text())
        self.assertEqual(state["services"]["3"]["on_air"], False)
        self.assertEqual(state["services"]["3"]["input_enabled"], False)
        self.assertEqual(state["stopped_by_scheduler"], [3])

    def test_unreachable_mux_still_handles_encoders(self):
        self.project["multiplexes"][0]["ports"]["telnet"] = 1   # nothing listens there
        self.tick(at(2, 9))
        self.assertEqual(self.programs["odcc-audioenc-radio3"], "STOPPED")


if __name__ == "__main__":
    unittest.main()
