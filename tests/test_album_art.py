"""Album art lookup (core/album_art.py) and station art (core/station_art.py)."""
import concurrent.futures
import importlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests import core_alias  # noqa: F401

from core import album_art, images, station_art  # noqa: E402

engine_mod = importlib.import_module("app.scripts.odcc_metadata_engine")


def fake_convert(raw, width, height, fmt, letterbox=False):
    return f"{fmt}:{width}x{height}:{'box' if letterbox else 'fit'}:".encode() + raw


class Sync(concurrent.futures.Executor):
    """Runs each job at once, so a test needs no waiting."""
    def submit(self, fn, *args):
        f = concurrent.futures.Future()
        f.set_result(fn(*args))
        return f


ON = {"lookup": True, "slideshow": True}


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for p in (mock.patch.object(album_art, "PADROOT", self.root),
                  mock.patch.object(station_art, "PADROOT", self.root),
                  mock.patch.object(images, "convert", side_effect=fake_convert)):
            p.start()
            self.addCleanup(p.stop)
        (self.root / "radio1" / "slides").mkdir(parents=True)
        self.calls = []
        self.covers = {("Queen", "Bicycle"): b"COVER"}

    def lookup(self, provider, artist, title):
        self.calls.append((provider, artist, title))
        return self.covers.get((artist, title))

    def tracker(self):
        return album_art.Tracker(Sync(), lookup=self.lookup)

    def state(self):
        return album_art.read_state(1)


class TrackerTests(Base):
    def test_found_cover_goes_into_the_slideshow(self):
        t = self.tracker()
        t.update(1, ON, "itunes", "Queen", "Bicycle")
        self.assertEqual(self.state()["status"], "found")
        self.assertEqual(album_art.display_path(1).read_bytes(), b"jpeg:600x600:fit:COVER")
        self.assertEqual(album_art.slide_path(1).read_bytes(), b"jpeg:320x240:box:COVER")
        # Same song on later ticks: no second lookup.
        t.update(1, ON, "itunes", "Queen", "Bicycle")
        self.assertEqual(len(self.calls), 1)

    def test_new_song_takes_the_old_cover_off_air(self):
        t = self.tracker()
        t.update(1, ON, "itunes", "Queen", "Bicycle")
        t.update(1, ON, "itunes", "Nobody", "Unknown Song")
        self.assertEqual(self.state()["status"], "not_found")
        self.assertFalse(album_art.slide_path(1).exists())
        self.assertFalse(album_art.display_path(1).exists())

    def test_slideshow_checkbox_only_moves_the_slide(self):
        t = self.tracker()
        t.update(1, {"lookup": True, "slideshow": False}, "itunes", "Queen", "Bicycle")
        self.assertTrue(album_art.display_path(1).exists())
        self.assertFalse(album_art.slide_path(1).exists())
        t.update(1, ON, "itunes", "Queen", "Bicycle")
        self.assertTrue(album_art.slide_path(1).exists())
        self.assertEqual(len(self.calls), 1)

    def test_switching_off_removes_everything_but_station_art(self):
        logo = self.root / "radio1" / "slides" / "station-logo.png"
        logo.write_bytes(b"LOGO")
        t = self.tracker()
        t.update(1, ON, "itunes", "Queen", "Bicycle")
        t.update(1, {"lookup": False, "slideshow": False}, "itunes", "Queen", "Bicycle")
        for path in (album_art.slide_path(1), album_art.display_path(1), album_art.state_path(1)):
            self.assertFalse(path.exists())
        self.assertEqual(logo.read_bytes(), b"LOGO")

    def test_free_text_is_not_looked_up(self):
        t = self.tracker()
        t.update(1, ON, "itunes", "", "The Breakfast Show")
        self.assertEqual(self.state()["status"], "no_track")
        self.assertEqual(self.calls, [])

    def test_a_repeat_song_comes_from_the_cache(self):
        t = self.tracker()
        for song in (("Queen", "Bicycle"), ("Nobody", "Unknown Song"), ("Queen", "Bicycle")):
            t.update(1, ON, "itunes", *song)
        self.assertEqual(len(self.calls), 2)
        self.assertTrue(album_art.slide_path(1).exists())

    def test_provider_change_looks_up_again(self):
        t = self.tracker()
        t.update(1, ON, "itunes", "Queen", "Bicycle")
        t.update(1, ON, "deezer", "Queen", "Bicycle")
        self.assertEqual([c[0] for c in self.calls], ["itunes", "deezer"])

    def test_lookup_error_is_recorded(self):
        def boom(*a):
            raise OSError("network down")
        t = album_art.Tracker(Sync(), lookup=boom)
        t.update(1, ON, "itunes", "Queen", "Bicycle")
        self.assertEqual(self.state()["status"], "error")
        self.assertIn("network down", self.state()["error"])
        self.assertFalse(album_art.slide_path(1).exists())

    def test_has_art_only_for_the_song_playing_now(self):
        t = self.tracker()
        self.assertFalse(t.has_art(1))
        t.update(1, ON, "itunes", "Queen", "Bicycle")
        self.assertTrue(t.has_art(1))
        t.update(1, ON, "itunes", "Nobody", "Unknown Song")
        self.assertFalse(t.has_art(1))
        t.update(1, ON, "itunes", "", "The Breakfast Show")
        self.assertFalse(t.has_art(1))
        t.update(1, ON, "itunes", "Queen", "Bicycle")       # from the cache
        self.assertTrue(t.has_art(1))
        t.update(1, {"lookup": False, "slideshow": False}, "itunes", "Queen", "Bicycle")
        self.assertFalse(t.has_art(1))

    def test_first_update_clears_a_leftover_slide(self):
        album_art.slide_path(1).write_bytes(b"OLD")
        self.tracker().update(1, ON, "itunes", "", "")
        self.assertFalse(album_art.slide_path(1).exists())


class SettingsTests(unittest.TestCase):
    def test_provider_defaults_to_itunes(self):
        self.assertEqual(album_art.provider({}), "itunes")
        self.assertEqual(album_art.provider({"pad": {"album_art_provider": "bogus"}}), "itunes")
        self.assertEqual(album_art.provider({"pad": {"album_art_provider": "musicbrainz"}}), "musicbrainz")

    def test_slideshow_needs_lookup(self):
        s = {}
        album_art.set_station(s, False, True)
        self.assertEqual(album_art.station_settings(s), {"lookup": False, "slideshow": False})
        album_art.set_station(s, True, True)
        self.assertEqual(album_art.station_settings(s), {"lookup": True, "slideshow": True})

    def test_same_artist(self):
        self.assertTrue(album_art.same_artist("Beyonce", "Beyoncé"))
        self.assertTrue(album_art.same_artist("Calvin Harris feat. Rihanna", "Calvin Harris"))
        self.assertFalse(album_art.same_artist("Queen", "Metallica"))
        self.assertFalse(album_art.same_artist("", "Queen"))


class ProviderTests(unittest.TestCase):
    def fake_json(self, payload):
        return mock.patch.object(album_art, "_json", return_value=payload)

    def test_itunes_picks_the_matching_artist_at_600px(self):
        payload = {"results": [
            {"artistName": "Someone Else", "artworkUrl100": "https://x/a/100x100bb.jpg"},
            {"artistName": "Queen", "artworkUrl100": "https://x/b/100x100bb.jpg"}]}
        with self.fake_json(payload):
            self.assertEqual(album_art._itunes("Queen", "Bicycle"), ["https://x/b/600x600bb.jpg"])

    def test_deezer(self):
        payload = {"data": [{"artist": {"name": "Queen"}, "album": {"cover_big": "https://d/big.jpg"}}]}
        with self.fake_json(payload):
            self.assertEqual(album_art._deezer("Queen", "Bicycle"), ["https://d/big.jpg"])

    def test_musicbrainz_tries_releases_until_one_has_a_cover(self):
        payload = {"recordings": [{"artist-credit": [{"name": "Queen"}],
                                   "releases": [{"id": "r1"}, {"id": "r2"}]}]}
        with self.fake_json(payload):
            urls = album_art._musicbrainz("Queen", "Bicycle")
        self.assertEqual(urls, ["https://coverartarchive.org/release/r1/front-500",
                                "https://coverartarchive.org/release/r2/front-500"])

        def get(url, **kw):
            if "r1" in url:
                raise album_art.urllib.error.HTTPError(url, 404, "Not Found", {}, None)
            return b"IMG"
        with mock.patch.object(album_art, "LOOKUPS", {"musicbrainz": lambda a, t: urls}), \
                mock.patch.object(album_art, "_get", side_effect=get):
            self.assertEqual(album_art.find_cover("musicbrainz", "Queen", "Bicycle"), b"IMG")

    def test_no_match_is_no_cover(self):
        with self.fake_json({"results": [{"artistName": "Other", "artworkUrl100": "u"}]}):
            self.assertIsNone(album_art.find_cover("itunes", "Queen", "Bicycle"))


class StationArtTests(Base):
    def test_save_keeps_a_master_apart_from_the_slide(self):
        station_art.save(1, b"PIC")
        master = station_art.master_path(1)
        self.assertEqual(master.read_bytes(), b"png:1024x1024:fit:PIC")
        self.assertEqual(station_art.slide_path(1).read_bytes(), b"png:320x240:box:png:1024x1024:fit:PIC")
        self.assertEqual(station_art.current(1), master)
        # No temporary file is left in the slides folder for odr-padenc to pick up.
        self.assertEqual([p.name for p in (self.root / "radio1" / "slides").iterdir()], ["station-logo.png"])

    def test_older_installs_fall_back_to_the_slide(self):
        self.assertIsNone(station_art.current(1))
        station_art.slide_path(1).write_bytes(b"OLD")
        self.assertEqual(station_art.current(1), station_art.slide_path(1))
        self.assertIsNotNone(station_art.url_version(1))

    def test_url_for_the_service_tiles(self):
        self.assertIsNone(station_art.url(1))          # no art: the numbered tile
        self.assertIsNone(station_art.url(None))       # a service without a number yet
        station_art.save(1, b"PIC")
        self.assertEqual(station_art.url(1),
                         f"/api/station-art/1?v={station_art.url_version(1)}")


class EngineTests(Base):
    def test_engine_looks_up_the_manual_song_with_the_chosen_provider(self):
        project = self.root / "project.json"
        project.write_text(json.dumps({"pad": {"album_art_provider": "deezer"}, "multiplexes": [{"id": "a", "services": [
            {"name": "One", "number": 1, "encoder": {"source_url": "http://stream"},
             "sls": {"album_art": True, "album_art_slideshow": True}}]}]}))
        d = self.root / "radio1"
        (d / "metadata_mode.txt").write_text("MANUAL\n")
        (d / "metadata.json").write_text(json.dumps({"artist": "Queen", "title": "Bicycle"}))
        for p in (mock.patch.object(engine_mod, "PADROOT", self.root),
                  mock.patch.object(engine_mod, "PROJECT", project),
                  mock.patch.object(engine_mod, "STATE", self.root / "state.json"),
                  mock.patch.object(engine_mod, "LOG", self.root / "engine.log")):
            p.start()
            self.addCleanup(p.stop)
        engine = engine_mod.Engine()
        engine.pool.shutdown()
        engine.pool = Sync()
        engine.album_art = album_art.Tracker(engine.pool, lookup=self.lookup)
        engine.tick()
        engine.tick()
        self.assertEqual(self.calls, [("deezer", "Queen", "Bicycle")])
        self.assertEqual(album_art.slide_path(1).read_bytes(), b"jpeg:320x240:box:COVER")

    def test_now_playing_waits_for_album_art_when_asked(self):
        project = self.root / "project.json"
        project.write_text(json.dumps({"multiplexes": [{"id": "a", "services": [
            {"name": "One", "number": 1, "encoder": {"source_url": "http://stream"},
             "sls": {"album_art": True},
             "dls": {"now_playing": "priority", "now_playing_needs_art": True, "lines": ["Line A"]}}]}]}))
        (self.root / "radio1" / "metadata_mode.txt").write_text("AUTO\n")
        for p in (mock.patch.object(engine_mod, "PADROOT", self.root),
                  mock.patch.object(engine_mod, "PROJECT", project),
                  mock.patch.object(engine_mod, "STATE", self.root / "state.json"),
                  mock.patch.object(engine_mod, "LOG", self.root / "engine.log"),
                  mock.patch.object(engine_mod, "record_history")):
            p.start()
            self.addCleanup(p.stop)
        engine = engine_mod.Engine()
        engine.pool.shutdown()
        engine.pool = Sync()
        engine.album_art = album_art.Tracker(engine.pool, lookup=self.lookup)
        dls = self.root / "radio1" / "dls.txt"

        def play(streamtitle):
            icy = engine_mod.classify_streamtitle(streamtitle)
            with mock.patch.object(engine_mod, "fetch_icy", return_value=icy):
                for p in engine.pollers.values():
                    p.next_due = 0          # fetch again now
                engine.tick()               # fetches the title
                engine.tick()               # takes it up
            return dls.read_text()

        self.assertTrue(play("Queen - Bicycle").endswith("Queen - Bicycle\n"))
        self.assertEqual(play("Nobody - Unknown Song"), "Line A\n")
        self.assertEqual(play("The Breakfast Show"), "Line A\n")


if __name__ == "__main__":
    unittest.main()
