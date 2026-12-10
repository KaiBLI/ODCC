"""Now Playing page data (core/now_playing.py): history, and each station's state."""
import json
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

from tests import core_alias  # noqa: F401

from core import now_playing as np  # noqa: E402
from core import pad_dashboard as pad  # noqa: E402


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        p = mock.patch.object(pad, "PADROOT", self.root)
        p.start()
        self.addCleanup(p.stop)

    def station_dir(self, n, auto=None, mode=None, manual=None, dls=None):
        d = self.root / f"radio{n}"
        d.mkdir(parents=True, exist_ok=True)
        if auto is not None:
            (d / "auto_metadata.json").write_text(json.dumps(auto))
        if mode:
            (d / "metadata_mode.txt").write_text(mode)
        if manual:
            (d / "metadata.json").write_text(json.dumps(manual))
        if dls:
            (d / "dls.txt").write_text(dls)
        return d


class HistoryTests(Base):
    def test_record_puts_new_songs_first_and_skips_repeats(self):
        self.assertTrue(np.record(1, "A", "One", now=100))
        self.assertFalse(np.record(1, "A", "One", now=110))
        self.assertTrue(np.record(1, "B", "Two", now=200))
        self.assertFalse(np.record(1, "", "  "))
        self.assertEqual(np.read_history(1), [{"artist": "B", "title": "Two", "at": 200},
                                              {"artist": "A", "title": "One", "at": 100}])

    def test_history_is_capped(self):
        for i in range(np.HISTORY_LEN + 5):
            np.record(2, "X", f"Song {i}", now=i)
        h = np.read_history(2)
        self.assertEqual(len(h), np.HISTORY_LEN)
        self.assertEqual(h[0]["title"], f"Song {np.HISTORY_LEN + 4}")

    def test_unreadable_history_is_empty(self):
        d = self.station_dir(3)
        (d / "history.json").write_text("{not json")
        self.assertEqual(np.read_history(3), [])


def svc(n, **kw):
    return {"number": n, "name": f"Station {n}", "bitrate": 96, "broadcast_mode": "dabplus", **kw}


RUNNING = {"state": "RUNNING"}


class StationTests(Base):
    def test_auto_station_playing_with_since_and_history(self):
        now = time.time()
        self.station_dir(1, auto={"ok": True, "artist": "A", "title": "One", "updated": int(now)})
        np.record(1, "Z", "Old", now=now - 600)
        np.record(1, "A", "One", now=now - 120)
        s = np.station({"services": [svc(1)]}, svc(1), {"odcc-audioenc-radio1": RUNNING}, clock=now)
        self.assertEqual((s["status"], s["artist"], s["title"], s["codec"]), ("on_air", "A", "One", "DAB+"))
        self.assertEqual(s["since"], int(now - 120))
        self.assertEqual([h["title"] for h in s["history"]], ["Old"])

    def test_stale_or_failed_metadata(self):
        now = time.time()
        self.station_dir(1, auto={"ok": True, "artist": "A", "title": "B", "updated": int(now - 3600)})
        self.station_dir(2, auto={"ok": False, "reason": "no icy-metaint", "updated": int(now)})
        progs = {"odcc-audioenc-radio1": RUNNING, "odcc-audioenc-radio2": RUNNING}
        for n in (1, 2):
            self.assertEqual(np.station({}, svc(n), progs, clock=now)["status"], "no_metadata")

    def test_manual_station_is_never_stale(self):
        self.station_dir(1, mode="MANUAL", manual={"artist": "Live", "title": "Show"}, dls="Live - Show")
        s = np.station({}, svc(1), {"odcc-audioenc-radio1": RUNNING})
        self.assertEqual((s["status"], s["mode"], s["title"]), ("on_air", "MANUAL", "Show"))

    def test_encoder_stopped(self):
        self.station_dir(1, auto={"ok": True, "artist": "A", "title": "B", "updated": int(time.time())})
        s = np.station({}, svc(1), {"odcc-audioenc-radio1": {"state": "STOPPED"}})
        self.assertEqual(s["status"], "encoder_stopped")

    def test_off_air_by_schedule_says_when_it_is_back(self):
        sched = {"always_on": False, "slots": [{"days": [0, 1, 2, 3, 4, 5, 6], "start": "18:00", "end": "20:00"}]}
        s = np.station({}, svc(1, schedule=sched), {}, now=datetime(2026, 12, 9, 12, 0))
        self.assertEqual(s["status"], "off_air")
        self.assertEqual(s["back_on_air"], "2026-12-09T18:00")

    def test_secondary_names_its_primary_and_mp2_is_dab(self):
        mux = {"services": [svc(1), svc(2, primary=1, broadcast_mode="dab")]}
        s = np.station(mux, mux["services"][1], {})
        self.assertEqual((s["secondary_of"], s["codec"]), ("Station 1", "DAB"))

    def test_now_playing_counts(self):
        self.station_dir(1, auto={"ok": True, "artist": "A", "title": "B", "updated": int(time.time())})
        mux = {"label": "M", "id": "m", "services": [svc(1), svc(2)]}
        with mock.patch.object(pad, "_helper_get", return_value={"programs": {
                "odcc-audioenc-radio1": RUNNING, "odcc-audioenc-radio2": {"state": "FATAL"}}}):
            d = np.now_playing(mux)
        self.assertEqual([s["number"] for s in d["stations"]], [1, 2])
        self.assertEqual(d["counts"], {"on_air": 1, "no_metadata": 0, "encoder_stopped": 1, "off_air": 0})


if __name__ == "__main__":
    unittest.main()
