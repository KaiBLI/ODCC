"""DLS rotation: settings, lines, scheduling, and the metadata engine writing dls.txt."""
import importlib
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from tests import core_alias  # noqa: F401  (the engine imports core.*)

from core import dls_rotation as dr  # noqa: E402

engine_mod = importlib.import_module("app.scripts.odcc_metadata_engine")

try:
    from zoneinfo import ZoneInfo
    ZoneInfo("Europe/Amsterdam")
    HAVE_TZ = True
except Exception:  # Windows without the tzdata package; the server has /usr/share/zoneinfo
    HAVE_TZ = False
needs_tz = unittest.skipUnless(HAVE_TZ, "no time zone database")

CENTRAL = {
    "feeds": [{"name": "World News", "url": "https://example.com/rss", "prefix": "News {n}/{total}: "}],
    "weather": [{"name": "Amsterdam", "latitude": 52.37, "longitude": 4.9, "timezone": "Europe/Amsterdam"}],
}


class EntryTests(unittest.TestCase):
    def test_artist_title_gets_dl_plus_tags(self):
        e = dr.now_playing_entry("Michael Jackson", "Thriller")
        self.assertEqual(e.text, "Michael Jackson - Thriller")
        self.assertEqual(e.tags, ("4 0 14", "1 18 7"))
        self.assertEqual(e.render().splitlines(),
                         ["##### parameters { #####", "DL_PLUS=1", "DL_PLUS_TAG=4 0 14",
                          "DL_PLUS_TAG=1 18 7", "##### parameters } #####", "Michael Jackson - Thriller"])

    def test_free_text_has_no_tags(self):
        e = dr.now_playing_entry(text="  The  Breakfast Show ")
        self.assertEqual((e.text, e.tags, e.render()), ("The Breakfast Show", (), "The Breakfast Show\n"))
        self.assertIsNone(dr.now_playing_entry())

    def test_prefix_goes_first_and_shifts_the_tags(self):
        e = dr.now_playing_entry("Michael Jackson", "Thriller", prefix="  Now  playing: ")
        self.assertEqual(e.text, "Now playing: Michael Jackson - Thriller")
        self.assertEqual(e.tags, ("4 13 14", "1 31 7"))
        self.assertEqual(e.text[13:13 + 15], "Michael Jackson")
        self.assertEqual(e.text[31:31 + 8], "Thriller")
        e = dr.now_playing_entry(text="Breakfast Show", prefix="On air:")
        self.assertEqual((e.text, e.tags), ("On air: Breakfast Show", ()))
        self.assertIsNone(dr.now_playing_entry(prefix="On air:"))      # nothing playing: no line

    def test_too_long_is_trimmed_without_tags(self):
        e = dr.now_playing_entry("A" * 70, "B" * 70)
        self.assertLessEqual(len(e.text), dr.DLS_MAX)
        self.assertEqual(e.tags, ())


class SettingsTests(unittest.TestCase):
    @needs_tz
    def test_central_gets_ids_and_defaults(self):
        c = dr.normalize_central(CENTRAL)
        self.assertEqual(c["feeds"][0]["id"], "world-news")
        self.assertEqual(c["feeds"][0]["poll_interval"], 600)
        self.assertEqual(c["weather"][0]["id"], "amsterdam")
        self.assertEqual(c["weather"][0]["units"], "metric")

    def test_central_rejects_bad_sources(self):
        for bad in ({"feeds": [{"name": "x", "url": "ftp://x"}]},
                    {"weather": [{"name": "x", "latitude": 99, "longitude": 0}]},
                    {"weather": [{"name": "x", "latitude": 1, "longitude": 1, "timezone": "Mars/Base"}]}):
            with self.assertRaises(ValueError):
                dr.normalize_central(bad)

    def test_duplicate_names_get_distinct_ids(self):
        c = dr.normalize_central({"feeds": [{"name": "News", "url": "https://a"},
                                            {"name": "News", "url": "https://b"}]})
        self.assertEqual([f["id"] for f in c["feeds"]], ["news", "news-2"])

    @needs_tz
    def test_station_settings(self):
        c = dr.normalize_central(CENTRAL)
        s = dr.normalize_station({"lines": ["  One ", "", "Two"], "weather": "amsterdam",
                                  "feeds": [{"id": "world-news", "count": 5}]}, c)
        self.assertEqual(s["lines"], ["One", "Two"])
        self.assertEqual(s["feeds"], [{"id": "world-news", "count": 5}])
        with self.assertRaises(ValueError):
            dr.normalize_station({"lines": ["x" * 129]}, c)
        with self.assertRaises(ValueError):
            dr.normalize_station({"feeds": [{"id": "gone"}]}, c)
        # The engine (non-strict) drops references to removed sources instead.
        s = dr.normalize_station({"weather": "gone", "feeds": [{"id": "gone"}]}, c, strict=False)
        self.assertEqual((s["weather"], s["feeds"]), ("", []))

    def test_now_playing_prefix_setting(self):
        c = {"feeds": [], "weather": []}
        self.assertEqual(dr.normalize_station({}, c)["now_playing_prefix"], "")
        self.assertEqual(dr.normalize_station({"now_playing_prefix": " Now   playing: "}, c)
                         ["now_playing_prefix"], "Now playing:")
        with self.assertRaises(ValueError):
            dr.normalize_station({"now_playing_prefix": "x" * 41}, c)

    def test_swap_artist_title_setting(self):
        c = {"feeds": [], "weather": []}
        self.assertIs(dr.normalize_station({}, c)["swap_artist_title"], False)
        self.assertIs(dr.normalize_station({"swap_artist_title": True}, c)["swap_artist_title"], True)

    def test_now_playing_needs_art_setting(self):
        c = {"feeds": [], "weather": []}
        self.assertIs(dr.normalize_station({}, c)["now_playing_needs_art"], False)
        self.assertIs(dr.normalize_station({"now_playing_needs_art": 1}, c)["now_playing_needs_art"], True)

    def test_service_without_settings_gets_defaults(self):
        self.assertEqual(dr.station_settings({}, {"feeds": [], "weather": []}), dr.STATION_DEFAULTS)


class SourceTests(unittest.TestCase):
    def test_rss_and_atom_headlines(self):
        rss = b"""<rss><channel><title>Feed</title>
            <item><title>First &amp;amp; foremost</title></item>
            <item><title>Second</title></item><item><title>Second</title></item>
            <item><title>Third</title></item></channel></rss>"""
        self.assertEqual(dr.parse_headlines(rss), ["First & foremost", "Second", "Third"])
        atom = b"""<feed xmlns="http://www.w3.org/2005/Atom"><title>F</title>
            <entry><title>Atom one</title></entry></feed>"""
        self.assertEqual(dr.parse_headlines(atom), ["Atom one"])

    def test_entity_declarations_are_refused(self):
        with self.assertRaises(ValueError):
            dr.parse_headlines(b'<!DOCTYPE x [<!ENTITY a "b">]><rss/>')

    @needs_tz
    def test_headline_count_and_prefix(self):
        feed = dr.normalize_central(CENTRAL)["feeds"][0]
        lines = [e.text for e in dr.headline_entries(feed, ["A", "B", "C"], 2)]
        self.assertEqual(lines, ["News 1/2: A", "News 2/2: B"])

    @needs_tz
    def test_weather_clock_line(self):
        w = dr.normalize_central(CENTRAL)["weather"][0]
        now = datetime(2026, 7, 1, 12, 5, tzinfo=timezone.utc)
        wx = {"temp": "21", "unit": "C", "conditions": "Clear", "wind": "", "humidity": ""}
        self.assertEqual(dr.weather_clock_entry(w, wx, now).text, "Wed 1 Jul 14:05 CEST | 21C Clear")
        self.assertEqual(dr.weather_clock_entry(w, None, now).text, "Wed 1 Jul 14:05 CEST")


class PickTests(unittest.TestCase):
    def setUp(self):
        self.cfg = dict(dr.STATION_DEFAULTS, rotate_interval=30)
        self.st = dr.RotationState(last_switch=0)
        self.np = dr.Entry("Artist - Title")
        self.slots = [dr.Entry("Line A"), dr.Entry("Line B")]
        self.t = datetime(2026, 1, 1, 10, 30)

    def pick(self, mono, now=None, np="unset"):
        return dr.pick_entry(self.cfg, self.st, now or self.t, mono,
                             self.np if np == "unset" else np, self.slots).text

    def test_rotates_now_playing_then_lines(self):
        self.assertEqual([self.pick(m) for m in (0, 29, 30, 60, 90)],
                         ["Artist - Title", "Artist - Title", "Line A", "Line B", "Artist - Title"])

    def test_priority_holds_now_playing_while_available(self):
        self.cfg["now_playing"] = "priority"
        self.assertEqual({self.pick(m) for m in (0, 30, 60, 90)}, {"Artist - Title"})
        self.assertIn(self.pick(120, np=None), ("Line A", "Line B"))

    def test_off_ignores_now_playing(self):
        self.cfg["now_playing"] = "off"
        self.assertEqual([self.pick(m) for m in (0, 30, 60)], ["Line A", "Line B", "Line A"])

    def test_top_of_hour_overrides_then_rotation_resumes(self):
        self.cfg.update(top_of_hour_text="News on the hour", top_of_hour_duration=120)
        self.assertEqual(self.pick(0, datetime(2026, 1, 1, 11, 0, 30)), "News on the hour")
        self.assertEqual(self.pick(500, datetime(2026, 1, 1, 11, 1, 59)), "News on the hour")
        # Window over: the current slot gets a full interval again.
        self.assertEqual(self.pick(501, datetime(2026, 1, 1, 11, 2, 0)), "Artist - Title")
        self.assertEqual(self.pick(520, datetime(2026, 1, 1, 11, 2, 19)), "Artist - Title")

    def test_nothing_to_show(self):
        self.slots = []
        self.assertIsNone(dr.pick_entry(self.cfg, self.st, self.t, 0, None, []))


class EngineTests(unittest.TestCase):
    """The engine writes dls.txt for a MANUAL station with custom lines (no network)."""

    def setUp(self):
        tmp = Path(tempfile.mkdtemp())
        self.pad = tmp / "pad"
        self.project = tmp / "project.json"
        self.project.write_text(json.dumps({"multiplexes": [{"id": "a", "services": [{
            "name": "One", "number": 1, "encoder": {"source_url": "http://stream"},
            "dls": {"lines": ["Line A"], "rotate_interval": 30}}]}]}))
        d = self.pad / "radio1"
        d.mkdir(parents=True)
        (d / "metadata_mode.txt").write_text("MANUAL\n")
        (d / "metadata.json").write_text(json.dumps({"artist": "Queen", "title": "Bicycle"}))
        patches = [mock.patch.object(engine_mod, "PADROOT", self.pad),
                   mock.patch.object(engine_mod, "PROJECT", self.project),
                   mock.patch.object(engine_mod, "STATE", tmp / "state.json"),
                   mock.patch.object(engine_mod, "LOG", tmp / "engine.log")]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.clock = [1000.0]
        p = mock.patch.object(engine_mod.time, "monotonic", lambda: self.clock[0])
        p.start()
        self.addCleanup(p.stop)
        self.engine = engine_mod.Engine()
        self.addCleanup(self.engine.pool.shutdown)

    def dls(self):
        return (self.pad / "radio1" / "dls.txt").read_text()

    def test_rotates_manual_now_playing_and_lines(self):
        self.engine.tick()
        self.assertIn("DL_PLUS_TAG=4 0 4", self.dls())
        self.assertTrue(self.dls().endswith("Queen - Bicycle\n"))
        self.clock[0] += 31
        self.engine.tick()
        self.assertEqual(self.dls(), "Line A\n")
        state = json.loads((self.project.parent / "state.json").read_text())
        self.assertEqual(state["services"][0]["on_air"], "Line A")

    def test_prefix_on_manual_artist_title_but_not_free_radiotext(self):
        data = json.loads(self.project.read_text())
        data["multiplexes"][0]["services"][0]["dls"]["now_playing_prefix"] = "Now playing:"
        self.project.write_text(json.dumps(data))
        self.engine.tick()
        self.assertIn("DL_PLUS_TAG=4 13 4", self.dls())
        self.assertTrue(self.dls().endswith("Now playing: Queen - Bicycle\n"))
        (self.pad / "radio1" / "metadata.json").write_text(json.dumps({"radiotext": "Live from the studio"}))
        self.clock[0] += 31
        self.engine.tick()       # the custom line
        self.clock[0] += 31
        self.engine.tick()       # now playing again
        self.assertEqual(self.dls(), "Live from the studio\n")

    def test_swap_artist_title_on_an_auto_station(self):
        """A stream that sends "Title - Artist": the swap fixes the record, DLS and DL+ tags."""
        data = json.loads(self.project.read_text())
        data["multiplexes"][0]["services"][0]["dls"].update(
            {"swap_artist_title": True, "now_playing": "priority"})
        self.project.write_text(json.dumps(data))
        (self.pad / "radio1" / "metadata_mode.txt").write_text("AUTO\n")
        icy = engine_mod.classify_streamtitle("Bohemian Rhapsody - Queen")
        with mock.patch.object(engine_mod, "fetch_icy", return_value=icy), \
             mock.patch.object(engine_mod, "record_history") as history:
            self.engine.tick()                 # starts the fetch
            self.engine.pollers["radio1 icy"].future.result(timeout=5)
            self.engine.tick()                 # picks up the result
        history.assert_called_once_with(1, "Queen", "Bohemian Rhapsody")
        self.assertIn("DL_PLUS_TAG=4 0 4", self.dls())
        self.assertTrue(self.dls().endswith("Queen - Bohemian Rhapsody\n"))
        auto = json.loads((self.pad / "radio1" / "auto_metadata.json").read_text())
        self.assertEqual((auto["artist"], auto["title"], auto["swapped"]), ("Queen", "Bohemian Rhapsody", True))
        self.assertEqual(self.engine.np_track[1], ("Queen", "Bohemian Rhapsody"))

    def test_swap_leaves_free_text_alone(self):
        text = engine_mod.classify_streamtitle("Live from the studio")
        self.assertEqual(engine_mod.swap_artist_title(text), text)
        self.assertEqual(engine_mod.swap_artist_title({"ok": False}), {"ok": False})

    def test_auto_station_does_not_fetch_in_manual_mode(self):
        self.engine.tick()
        self.assertEqual([k for k in self.engine.pollers], [])


if __name__ == "__main__":
    unittest.main()
