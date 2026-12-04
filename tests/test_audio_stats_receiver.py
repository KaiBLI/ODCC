import importlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

# The receiver imports nothing from the app, so load it by its full name without touching sys.path.
receiver = importlib.import_module("app.scripts.audio_stats_receiver")

# What odr-audioenc's StatsPublish::send_stats() puts in one datagram.
DATAGRAM = (b'{ "program": "odr-audioenc", "version": "3.6.0", '
            b'"audiolevels": { "left": 12000, "right": 9000}, '
            b'"driftcompensation": { "underruns": 2, "overruns": 0} }')


class ParseTests(unittest.TestCase):
    def test_parses_odr_audioenc_stats(self):
        x = receiver.parse_stats(DATAGRAM)
        self.assertEqual((x["left"], x["right"], x["underruns"], x["overruns"]), (12000, 9000, 2, 0))
        self.assertGreater(x["updated"], 0)

    def test_bad_datagram_raises_instead_of_being_hidden(self):
        with self.assertRaises(ValueError):
            receiver.parse_stats(b"not json")


class PeakWindowTests(unittest.TestCase):
    def _msg(self, t, left, right):
        return {"left": left, "right": right, "underruns": 0, "overruns": 0, "updated": t}

    def test_reports_highest_peak_within_window(self):
        with mock.patch.dict(receiver.latest, {}, clear=True), mock.patch.dict(receiver.history, {}, clear=True):
            # MP2 sends every 24 ms; a 100 ms poll must still see the 30000 peak, not just the last 1000.
            for i, (l, r) in enumerate([(5000, 4000), (30000, 8000), (2000, 26000), (1000, 1000)]):
                receiver.record(1, self._msg(10.0 + i * 0.024, l, r))
            self.assertEqual((receiver.latest["1"]["left"], receiver.latest["1"]["right"]), (30000, 26000))

    def test_old_peaks_drop_out_of_the_window(self):
        with mock.patch.dict(receiver.latest, {}, clear=True), mock.patch.dict(receiver.history, {}, clear=True):
            receiver.record(1, self._msg(10.0, 30000, 30000))
            receiver.record(1, self._msg(10.0 + receiver.PEAK_WINDOW_S + 0.01, 1200, 900))
            self.assertEqual((receiver.latest["1"]["left"], receiver.latest["1"]["right"]), (1200, 900))

    def test_services_are_kept_apart(self):
        with mock.patch.dict(receiver.latest, {}, clear=True), mock.patch.dict(receiver.history, {}, clear=True):
            receiver.record(1, self._msg(10.0, 30000, 30000))
            receiver.record(2, self._msg(10.0, 100, 200))
            self.assertEqual(receiver.latest["2"]["left"], 100)


class SaveTests(unittest.TestCase):
    def test_save_recreates_a_deleted_run_folder(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "run" / "audiolevels.json"
            # The folder doesn't exist, as after install.sh's rsync --delete removed it.
            with mock.patch.object(receiver, "OUT", out), \
                    mock.patch.dict(receiver.latest, {"1": {"left": 1, "right": 2, "updated": 5.0}}, clear=True):
                receiver.save()
            self.assertEqual(json.loads(out.read_text())["1"]["right"], 2)


class LogErrorTests(unittest.TestCase):
    def test_errors_are_reported_but_rate_limited(self):
        err = io.StringIO()
        with mock.patch.object(receiver.sys, "stderr", err), \
                mock.patch.dict(receiver._last_errors, {}, clear=True):
            for _ in range(5):
                receiver.log_error("save", PermissionError("denied"))
            receiver.log_error("radio1 message", ValueError("bad"))
        lines = err.getvalue().splitlines()
        self.assertEqual(len(lines), 2)
        self.assertIn("audio stats save: PermissionError('denied')", lines[0])


if __name__ == "__main__":
    unittest.main()
