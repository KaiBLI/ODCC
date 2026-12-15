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
    ReconfigError, Size, apply_argument, audio_size, can_drop, dropped_at, normalize_reconfig, peak_allocated,
    reconfig_errors, size_at, size_cu, size_reason, stage_value, start_size, starts_dropped,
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


def m1(s):
    """An ensemble with runtime reconfiguration holding just this service."""
    return _mux(services=[s])


class SizeTests(unittest.TestCase):
    def test_slot_size_during_the_slot_only(self):
        s = mp2(1, reconfig={"slots": [night()]})
        m = m1(s)
        self.assertEqual(size_at(m, s, at(0, 23)), Size(64, "UEP", 3))
        self.assertEqual(size_at(m, s, at(1, 5, 59)), Size(64, "UEP", 3))    # past midnight
        self.assertEqual(size_at(m, s, at(1, 6)), Size(128, "UEP", 3))
        self.assertEqual(size_at(m, s, at(5, 23)), Size(128, "UEP", 3))      # Saturday: no slot
        self.assertEqual(size_reason(m, s, at(0, 23)), "Mon-Fri 22:00-06:00")
        self.assertEqual(size_reason(m, s, at(1, 12)), "normal")

    def test_first_overlapping_slot_wins(self):
        s = mp2(1, reconfig={"slots": [night(96), night(64, days=range(7))]})
        self.assertEqual(size_at(m1(s), s, at(0, 23)).bitrate, 96)
        self.assertEqual(size_at(m1(s), s, at(5, 23)).bitrate, 64)

    def test_dropped_while_off_air_takes_no_cu(self):
        s = mp2(2, schedule=weekend_only(), reconfig={
            "slots": [night(64, days=range(7))],
            "off_air": True})
        m = m1(s)
        self.assertIsNone(size_at(m, s, at(0, 23)))                          # off air: dropped
        self.assertEqual(size_cu(size_at(m, s, at(0, 23))), 0)
        self.assertEqual(size_at(m, s, at(5, 15)), Size(128, "UEP", 3))      # on air, normal
        self.assertEqual(audio_size(s, at(0, 23)), Size(64, "UEP", 3))       # what the encoder uses
        self.assertEqual(size_reason(m, s, at(0, 23)), "dropped while off air")
        # It starts dropped, at its normal size for when it is restored.
        self.assertTrue(starts_dropped(m, s))
        self.assertEqual(start_size(m, s), Size(128, "UEP", 3))

    def test_service_with_no_on_air_hours_stays_dropped(self):
        # Scheduled, but never on air (no slots, or its dates have ended): dropped throughout.
        never = {"always_on": False, "slots": []}
        ended = {"always_on": False, "slots": [dict(weekend_only()["slots"][0], until="2026-12-01")]}
        for schedule in (never, ended):
            s = mp2(2, schedule=schedule, reconfig={"off_air": True})
            self.assertIsNone(size_at(m1(s), s, at(5, 15)))
            self.assertEqual(peak_allocated(m1(s), at(0, 12))[0], 0)
            self.assertEqual(reconfig_errors(m1(s), now=at(0, 12)), [])

    def test_a_24_7_service_is_never_dropped(self):
        s = mp2(2, reconfig={"off_air": True})
        self.assertEqual(size_at(m1(s), s, at(0, 3)), Size(128, "UEP", 3))
        self.assertFalse(starts_dropped(m1(s), s))

    def test_nothing_is_dropped_without_runtime_reconfiguration(self):
        s = mp2(2, schedule=weekend_only(), reconfig={"off_air": True})
        m = _mux(enabled=False, services=[s])
        self.assertFalse(starts_dropped(m, s))
        self.assertEqual(size_at(m, s, at(0, 23)), Size(128, "UEP", 3))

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

    def test_old_chosen_off_air_size_now_means_dropped(self):
        old = {"off_air": {"bitrate": 32, "protection_profile": "UEP", "protection": 5}}
        self.assertEqual(normalize_reconfig(old, mp2(2)), {"slots": [], "off_air": True})
        s = mp2(2, schedule=weekend_only(), reconfig=old)
        self.assertIsNone(size_at(m1(s), s, at(0, 23)))

    def test_peak_over_864_is_an_error(self):
        # Four 384 kbps UEP 3 slots (280 CU each) at once.
        services = [mp2(n, reconfig={"slots": [night(384)]}) for n in range(1, 5)]
        errors = reconfig_errors(_mux(services=services), now=at(0, 12))
        self.assertEqual(len(errors), 1)
        self.assertIn("the services on air need 1120 CU at once (today 22:00)", errors[0])

    def test_overbooked_but_never_on_air_at_once_is_fine(self):
        # Three 384 kbps UEP 3 services (280 CU each) and a 24/7 one (96 CU): 936 CU in all, but the
        # weekday and weekend ones are never on air together.
        weekdays = {"always_on": False, "slots": [{"days": [0, 1, 2, 3, 4], "start": "00:00", "end": "23:59"}]}
        services = [mp2(1),
                    mp2(2, bitrate=384, schedule=weekdays, reconfig={"off_air": True}),
                    mp2(3, bitrate=384, schedule=weekend_only(), reconfig={"off_air": True}),
                    mp2(4, bitrate=384, schedule=weekend_only(), reconfig={"off_air": True})]
        m = _mux(services=services)
        self.assertEqual(reconfig_errors(m, now=at(0, 12)), [])
        self.assertEqual(peak_allocated(m, at(0, 12))[0], 96 + 280 + 280)

    def test_start_over_864_is_an_error(self):
        services = [mp2(n, bitrate=384) for n in range(1, 5)]       # 24/7: all start in the mux
        services[0]["reconfig"] = {"slots": [night()]}
        errors = reconfig_errors(_mux(services=services), now=at(0, 12))
        self.assertTrue(any("start in the ensemble" in e and "1120 CU" in e for e in errors))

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


class DroppedServiceTests(unittest.TestCase):
    def _mux(self, *services):
        return _mux(services=list(services))

    def test_scheduled_primary_is_dropped_off_air_only(self):
        s = mp2(2, schedule=weekend_only(), reconfig={"off_air": True})
        m = self._mux(s)
        self.assertTrue(dropped_at(m, s, at(0, 12)))
        self.assertFalse(dropped_at(m, s, at(5, 15)))

    def test_not_without_drop_while_off_air(self):
        s = mp2(2, schedule=weekend_only())
        self.assertFalse(dropped_at(self._mux(s), s, at(0, 12)))

    def test_24_7_service_is_never_dropped(self):
        s = mp2(1, reconfig={"off_air": True})
        self.assertFalse(dropped_at(self._mux(s), s, at(0, 12)))

    def test_not_without_runtime_reconfiguration(self):
        s = mp2(2, schedule=weekend_only(), reconfig={"off_air": True})
        self.assertFalse(dropped_at(_mux(enabled=False, services=[s]), s, at(0, 12)))

    def test_primary_with_secondaries_is_never_dropped(self):
        p = mp2(1, schedule=weekend_only(), reconfig={"off_air": True})
        c = mp2(2, primary=1, schedule=weekend_only())
        m = self._mux(p, c)
        self.assertFalse(can_drop(m, p))
        self.assertFalse(dropped_at(m, p, at(0, 12)))           # both off air: still in
        self.assertFalse(starts_dropped(m, p))                   # the mux would refuse to start
        self.assertEqual(size_at(m, p, at(0, 12)), Size(128, "UEP", 3))

    def test_secondary_component_is_dropped_on_its_own(self):
        p = mp2(1)                                              # 24/7
        c = mp2(2, primary=1, schedule=weekend_only(), reconfig={"off_air": True})
        m = self._mux(p, c)
        self.assertTrue(can_drop(m, c))
        self.assertTrue(dropped_at(m, c, at(0, 12)))
        self.assertFalse(dropped_at(m, c, at(5, 15)))
        self.assertFalse(dropped_at(m, p, at(0, 12)))


class CapacityTests(unittest.TestCase):
    def test_peak_follows_the_schedules(self):
        # Radio 1: 96 CU (128 UEP 3), 48 CU at night. Radio 2: 140 CU on air at weekends, dropped off air.
        peak, when, sizes = peak_allocated(_mux(), at(0, 12))
        self.assertEqual(peak, 96 + 140)
        self.assertEqual(when, at(5, 14))
        self.assertEqual(sizes, {"Radio 1": 96, "Radio 2": 140})

    def test_summary(self):
        summary = get_capacity_summary(0, {"multiplexes": [_mux()]}, now=at(0, 23))
        self.assertEqual(summary["used"], 96)                     # Radio 2 starts dropped
        self.assertEqual(summary["reconfig"]["now_cu"], 48)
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
        # During the slot, on air now is the slot's size; the off-air service is dropped: 0 CU.
        sat = get_capacity_summary(0, {"multiplexes": [_mux(services=services)]}, now=at(5, 13))
        self.assertEqual((sat["on_air_cu"], sat["off_air_cu"]), (48, 0))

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
        # Radio 2 starts dropped, at its normal size for when it is restored.
        self.assertEqual(subs["sub_radio2"]["bitrate"], "192")
        srv = _blocks(conf, "services", "srv_")
        self.assertEqual(srv["srv_radio2"].get("dropped"), "true")
        self.assertNotIn("dropped", srv["srv_radio1"])
        self.assertIn("    reconfig-counter 0\n", conf)

    def test_secondary_component_starts_dropped_in_its_comp_block(self):
        m = _mux(services=[mp2(1), mp2(2, primary=1, schedule=weekend_only(), reconfig={"off_air": True})])
        conf = generate_dabmux(m)
        self.assertEqual(_blocks(conf, "components", "comp_")["comp_radio2"].get("dropped"), "true")
        self.assertNotIn("dropped", _blocks(conf, "components", "comp_")["comp_radio1"])
        self.assertNotIn("dropped", conf.split("subchannels {")[0])          # the service plays on

    def test_stock_mux_gets_the_normal_sizes(self):
        conf = generate_dabmux(_mux(enabled=False))
        self.assertEqual(_blocks(conf, "subchannels", "sub_")["sub_radio2"]["bitrate"], "192")
        self.assertNotIn("reconfig-counter", conf)
        self.assertNotIn("dropped", conf)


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
        # Radio 2 has no bitrate slots but follows its sub-channel's size in the mux too.
        line2 = next(l for l in conf.splitlines() if l.startswith("command=") and "/2 " in l)
        self.assertIn("encoder-bitrate/radio2 2>/dev/null || echo 192)", line2)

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
    """FakeDabMux plus ODR-DynamicDabMux's mux reconfig_* parameters and `dropped` (4779af2).
    A pending reconfiguration switches on the next reconfig_state read once `switch` is True.
    A drop or restore applies at once, unless refused."""

    def __init__(self, inputs, sizes, dropped=None):
        super().__init__(inputs)
        self.sizes = dict(sizes)        # subchannel -> "bitrate:profile:level"
        self.dropped = dict(dropped or {})     # srv_/comp_ module -> dropped
        self.staged = {}
        self.pending = None
        self.applied = []
        self.last = "none"
        self.switch = True
        self.refuse_stage = None
        self.refuse_restore = None

    def reply(self, parts):
        if len(parts) >= 3 and parts[2] == "dropped":
            if parts[1] not in self.dropped:
                return f"Parameter 'dropped' is not exported by controllable {parts[1]}"
            if parts[0] == "get":
                return "1" if self.dropped[parts[1]] else "0"
            if parts[0] == "set" and len(parts) == 4 and parts[3] in ("0", "1"):
                want = parts[3] == "1"
                if want == self.dropped[parts[1]]:
                    return "ok"                       # a repeat always succeeds
                if self.pending:
                    return "An announced reconfiguration is pending: retry after its switch"
                if not want and self.refuse_restore:
                    return self.refuse_restore
                self.dropped[parts[1]] = want
                return "ok"
            return "Invalid value for dropped, use 1 or 0"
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
    """Radio 1: 24/7, 64 kbps on weeknights. Radio 2: on air Sat/Sun 14:00-18:00, dropped off air."""

    def setUp(self):
        # As the mux starts: Radio 2 dropped (dabmux.conf), every input enabled.
        self.dabmux = FakeDynamicDabMux(
            {"sub_radio1": True, "sub_radio2": True},
            {"sub_radio1": "128:UEP:3", "sub_radio2": "192:UEP:3"},
            dropped={"srv_radio1": False, "srv_radio2": True})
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
                  mock.patch.object(scheduler, "supervisorctl", self.fake_supervisorctl),
                  mock.patch.object(scheduler, "RESTORE_WAIT", 0.0)):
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

    def log(self):
        return (self.tmp / "log.txt").read_text()

    def test_nothing_to_do_at_the_start_sizes(self):
        self.tick(at(0, 12))
        self.assertEqual(self.dabmux.applied, [])
        self.assertEqual((self.tmp / "radio1").read_text().strip(), "128")
        self.assertNotIn(("restart", "odcc-audioenc-radio1"), self.calls)
        self.assertTrue(self.dabmux.dropped["srv_radio2"])
        self.assertNotIn("set srv_radio2 dropped 1", self.dabmux.commands)   # already dropped

    def test_slot_resizes_then_restarts_the_encoder(self):
        self.dabmux.switch = False
        self.tick(at(0, 22, 1))
        self.assertEqual(self.dabmux.applied, [("announce:220", {"sub_radio1": "64:UEP:3"})])
        # Until the switch the mux carries 128: an encoder starting now must start at 128.
        self.assertEqual((self.tmp / "radio1").read_text().strip(), "128")
        self.assertTrue(self.s.reconfig.busy())
        self.assertNotIn(("restart", "odcc-audioenc-radio1"), self.calls)   # not before the switch
        self.dabmux.switch = True
        self.tick(at(0, 22, 1))
        self.assertFalse(self.s.reconfig.busy())
        self.assertEqual((self.tmp / "radio1").read_text().strip(), "64")
        self.assertIn(("restart", "odcc-audioenc-radio1"), self.calls)
        self.tick(at(0, 22, 2))
        self.assertEqual(len(self.dabmux.applied), 1)                        # done: nothing more
        self.assertEqual(self.calls.count(("restart", "odcc-audioenc-radio1")), 1)

    def test_encoder_at_the_wrong_bitrate_is_restarted(self):
        # The incident: the mux carries 128 kbps but the encoder runs at 64 (it restarted itself
        # while its bitrate file said 64, say). Nothing changes size, yet it must be put right.
        with mock.patch.object(scheduler, "encoder_bitrate", lambda pid: 64):
            self.tick(at(0, 12))
            self.assertIn(("restart", "odcc-audioenc-radio1"), self.calls)
            self.assertIn("encoder at 64 kbps, sub-channel at 128 kbps", self.log())
            self.calls.clear()
            self.tick(at(0, 12, 1))        # not again straight away while it restarts
            self.assertNotIn(("restart", "odcc-audioenc-radio1"), self.calls)

    def test_encoder_at_the_right_bitrate_is_left_alone(self):
        with mock.patch.object(scheduler, "encoder_bitrate", lambda pid: 128):
            self.tick(at(0, 12))
            self.assertNotIn(("restart", "odcc-audioenc-radio1"), self.calls)

    def test_encoder_waits_for_its_restart_until_the_switch(self):
        self.dabmux.switch = False
        with mock.patch.object(scheduler, "encoder_bitrate", lambda pid: 128):
            self.tick(at(0, 22, 1))        # 64 staged, not switched: the encoder still matches
            self.assertNotIn(("restart", "odcc-audioenc-radio1"), self.calls)
            self.dabmux.switch = True
            self.tick(at(0, 22, 1))
            self.assertIn(("restart", "odcc-audioenc-radio1"), self.calls)
            self.assertIn("encoder at 128 kbps, sub-channel at 64 kbps", self.log())

    def test_encoder_start_waits_for_a_pending_switch(self):
        self.programs["odcc-audioenc-radio1"] = "STOPPED"
        self.s.stopped.add(1)              # ours to start
        self.dabmux.switch = False
        self.tick(at(0, 22, 1))
        self.assertNotIn(("start", "odcc-audioenc-radio1"), self.calls)
        self.dabmux.switch = True
        self.tick(at(0, 22, 1))
        self.assertIn(("start", "odcc-audioenc-radio1"), self.calls)
        self.assertEqual((self.tmp / "radio1").read_text().strip(), "64")

    def test_encoder_bitrate_from_proc(self):
        import types
        fake = types.SimpleNamespace(read_bytes=lambda: b"/usr/bin/python3\0wrapper.py\0--\0"
                                     b"/usr/bin/odr-audioenc\0-b\0" b"96\0-c\0" b"2\0")
        with mock.patch.object(scheduler, "Path", lambda p: fake):
            self.assertEqual(scheduler.encoder_bitrate(5), 96)
        self.assertIsNone(scheduler.encoder_bitrate(999999999))

    def test_on_air_service_is_restored_then_its_encoder_and_input_start(self):
        self.tick(at(0, 12))
        self.dabmux.commands.clear()
        self.tick(at(5, 14, 1))      # Saturday: Radio 2 goes on air
        self.assertFalse(self.dabmux.dropped["srv_radio2"])
        self.assertEqual(self.dabmux.applied, [])                       # no resize: restored as it is
        self.assertEqual(self.programs["odcc-audioenc-radio2"], "RUNNING")
        self.assertTrue(self.dabmux.inputs["sub_radio2"])
        cmds = self.dabmux.commands
        self.assertLess(cmds.index("set srv_radio2 dropped 0"), cmds.index("set sub_radio2 enable 1"))
        self.assertIn("restored to the ensemble", self.log())
        state = json.loads(scheduler.STATE.read_text())
        self.assertIs(state["services"]["2"]["dropped"], False)

    def test_off_air_service_is_dropped_after_its_input_and_encoder(self):
        self.tick(at(5, 14, 1))
        self.dabmux.commands.clear()
        self.tick(at(5, 18, 1))      # off air again
        self.assertTrue(self.dabmux.dropped["srv_radio2"])
        self.assertFalse(self.dabmux.inputs["sub_radio2"])
        self.assertEqual(self.programs["odcc-audioenc-radio2"], "STOPPED")
        self.assertEqual(self.dabmux.applied, [])                       # no shrinking any more
        cmds = self.dabmux.commands
        self.assertLess(cmds.index("set sub_radio2 enable 0"), cmds.index("set srv_radio2 dropped 1"))
        stop_at = self.calls.index(("stop", "odcc-audioenc-radio2"))
        self.assertGreater(stop_at, 0)
        state = json.loads(scheduler.STATE.read_text())
        self.assertIs(state["services"]["2"]["dropped"], True)
        self.assertNotIn("dropped", state["services"]["1"])
        self.assertIn("dropped from the ensemble", self.log())

    def test_restore_waits_for_its_slot_size(self):
        # Radio 2 runs at 64 kbps at weekends: its sub-channel is resized while still dropped, and
        # it is restored at that size once the mux has switched.
        slot = night(64, days=(5, 6))
        slot.update(start="12:00", end="20:00")
        self.project["multiplexes"][0]["services"][1]["reconfig"]["slots"] = [slot]
        self.dabmux.inputs["sub_radio2"] = False
        self.dabmux.switch = False
        self.tick(at(5, 14, 1))
        self.assertEqual(self.dabmux.applied, [("announce:220", {"sub_radio2": "64:UEP:3"})])
        self.assertTrue(self.dabmux.dropped["srv_radio2"])               # not yet
        self.assertEqual(self.programs["odcc-audioenc-radio2"], "STOPPED")
        self.assertFalse(self.dabmux.inputs["sub_radio2"])
        self.dabmux.switch = True
        self.tick(at(5, 14, 1))      # switched
        self.tick(at(5, 14, 2))
        self.assertFalse(self.dabmux.dropped["srv_radio2"])
        self.assertEqual(self.programs["odcc-audioenc-radio2"], "RUNNING")
        self.assertTrue(self.dabmux.inputs["sub_radio2"])

    def test_restore_that_does_not_fit_is_retried_and_logged_once(self):
        self.dabmux.refuse_restore = "Does not fit: 900 CU > 864 CU"
        self.tick(at(5, 14, 1))
        self.tick(at(5, 14, 2))
        self.assertTrue(self.dabmux.dropped["srv_radio2"])
        self.assertEqual(self.programs["odcc-audioenc-radio2"], "STOPPED")   # no point without a place
        self.assertEqual(self.log().count("cannot restore srv_radio2: "), 1)
        self.assertIn("Does not fit", self.log())
        self.dabmux.refuse_restore = None
        self.tick(at(5, 14, 3))
        self.assertFalse(self.dabmux.dropped["srv_radio2"])
        self.assertEqual(self.programs["odcc-audioenc-radio2"], "RUNNING")

    def test_drop_refused_while_an_announce_is_pending_is_retried(self):
        self.dabmux.dropped["srv_radio2"] = False      # e.g. on air until just now
        self.dabmux.switch = False
        self.tick(at(0, 22, 1))      # Radio 1's slot announced; Radio 2 off air
        self.assertFalse(self.dabmux.dropped["srv_radio2"])
        self.assertIn("retry after its switch", self.log())
        self.dabmux.switch = True
        self.tick(at(0, 22, 1))
        self.tick(at(0, 22, 2))
        self.assertTrue(self.dabmux.dropped["srv_radio2"])

    def test_restored_again_after_a_mux_restart(self):
        self.tick(at(5, 14, 1))
        self.dabmux.dropped["srv_radio2"] = True       # restarted: starts dropped (dabmux.conf)
        self.pid = 101
        self.tick(at(5, 14, 2))
        self.assertFalse(self.dabmux.dropped["srv_radio2"])

    def test_old_mux_build_without_dropped_is_logged_once(self):
        self.dabmux.dropped.pop("srv_radio2")
        self.tick(at(0, 12))
        self.tick(at(0, 12, 1))
        self.assertEqual(self.log().count("cannot drop srv_radio2"), 1)
        self.assertFalse(self.dabmux.inputs["sub_radio2"])           # the rest still works

    def test_old_mux_build_still_starts_the_encoder_on_air(self):
        # A build without `dropped` never drops a service: it is in the ensemble, so on air its
        # encoder and input start as usual.
        self.dabmux.dropped.pop("srv_radio2")
        self.dabmux.inputs["sub_radio2"] = False
        self.tick(at(5, 14, 1))
        self.tick(at(5, 14, 2))
        self.assertEqual(self.programs["odcc-audioenc-radio2"], "RUNNING")
        self.assertTrue(self.dabmux.inputs["sub_radio2"])
        self.assertEqual(self.log().count("cannot restore srv_radio2"), 1)

    def test_secondary_component_is_dropped_with_its_comp_block(self):
        services = self.project["multiplexes"][0]["services"]
        services[1]["primary"] = 1                       # Radio 2 becomes a component of Radio 1
        self.dabmux.dropped["comp_radio2"] = False
        self.tick(at(0, 12))
        self.assertTrue(self.dabmux.dropped["comp_radio2"])
        self.assertFalse(self.dabmux.dropped["srv_radio1"])
        self.assertFalse(any(c.startswith("set srv_") for c in self.dabmux.commands))
        self.tick(at(5, 14, 1))
        self.assertFalse(self.dabmux.dropped["comp_radio2"])

    def test_service_without_drop_stays_in(self):
        self.project["multiplexes"][0]["services"][1].pop("reconfig")
        self.dabmux.dropped["srv_radio2"] = False
        self.tick(at(0, 12))
        self.assertFalse(self.dabmux.dropped["srv_radio2"])
        self.assertFalse(any("dropped" in c for c in self.dabmux.commands))
        self.assertFalse(self.dabmux.inputs["sub_radio2"])           # still off air: silence

    def test_stock_mux_is_left_alone(self):
        self.project["multiplexes"][0]["reconfig"]["enabled"] = False
        self.tick(at(0, 22, 1))
        self.assertFalse(any("reconfig" in c or "dropped" in c for c in self.dabmux.commands))
        self.assertFalse((self.tmp / "radio1").exists())

    def test_state_survives_a_scheduler_restart(self):
        self.dabmux.switch = False
        self.tick(at(0, 22, 1))
        state = json.loads(scheduler.STATE.read_text())
        self.assertEqual(state["reconfig"]["test"]["pending"]["target"], {"sub_radio1": [64, "UEP", 3]})
        self.assertEqual(state["services"]["1"]["subchannel"]["target"], "64 kbps UEP 3")
        self.assertEqual(state["services"]["2"]["subchannel"]["target"], "dropped")
        self.s = scheduler.Scheduler()
        self.s.project = self.project
        self.s.reload = lambda: None
        self.dabmux.switch = True
        self.tick(at(0, 22, 2))
        self.assertEqual(len(self.dabmux.applied), 1)                   # not applied twice
        self.assertIn(("restart", "odcc-audioenc-radio1"), self.calls)


if __name__ == "__main__":
    unittest.main()
