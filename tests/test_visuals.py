"""Visuals page data (core/visuals.py): colours, the sizes now, and the next 24 hours."""
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from tests import core_alias  # noqa: F401

from core import visuals as vis  # noqa: E402
from tests.test_reconfig import _mux, at, mp2, night, weekend_only  # noqa: E402


def by_name(data):
    return {s["name"]: s for s in data["services"]}


class ColourTests(unittest.TestCase):
    def test_primaries_take_slots_in_order_and_secondaries_a_tint(self):
        services = [mp2(1), mp2(2), mp2(3, primary=1), mp2(4, primary=1)]
        cols = vis.colours({"services": services})
        self.assertEqual(cols[id(services[0])], {"color": vis.PRIMARY[0], "pattern": None})
        self.assertEqual(cols[id(services[1])], {"color": vis.PRIMARY[1], "pattern": None})
        # Secondaries of service 1: its tint; a second one also gets a hatch.
        self.assertEqual(cols[id(services[2])], {"color": vis.SECONDARY[0], "pattern": None})
        self.assertEqual(cols[id(services[3])], {"color": vis.SECONDARY[0], "pattern": "hatch45"})

    def test_ninth_primary_reuses_slot_1_with_a_hatch(self):
        services = [mp2(n) for n in range(1, 11)]
        cols = vis.colours({"services": services})
        self.assertEqual(cols[id(services[8])], {"color": vis.PRIMARY[0], "pattern": "hatch45"})
        self.assertEqual(cols[id(services[9])], {"color": vis.PRIMARY[1], "pattern": "hatch45"})

    def test_colour_follows_the_service_not_the_list_order(self):
        # A secondary listed before its primary still takes the primary's tint.
        services = [mp2(2, primary=1), mp2(1)]
        cols = vis.colours({"services": services})
        self.assertEqual(cols[id(services[0])]["color"], vis.SECONDARY[0])


class StockMuxTests(unittest.TestCase):
    def test_configured_sizes_all_day(self):
        m = _mux(enabled=False, services=[mp2(1), mp2(2, bitrate=192, schedule=weekend_only())])
        data = vis.visuals(m, now=at(0, 12), state={})
        self.assertEqual(data["source"], "config")
        s = by_name(data)
        self.assertEqual(s["Radio 1"]["now"]["cu"], 96)
        self.assertEqual(s["Radio 2"]["now"]["cu"], 140)          # off air but still allocated
        self.assertEqual(s["Radio 2"]["now"]["status"], "off air, still in the ensemble (silent)")
        self.assertEqual(s["Radio 2"]["timeline"], [["2027-01-04T12:00", 140]])
        self.assertEqual(data["used"], 236)
        self.assertEqual(data["free"], 864 - 236)


class DynamicMuxTests(unittest.TestCase):
    def _mux(self):
        return _mux(services=[
            mp2(1, reconfig={"slots": [night()]}),                        # 64 kbps 22:00-06:00
            mp2(2, bitrate=192, schedule=weekend_only(), reconfig={"off_air": True}),
        ])

    def test_timeline_follows_slots_and_drops(self):
        data = vis.visuals(self._mux(), now=at(4, 12), state={})     # Friday noon
        s = by_name(data)
        self.assertEqual(s["Radio 1"]["timeline"],
                         [["2027-01-08T12:00", 96], ["2027-01-08T22:00", 48], ["2027-01-09T06:00", 96]])
        self.assertEqual(s["Radio 2"]["timeline"], [["2027-01-08T12:00", 0]])
        self.assertEqual(s["Radio 2"]["now"]["status"], "off air, dropped from the ensemble")
        self.assertEqual((s["Radio 2"]["now"]["cu"], s["Radio 2"]["now"]["size"]), (0, "dropped"))
        self.assertEqual(data["used"], 96)
        self.assertTrue(s["Radio 2"]["drops"])
        self.assertEqual(data["source"], "schedule")

    def test_on_air_window_in_the_next_24_hours(self):
        data = vis.visuals(self._mux(), now=at(5, 12), state={})     # Saturday noon
        s = by_name(data)
        self.assertEqual(s["Radio 2"]["on_air"], [["2027-01-09T14:00", "2027-01-09T18:00"]])
        self.assertEqual(s["Radio 2"]["timeline"],
                         [["2027-01-09T12:00", 0], ["2027-01-09T14:00", 140], ["2027-01-09T18:00", 0]])

    def test_live_sizes_from_the_scheduler(self):
        state = {"updated": int(time.time()),
                 "reconfig": {"odr-dabmux-test": {"pid": 1, "sizes": {"sub_radio1": [128, "UEP", 3],
                                                                       "sub_radio2": [192, "UEP", 3]}}},
                 "services": {"2": {"dropped": False}}}
        with mock.patch.object(vis, "mux_name", lambda m: "odr-dabmux-test"):
            data = vis.visuals(self._mux(), now=at(4, 12), state=state)
        s = by_name(data)
        self.assertEqual(data["source"], "scheduler")
        self.assertEqual(s["Radio 2"]["now"]["cu"], 140)          # the mux hasn't dropped it yet
        self.assertEqual(s["Radio 2"]["now"]["status"], "off air, still in the ensemble (silent)")

    def test_on_air_but_not_yet_restored(self):
        state = {"updated": int(time.time()),
                 "reconfig": {"odr-dabmux-test": {"pid": 1, "sizes": {"sub_radio1": [128, "UEP", 3],
                                                                       "sub_radio2": [192, "UEP", 3]}}},
                 "services": {"2": {"dropped": True}}}
        with mock.patch.object(vis, "mux_name", lambda m: "odr-dabmux-test"):
            data = vis.visuals(self._mux(), now=at(5, 14, 1), state=state)
        s = by_name(data)["Radio 2"]["now"]
        self.assertEqual((s["cu"], s["status"]), (0, "on air, being restored to the ensemble"))

    def test_stale_scheduler_state_is_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "state.json"
            path.write_text(json.dumps({"updated": int(time.time()) - 600, "reconfig": {"x": {}}}))
            with mock.patch.object(vis, "STATE", path):
                self.assertEqual(vis._scheduler_state(), {})
                path.write_text(json.dumps({"updated": int(time.time())}))
                self.assertEqual(vis._scheduler_state()["updated"] > 0, True)

    def test_over_capacity_is_flagged(self):
        services = [mp2(n, bitrate=384, protection=1) for n in range(1, 4)]   # 416 CU each
        data = vis.visuals(_mux(enabled=False, services=services), now=at(0, 12), state={})
        self.assertTrue(data["over"])
        self.assertEqual(data["free"], 0)


if __name__ == "__main__":
    unittest.main()
