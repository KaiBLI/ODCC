"""Scheduled sub-channel resizing (ODR-DynamicDabMux): sizes over time, checks, dabmux.conf,
the encoder command, capacity and the scheduler driving the mux's reconfig_* commands."""
import importlib.util
import json
import shlex
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

from tests import core_alias  # noqa: F401

from core import audioenc_config  # noqa: E402
from core.capacity import get_capacity_summary  # noqa: E402
from core.dabmux import generate_dabmux  # noqa: E402
from core.ensembles import ensemble_errors  # noqa: E402
from core.reconfig import (  # noqa: E402
    ReconfigError, Size, apply_argument, audio_size, can_drop, hidden_at, normalize_reconfig, peak_allocated,
    reconfig_errors, size_at, size_cu, size_reason, stage_value, start_size,
)
from tests.test_secondary_components import FakeDabMux, _blocks  # noqa: E402

SCRIPT = Path(__file__).resolve().parent.parent / "app" / "scripts" / "odcc_scheduler.py"
_spec = importlib.util.spec_from_file_location("odcc_scheduler_reconfig", SCRIPT)
scheduler = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(scheduler)

MON = datetime(2027, 1, 4)          # a Monday


def at(day, hh, mm=0):
    return MON + timedelta(days=day, hours=hh, minutes=mm)


def night(bitrate=64, profile="UEP", protection=3, days=(0, 1, 2, 3, 4)):
    return {"days": list(days), "start": "22:00", "end": "06:00",
            "bitrate": bitrate, "protection_profile": profile, "protection": protection}


def mp2(number, bitrate=128, **kw):
    s = {"name": f"Radio {number}", "shortlabel": f"R{number}", "number": number,
         "service_id": hex(0xC000 + number), "bitrate": bitrate, "protection": 3,
         "protection_profile": "UEP", "broadcast_mode": "dab", "zmq_port": 9000 + number,
         "encoder": {"codec": "mp2", "bitrate": bitrate, "sample_rate": 48000, "channels": 2,
                     "stereo_mode": "joint", "source_url": f"http://example.invalid/{number}"}}
    s.update(kw)
    return s


def weekend_only():
    return {"always_on": False, "slots": [{"days": [5, 6], "start": "14:00", "end": "18:00"}]}


def _mux(enabled=True, services=None):
    return {"id": "test", "label": "Test", "ecc": "0xE1", "ports": {"telnet": 12721},
            "reconfig": {"enabled": enabled, "mode": "announce", "lead_cifs": 220},
            "services": services if services is not None else [
                mp2(1, reconfig={"slots": [night()]}),
                mp2(2, bitrate=192, schedule=weekend_only(),
                    reconfig={"off_air": True}),
            ]}


class SizeTests(unittest.TestCase):
    def test_slot_size_during_the_slot_only(self):
        s = mp2(1, reconfig={"slots": [night()]})
        self.assertEqual(size_at(s, at(0, 23)), Size(64, "UEP", 3))
        self.assertEqual(size_at(s, at(1, 5, 59)), Size(64, "UEP", 3))    # past midnight
        self.assertEqual(size_at(s, at(1, 6)), Size(128, "UEP", 3))
        self.assertEqual(size_at(s, at(5, 23)), Size(128, "UEP", 3))      # Saturday: no slot
        self.assertEqual(size_reason(s, at(0, 23)), "Mon-Fri 22:00-06:00")
        self.assertEqual(size_reason(s, at(1, 12)), "normal")

    def test_first_overlapping_slot_wins(self):
        s = mp2(1, reconfig={"slots": [night(96), night(64, days=range(7))]})
        self.assertEqual(size_at(s, at(0, 23)).bitrate, 96)
        self.assertEqual(size_at(s, at(5, 23)).bitrate, 64)

    def test_off_air_size_wins_over_slots(self):
        s = mp2(2, schedule=weekend_only(), reconfig={
            "slots": [night(64, days=range(7))],
            "off_air": True})
        self.assertEqual(size_at(s, at(0, 23)), Size(8, "EEP_A", 4))      # off air
        self.assertEqual(size_at(s, at(5, 15)), Size(128, "UEP", 3))      # on air, normal
        self.assertEqual(audio_size(s, at(0, 23)), Size(64, "UEP", 3))    # what the encoder uses
        self.assertEqual(start_size(s), Size(8, "EEP_A", 4))
        self.assertEqual(size_cu(start_size(s)), 4)
        self.assertEqual(size_reason(s, at(0, 23)), "off air")

    def test_off_air_size_is_the_same_for_dab_plus(self):
        s = mp2(2, schedule=weekend_only(), reconfig={"off_air": True}, broadcast_mode="dabplus",
                protection_profile="EEP_A", encoder={"codec": "aacplus", "bitrate": 96})
        self.assertEqual(size_at(s, at(0, 23)), Size(8, "EEP_A", 4))

    def test_off_air_service_with_no_on_air_hours(self):
        # Scheduled, but never on air (no slots, or its dates have ended): off air throughout.
        never = {"always_on": False, "slots": []}
        ended = {"always_on": False, "slots": [dict(weekend_only()["slots"][0], until="2026-12-01")]}
        for schedule in (never, ended):
            s = mp2(2, schedule=schedule, reconfig={"off_air": True})
            self.assertEqual(size_at(s, at(5, 15)), Size(8, "EEP_A", 4))
            self.assertEqual(peak_allocated([s], at(0, 12))[0], 4)
            self.assertEqual(reconfig_errors(_mux(services=[s]), now=at(0, 12)), [])

    def test_off_air_size_ignored_for_a_24_7_service(self):
        s = mp2(2, reconfig={"off_air": True})
        self.assertEqual(size_at(s, at(0, 3)), Size(128, "UEP", 3))
        self.assertEqual(start_size(s), Size(128, "UEP", 3))

    def test_stage_and_apply_values(self):
        self.assertEqual(stage_value("sub_radio1", Size(64, "UEP", 3)), "sub_radio1:64:UEP:3")
        self.assertEqual(apply_argument(_mux()), "announce:220")
        m = _mux()
        m["reconfig"]["mode"] = "splice"
        self.assertEqual(apply_argument(m), "splice")


class ValidationTests(unittest.TestCase):
    def test_slot_is_normalized(self):
        out = normalize_reconfig({"slots": [dict(night(), bitrate="64", protection="3", every_weeks="")]}, mp2(1))
        self.assertEqual(out["slots"][0]["bitrate"], 64)
        self.assertEqual(out["slots"][0]["every_weeks"], 1)

    def test_uep_pair_without_a_profile_is_refused(self):
        with self.assertRaisesRegex(ReconfigError, "bitrate slot 1: UEP has no profile"):
            normalize_reconfig({"slots": [night(56, protection=1)]}, mp2(1))

    def test_bitrate_mp2_has_not_is_refused(self):
        with self.assertRaisesRegex(ReconfigError, "MP2 at 48 kHz has no 72"):
            normalize_reconfig({"slots": [night(72, profile="EEP_A")]}, mp2(1))

    def test_bad_slot_time_names_the_slot(self):
        with self.assertRaisesRegex(ReconfigError, "bitrate slot 2: start"):
            normalize_reconfig({"slots": [night(), dict(night(), start="25:99")]}, mp2(1))

    def test_old_chosen_off_air_size_becomes_the_fixed_one(self):
        old = {"off_air": {"bitrate": 32, "protection_profile": "UEP", "protection": 5}}
        self.assertEqual(normalize_reconfig(old, mp2(2)), {"slots": [], "off_air": True})
        s = mp2(2, schedule=weekend_only(), reconfig=old)
        self.assertEqual(size_at(s, at(0, 23)), Size(8, "EEP_A", 4))

    def test_peak_over_864_is_an_error(self):
        # Four 384 kbps UEP 3 slots (280 CU each) at once.
        services = [mp2(n, reconfig={"slots": [night(384)]}) for n in range(1, 5)]
        errors = reconfig_errors(_mux(services=services), now=at(0, 12))
        self.assertEqual(len(errors), 1)
        self.assertIn("need 1120 CU at once (today 22:00)", errors[0])

    def test_no_capacity_check_while_switched_off(self):
        services = [mp2(n, reconfig={"slots": [night(384)]}) for n in range(1, 5)]
        self.assertEqual(reconfig_errors(_mux(enabled=False, services=services), now=at(0, 12)), [])

    def test_invalid_slots_are_reported_even_while_switched_off(self):
        services = [mp2(1, reconfig={"slots": [night(56, protection=1)]})]
        self.assertTrue(reconfig_errors(_mux(enabled=False, services=services)))

    def test_ensemble_errors_include_reconfig(self):
        m = _mux()
        m["reconfig"]["lead_cifs"] = 500
        self.assertTrue(any("announce lead must be 1 to 230" in e for e in ensemble_errors({"multiplexes": [m]})))


class HiddenServiceTests(unittest.TestCase):
    def _mux(self, *services):
        return _mux(services=list(services))

    def test_scheduled_primary_is_hidden_off_air_only(self):
        s = mp2(2, schedule=weekend_only(), reconfig={"off_air": True})
        m = self._mux(s)
        self.assertTrue(hidden_at(m, s, at(0, 12)))
        self.assertFalse(hidden_at(m, s, at(5, 15)))

    def test_not_without_drop_while_off_air(self):
        s = mp2(2, schedule=weekend_only())
        self.assertFalse(hidden_at(self._mux(s), s, at(0, 12)))

    def test_24_7_service_is_never_hidden(self):
        s = mp2(1, reconfig={"off_air": True})
        self.assertFalse(hidden_at(self._mux(s), s, at(0, 12)))

    def test_not_without_runtime_reconfiguration(self):
        s = mp2(2, schedule=weekend_only(), reconfig={"off_air": True})
        self.assertFalse(hidden_at(_mux(enabled=False, services=[s]), s, at(0, 12)))

    def test_primary_with_secondaries_is_never_dropped(self):
        p = mp2(1, schedule=weekend_only(), reconfig={"off_air": True})
        c = mp2(2, primary=1, schedule=weekend_only())
        m = self._mux(p, c)
        self.assertFalse(can_drop(m, p))
        self.assertFalse(hidden_at(m, p, at(0, 12)))            # both off air: still listed

    def test_secondary_component_is_dropped_on_its_own(self):
        p = mp2(1)                                              # 24/7
        c = mp2(2, primary=1, schedule=weekend_only(), reconfig={"off_air": True})
        m = self._mux(p, c)
        self.assertTrue(can_drop(m, c))
        self.assertTrue(hidden_at(m, c, at(0, 12)))
        self.assertFalse(hidden_at(m, c, at(5, 15)))
        self.assertFalse(hidden_at(m, p, at(0, 12)))


class CapacityTests(unittest.TestCase):
    def test_peak_follows_the_schedules(self):
        # Radio 1: 96 CU (128 UEP 3), 48 CU at night. Radio 2: 140 CU on air at weekends, 4 CU off air.
        peak, when, sizes = peak_allocated(_mux()["services"], at(0, 12))
        self.assertEqual(peak, 96 + 140)
        self.assertEqual(when, at(5, 14))
        self.assertEqual(sizes, {"Radio 1": 96, "Radio 2": 140})

    def test_summary(self):
        summary = get_capacity_summary(0, {"multiplexes": [_mux()]}, now=at(0, 23))
        self.assertEqual(summary["used"], 96 + 4)                 # start sizes
        self.assertEqual(summary["reconfig"]["now_cu"], 48 + 4)
        self.assertEqual(summary["reconfig"]["peak_cu"], 96 + 140)
        self.assertFalse(summary["over_capacity"])
        self.assertIsNone(get_capacity_summary(0, {"multiplexes": [_mux(enabled=False)]})["reconfig"])

    def test_on_air_figures_count_bitrate_slots(self):
        # Radio 1 drops to 64 kbps (48 CU) at weekends while Radio 2 (140 CU) is on air.
        weekend = night(days=(5, 6))
        weekend.update(start="12:00", end="20:00")
        services = [mp2(1, reconfig={"slots": [weekend]}),
                    mp2(2, bitrate=192, schedule=weekend_only(), reconfig={"off_air": True})]
        summary = get_capacity_summary(0, {"multiplexes": [_mux(services=services)]}, now=at(0, 12))
        self.assertEqual(summary["peak_on_air_cu"], 48 + 140)    # not 96 + 140
        self.assertEqual(summary["peak_on_air_at"], "Sat 14:00")
        self.assertEqual(summary["peak_on_air_services"], ["Radio 1", "Radio 2"])
        # During the slot, on air now is the slot's size; the off-air service's 4 CU are off air.
        sat = get_capacity_summary(0, {"multiplexes": [_mux(services=services)]}, now=at(5, 13))
        self.assertEqual((sat["on_air_cu"], sat["off_air_cu"]), (48, 4))

    def test_a_slot_that_grows_raises_the_peak(self):
        services = [mp2(1, reconfig={"slots": [night(bitrate=192)]})]     # 140 CU at night
        summary = get_capacity_summary(0, {"multiplexes": [_mux(services=services)]}, now=at(0, 12))
        self.assertEqual((summary["peak_on_air_cu"], summary["peak_on_air_at"]), (140, "today 22:00"))

    def test_without_reconfiguration_slots_are_not_counted(self):
        services = [mp2(1, reconfig={"slots": [night()]})]
        summary = get_capacity_summary(0, {"multiplexes": [_mux(enabled=False, services=services)]},
                                       now=at(0, 23))
        self.assertEqual((summary["on_air_cu"], summary["peak_on_air_cu"]), (96, 96))


class DabmuxConfTests(unittest.TestCase):
    def test_start_sizes_and_fig_0_7(self):
        conf = generate_dabmux(_mux())
        subs = _blocks(conf, "subchannels", "sub_")
        self.assertEqual(subs["sub_radio1"]["bitrate"], "128")
        self.assertEqual((subs["sub_radio2"]["bitrate"], subs["sub_radio2"]["protection-profile"],
                          subs["sub_radio2"]["protection"]), ("8", "EEP_A", "4"))
        self.assertIn("    reconfig-counter 0\n", conf)

    def test_stock_mux_gets_the_normal_sizes(self):
        conf = generate_dabmux(_mux(enabled=False))
        self.assertEqual(_blocks(conf, "subchannels", "sub_")["sub_radio2"]["bitrate"], "192")
        self.assertNotIn("reconfig-counter", conf)


class EncoderCommandTests(unittest.TestCase):
    def _command(self, mux):
        conf = audioenc_config.generate_supervisor_config({"multiplexes": [mux]})
        return {line.split("radio")[1].rstrip("]"): None for line in conf.splitlines()
                if line.startswith("[program:")}, conf

    def test_slot_service_reads_its_bitrate_file(self):
        _, conf = self._command(_mux())
        line = next(l for l in conf.splitlines() if l.startswith("command=") and "/1 " in l)
        args = shlex.split(line[len("command="):])
        self.assertEqual(args[:2], ["/bin/sh", "-c"])
        self.assertIn('-b "$(cat /home/odr/opendab-control-center/run/encoder-bitrate/radio1 '
                      '2>/dev/null || echo 128)"', args[2])
        # Radio 2 only has an off-air size: its encoder only runs on air, at its normal bitrate.
        line2 = next(l for l in conf.splitlines() if l.startswith("command=") and "/2 " in l)
        self.assertTrue(line2.startswith("command=/usr/bin/odr-audioenc"))

    def test_plain_command_while_switched_off(self):
        _, conf = self._command(_mux(enabled=False))
        self.assertNotIn("encoder-bitrate", conf)

    def test_with_stream_key_too(self):
        mux = _mux()
        mux["services"][0]["encoder"]["stream_key"] = True
        _, conf = self._command(mux)
        line = next(l for l in conf.splitlines() if l.startswith("command=") and "radio1" in l
                    and "odcc_streamkey" in l)
        inner = shlex.split(line[len("command="):])[2]
        self.assertIn('"$(/bin/bash /home/odr/opendab-control-center/tools/odcc_streamkey.sh -u', inner)
        self.assertIn("encoder-bitrate/radio1 2>/dev/null || echo 128)", inner)
        self.assertTrue(inner.startswith("exec /usr/bin/odr-audioenc -v "))


class FakeDynamicDabMux(FakeDabMux):
    """FakeDabMux plus ODR-DynamicDabMux's mux reconfig_* parameters. A pending
    reconfiguration switches on the next reconfig_state read once `switch` is True."""

    def __init__(self, inputs, sizes, services=()):
        super().__init__(inputs)
        self.sizes = dict(sizes)        # subchannel -> "bitrate:profile:level"
        self.hidden = {s: False for s in services}     # srv_radioN -> hidden (starts listed)
        self.staged = {}
        self.pending = None
        self.applied = []
        self.last = "none"
        self.switch = True
        self.refuse_stage = None

    def reply(self, parts):
        if len(parts) >= 3 and parts[1] in self.hidden:
            if parts[2] != "hidden":
                return "Message not understood"
            if parts[0] == "get":
                return "1" if self.hidden[parts[1]] else "0"
            if parts[0] == "set" and len(parts) == 4 and parts[3] in ("0", "1"):
                self.hidden[parts[1]] = parts[3] == "1"
                return "ok"
            return "Invalid value for hidden, use 1 or 0"
        if len(parts) < 3 or parts[1] != "mux":
            return super().reply(parts)
        param = parts[2]
        if parts[0] == "get" and param == "reconfig_state":
            if self.pending and self.switch:
                self.sizes.update(self.pending)
                self.last = "switched at frame 100 (CIF count 100): " + " ".join(
                    f"{k}:{v}" for k, v in self.pending.items())
                self.pending = None
            head = f"announce switch_frame=100 in=50 CIFs" if self.pending else f"idle staged={len(self.staged)}"
            return f"{head}; last: {self.last}"
        if parts[0] != "set" or len(parts) != 4:
            return "Message not understood"
        if param == "reconfig_clear":
            if self.pending:
                return "A reconfiguration is already pending"
            self.staged.clear()
            return "ok"
        if param == "reconfig_stage":
            if self.refuse_stage:
                return self.refuse_stage
            sub, rest = parts[3].split(":", 1)
            if sub not in self.inputs:
                return f"No subchannel '{sub}'"
            self.staged[sub] = rest
            return "ok"
        if param == "reconfig_apply":
            if not self.staged:
                return "Nothing staged"
            self.pending, self.staged = dict(self.staged), {}
            self.applied.append((parts[3], dict(self.pending)))
            return "ok"
        return "Message not understood"


class SchedulerTests(unittest.TestCase):
    def setUp(self):
        self.dabmux = FakeDynamicDabMux(
            {"sub_radio1": True, "sub_radio2": True},
            {"sub_radio1": "128:UEP:3", "sub_radio2": "8:EEP_A:4"},
            services=("srv_radio1", "srv_radio2"))
        self.addCleanup(self.dabmux.close)
        mux = _mux()
        mux["ports"]["telnet"] = self.dabmux.port
        self.project = {"multiplexes": [mux]}
        self.programs = {"odr-dabmux-test": "RUNNING", "odcc-audioenc-radio1": "RUNNING",
                         "odcc-audioenc-radio2": "STOPPED"}
        self.pid = 100
        self.calls = []
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        for p in (mock.patch.object(scheduler, "STATE", self.tmp / "state.json"),
                  mock.patch.object(scheduler, "LOG", self.tmp / "log.txt"),
                  mock.patch.object(scheduler, "bitrate_file", lambda n: self.tmp / f"radio{n}"),
                  mock.patch.object(scheduler, "supervisorctl", self.fake_supervisorctl)):
            p.start()
            self.addCleanup(p.stop)
        self.s = scheduler.Scheduler()
        self.s.project = self.project
        self.s.reload = lambda: None

    def fake_supervisorctl(self, *args):
        self.calls.append(args)
        if args[0] == "status":
            return "\n".join(f"{n} {st}" + (f" pid {self.pid if n.startswith('odr-dabmux') else 1}, uptime 0:01:00"
                                            if st == "RUNNING" else "")
                             for n, st in self.programs.items())
        verb, name = args
        self.programs[name] = "STOPPED" if verb == "stop" else "RUNNING"
        return f"{name}: {verb}ed"

    def tick(self, when):
        with mock.patch.object(scheduler, "datetime", mock.Mock(now=mock.Mock(return_value=when))):
            self.s.last_action.clear()
            self.s.tick()

    def test_nothing_to_do_at_the_start_sizes(self):
        self.tick(at(0, 12))
        self.assertEqual(self.dabmux.applied, [])
        self.assertEqual((self.tmp / "radio1").read_text().strip(), "128")
        self.assertNotIn(("restart", "odcc-audioenc-radio1"), self.calls)

    def test_slot_resizes_then_restarts_the_encoder(self):
        self.dabmux.switch = False
        self.tick(at(0, 22, 1))
        self.assertEqual(self.dabmux.applied, [("announce:220", {"sub_radio1": "64:UEP:3"})])
        self.assertEqual((self.tmp / "radio1").read_text().strip(), "64")
        self.assertTrue(self.s.reconfig.busy())
        self.assertNotIn(("restart", "odcc-audioenc-radio1"), self.calls)   # not before the switch
        self.dabmux.switch = True
        self.tick(at(0, 22, 1))
        self.assertFalse(self.s.reconfig.busy())
        self.assertIn(("restart", "odcc-audioenc-radio1"), self.calls)
        self.tick(at(0, 22, 2))
        self.assertEqual(len(self.dabmux.applied), 1)                        # done: nothing more
        self.assertEqual(self.calls.count(("restart", "odcc-audioenc-radio1")), 1)

    def test_off_air_service_grows_and_starts(self):
        self.tick(at(5, 14, 1))      # Saturday: Radio 2 goes on air
        self.assertEqual(self.dabmux.applied, [("announce:220", {"sub_radio2": "192:UEP:3"})])
        self.assertEqual(self.programs["odcc-audioenc-radio2"], "RUNNING")
        self.assertNotIn(("restart", "odcc-audioenc-radio2"), self.calls)   # started, not restarted
        self.tick(at(5, 18, 1))      # off air again: shrinks
        self.assertEqual(self.dabmux.applied[-1], ("announce:220", {"sub_radio2": "8:EEP_A:4"}))
        self.assertEqual(self.programs["odcc-audioenc-radio2"], "STOPPED")

    def test_mux_restart_resizes_again(self):
        self.tick(at(0, 22, 1))
        self.tick(at(0, 22, 2))
        self.assertEqual(self.dabmux.sizes["sub_radio1"], "64:UEP:3")
        self.dabmux.sizes["sub_radio1"] = "128:UEP:3"                  # restarted at the start sizes
        self.pid = 101
        self.tick(at(0, 22, 5))
        self.tick(at(0, 22, 6))
        self.assertEqual(len(self.dabmux.applied), 2)
        self.assertEqual(self.dabmux.sizes["sub_radio1"], "64:UEP:3")
        self.assertEqual(self.calls.count(("restart", "odcc-audioenc-radio1")), 1)   # bitrate unchanged

    def test_refused_stage_is_retried_later(self):
        self.dabmux.refuse_stage = "Does not fit: 900 CU > 864 CU"
        self.tick(at(0, 22, 1))
        self.assertEqual(self.dabmux.applied, [])
        self.assertFalse(self.s.reconfig.busy())
        self.assertIn("Does not fit", (self.tmp / "log.txt").read_text())
        self.dabmux.refuse_stage = None
        self.tick(at(0, 22, 2))
        self.assertEqual(self.dabmux.applied, [])                       # still waiting out the retry
        self.s.reconfig.retry_at.clear()
        self.tick(at(0, 22, 3))
        self.assertEqual(len(self.dabmux.applied), 1)

    def test_off_air_service_is_dropped_from_the_service_list(self):
        self.tick(at(0, 12))         # Monday: Radio 2 off air; Radio 1 is 24/7
        self.assertEqual(self.dabmux.hidden, {"srv_radio1": False, "srv_radio2": True})
        self.assertFalse(self.dabmux.inputs["sub_radio2"])
        state = json.loads(scheduler.STATE.read_text())
        self.assertTrue(state["services"]["2"]["hidden"])
        self.assertFalse(state["services"]["1"]["hidden"])
        # Hidden before the input is disabled.
        cmds = self.dabmux.commands
        self.assertLess(cmds.index("set srv_radio2 hidden 1"), cmds.index("set sub_radio2 enable 0"))
        self.assertIn("dropped from the service list", (self.tmp / "log.txt").read_text())

    def test_back_in_the_service_list_on_air(self):
        self.tick(at(0, 12))
        self.dabmux.commands.clear()
        self.tick(at(5, 14, 1))      # Saturday: on air
        self.assertEqual(self.dabmux.hidden["srv_radio2"], False)
        cmds = self.dabmux.commands
        self.assertLess(cmds.index("set sub_radio2 enable 1"), cmds.index("set srv_radio2 hidden 0"))

    def test_hidden_again_after_a_mux_restart(self):
        self.tick(at(0, 12))
        self.dabmux.hidden["srv_radio2"] = False      # restarted: every service listed
        self.tick(at(0, 12, 1))
        self.assertTrue(self.dabmux.hidden["srv_radio2"])

    def test_old_mux_build_without_hidden_is_logged_once(self):
        self.dabmux.hidden.pop("srv_radio2")
        self.tick(at(0, 12))
        self.tick(at(0, 12, 1))
        log = (self.tmp / "log.txt").read_text()
        self.assertEqual(log.count("cannot hide srv_radio2"), 1)
        self.assertFalse(self.dabmux.inputs["sub_radio2"])           # the rest still works

    def test_secondary_component_is_hidden_with_its_comp_block(self):
        services = self.project["multiplexes"][0]["services"]
        services[1]["primary"] = 1                       # Radio 2 becomes a component of Radio 1
        self.dabmux.hidden["comp_radio2"] = False
        self.tick(at(0, 12))
        self.assertTrue(self.dabmux.hidden["comp_radio2"])
        self.assertFalse(self.dabmux.hidden["srv_radio1"])
        self.assertFalse(self.dabmux.hidden["srv_radio2"])                 # never touched
        self.assertNotIn("set srv_radio2 hidden 1", self.dabmux.commands)
        self.tick(at(5, 14, 1))
        self.assertFalse(self.dabmux.hidden["comp_radio2"])

    def test_service_without_drop_stays_listed(self):
        self.project["multiplexes"][0]["services"][1].pop("reconfig")
        self.tick(at(0, 12))
        self.assertFalse(self.dabmux.hidden["srv_radio2"])
        self.assertFalse(self.dabmux.inputs["sub_radio2"])           # still off air: silence

    def test_stock_mux_is_left_alone(self):
        self.project["multiplexes"][0]["reconfig"]["enabled"] = False
        self.tick(at(0, 22, 1))
        self.assertFalse(any("reconfig" in c or "hidden" in c for c in self.dabmux.commands))
        self.assertFalse((self.tmp / "radio1").exists())

    def test_state_survives_a_scheduler_restart(self):
        self.dabmux.switch = False
        self.tick(at(0, 22, 1))
        state = json.loads(scheduler.STATE.read_text())
        self.assertEqual(state["reconfig"]["test"]["pending"]["target"], {"sub_radio1": [64, "UEP", 3]})
        self.assertEqual(state["services"]["1"]["subchannel"]["target"], "64 kbps UEP 3")
        self.s = scheduler.Scheduler()
        self.s.project = self.project
        self.s.reload = lambda: None
        self.dabmux.switch = True
        self.tick(at(0, 22, 2))
        self.assertEqual(len(self.dabmux.applied), 1)                   # not applied twice
        self.assertIn(("restart", "odcc-audioenc-radio1"), self.calls)


if __name__ == "__main__":
    unittest.main()
