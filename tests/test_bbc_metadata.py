"""BBC metadata workaround (core/bbc_metadata.py) and its use by the metadata engine and timeshift."""
import concurrent.futures
import importlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests import core_alias  # noqa: F401

from core import bbc_metadata as bbc, timeshift as ts  # noqa: E402

engine_mod = importlib.import_module("app.scripts.odcc_metadata_engine")

R1 = ("http://as-hls-ww-live.akamaized.net/pool_01505109/live/ww/bbc_radio_one/bbc_radio_one.isml/"
      "bbc_radio_one-audio%3d96000.norewind.m3u8")


def reply(*segments):
    return {"data": [{"segment_type": t, "titles": {"primary": a, "secondary": s},
                      "offset": {"now_playing": now}} for t, a, s, now in segments]}


class Sync(concurrent.futures.Executor):
    def submit(self, fn, *args):
        f = concurrent.futures.Future()
        f.set_result(fn(*args))
        return f


class DetectTests(unittest.TestCase):
    def test_station_names_from_bbc_stream_urls(self):
        self.assertEqual(bbc.detect_id(R1), "bbc_radio_one")
        self.assertEqual(bbc.detect_id(
            "http://as-hls-ww-live.akamaized.net/pool_81827798/live/ww/bbc_6music/bbc_6music.isml/x.m3u8"), "bbc_6music")
        self.assertEqual(bbc.detect_id(".../bbc_radio_fourfm/bbc_radio_fourfm.isml/a.m3u8"), "bbc_radio_fourfm")
        self.assertEqual(bbc.detect_id("http://a.files.bbci.co.uk/ms6/live/X/audio/simulcast/hls/nonuk/"
                                       "audio_syndication_low_sbr_v1/ak/bbc_radio_one_dance.m3u8"), "bbc_radio_one_dance")
        self.assertIsNone(bbc.detect_id("http://live-absolute.sharp-stream.com/absoluteradio.mp3"))

    def test_settings(self):
        s = {"encoder": {"source_url": R1}}
        self.assertEqual(bbc.station_settings(s), {"enabled": False, "service_id": "bbc_radio_one"})
        bbc.set_station(s, True)
        self.assertTrue(bbc.enabled(s))
        self.assertEqual(s["sls"], {"bbc_metadata": True})


class ParseTests(unittest.TestCase):
    def test_the_song_on_air_now(self):
        r = bbc.parse(reply(("music", "Dwele", "Know Your Name", True), ("music", "Old", "Song", False)))
        self.assertEqual((r["ok"], r["artist"], r["title"], r["kind"]), (True, "Dwele", "Know Your Name", "artist_title"))

    def test_speech_or_nothing_now_is_no_song(self):
        self.assertFalse(bbc.parse(reply(("speech", "News", "", True)))["ok"])
        self.assertFalse(bbc.parse(reply(("music", "Old", "Song", False)))["ok"])
        self.assertFalse(bbc.parse({})["ok"])

    def test_fetch_never_raises(self):
        self.assertFalse(bbc.fetch_now(None)["ok"])
        with mock.patch.object(bbc.urllib.request, "urlopen", side_effect=OSError("down")):
            self.assertIn("down", bbc.fetch_now("bbc_radio_two")["reason"])

    def test_delay_line(self):
        line = bbc.DelayLine(30)
        a, b = {"ok": True, "artist": "A", "title": "1"}, {"ok": True, "artist": "B", "title": "2"}
        line.push(0, a)
        self.assertIsNone(line.current(10))
        self.assertIs(line.current(30), a)
        line.push(40, dict(a))                # the same song again: no change
        line.push(50, b)
        self.assertIs(line.current(79), a)
        self.assertIs(line.current(80), b)


class EngineTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.pad = root / "pad"
        (self.pad / "radio1").mkdir(parents=True)
        self.project = root / "project.json"
        self.project.write_text(json.dumps({"multiplexes": [{"id": "a", "services": [{
            "name": "Radio 1", "number": 1, "encoder": {"source_url": R1},
            "sls": {"bbc_metadata": True}, "dls": {"now_playing": "priority"}}]}]}))
        self.clock = [1000.0]
        for p in (mock.patch.object(engine_mod, "PADROOT", self.pad),
                  mock.patch.object(engine_mod, "PROJECT", self.project),
                  mock.patch.object(engine_mod, "STATE", root / "state.json"),
                  mock.patch.object(engine_mod, "LOG", root / "engine.log"),
                  mock.patch.object(engine_mod, "record_history"),
                  mock.patch.object(engine_mod.time, "monotonic", lambda: self.clock[0])):
            p.start()
            self.addCleanup(p.stop)
        self.engine = engine_mod.Engine()
        self.engine.pool.shutdown()
        self.engine.pool = Sync()

    def dls(self):
        try:
            return (self.pad / "radio1" / "dls.txt").read_text()
        except OSError:
            return ""

    def test_bbc_titles_show_after_the_delay(self):
        song = bbc.parse(reply(("music", "Kim Dracula", "Molecular Conversion", True)))
        with mock.patch.object(bbc, "fetch_now", return_value=song) as fetch:
            self.engine.tick()
            self.engine.tick()
            fetch.assert_called_with("bbc_radio_one")
            self.assertNotIn("Kim Dracula", self.dls())        # held back
            self.clock[0] += bbc.DELAY_SECONDS + 1
            self.engine.tick()
        self.assertTrue(self.dls().endswith("Kim Dracula - Molecular Conversion\n"))
        self.assertIn("DL_PLUS_TAG=4 0 10", self.dls())
        auto = json.loads((self.pad / "radio1" / "auto_metadata.json").read_text())
        self.assertEqual(auto["source_url"], "bbc:bbc_radio_one")
        self.assertNotIn(("radio1 icy"), self.engine.pollers)     # no ICY fetch from the stream


class TimeshiftTitleTests(unittest.TestCase):
    def test_titles_reported_early_are_stamped_ahead(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = ts.Store(Path(tmp.name) / "radio1", clock=lambda: 5000.0, min_free=0)
        self.addCleanup(store.close)
        store.head = 5000.0
        store.add_title("Kim Dracula - Molecular Conversion", ahead=30)
        self.assertEqual(store.title_at(5020), "")
        self.assertEqual(store.title_at(5031), "Kim Dracula - Molecular Conversion")


if __name__ == "__main__":
    unittest.main()
