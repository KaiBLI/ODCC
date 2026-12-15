"""Timeshift (core/timeshift.py): frames, HLS, the chunk store, the player's switching, the
recorder, the supervisor programs and the metadata engine's delayed titles."""
import importlib
import io
import json
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

from tests import core_alias  # noqa: F401

from core import audioenc_config, timeshift as ts  # noqa: E402

engine_mod = importlib.import_module("app.scripts.odcc_metadata_engine")

MP3_LEN = 417                        # MPEG-1 layer III, 128 kbps, 44.1 kHz, no padding
MP3_SECS = 1152 / 44100


def mp3_frame(fill=0):
    return bytes([0xFF, 0xFB, 0x90, 0x00]) + bytes([fill]) * (MP3_LEN - 4)


def adts_frame(length=200, sf=3, blocks=1, fill=0x11):
    ch = 2
    h = bytes([0xFF, 0xF1, (1 << 6) | (sf << 2) | (ch >> 2), ((ch & 3) << 6) | ((length >> 11) & 3),
               (length >> 3) & 0xFF, ((length & 7) << 5) | 0x1F, 0xFC | (blocks - 1)])
    return h + bytes([fill]) * (length - 7)


def ts_packets(es, pid=0x100, sid=0xC0):
    """es wrapped in one PES, cut into 188-byte TS packets (stuffing via the adaptation field)."""
    pes = b"\x00\x00\x01" + bytes([sid]) + b"\x00\x00" + b"\x80\x80\x05" + b"\x21\x00\x01\x00\x01" + es
    out, first = bytearray(), True
    while pes:
        head = bytes([0x47, (0x40 if first else 0) | (pid >> 8), pid & 0xFF])
        room = 184
        if len(pes) >= room:
            out += head + b"\x10" + pes[:room]
            pes = pes[room:]
        else:
            stuff = room - len(pes) - 1
            af = bytes([stuff]) + (b"\x00" + b"\xFF" * (stuff - 1) if stuff else b"")
            out += head + b"\x30" + af + pes
            pes = b""
        first = False
    return bytes(out)


class FrameTests(unittest.TestCase):
    def test_mp3_frames_after_junk_and_in_pieces(self):
        data = b"junk\xff\x00" + mp3_frame(1) + mp3_frame(2) + mp3_frame(3) + mp3_frame(4)
        p, out = ts.FrameParser(), []
        for i in range(0, len(data), 100):
            out += p.feed(data[i:i + 100])
        self.assertEqual([f[4] for f, _ in out], [1, 2, 3])    # the last waits for the next header
        self.assertAlmostEqual(out[0][1], MP3_SECS)
        self.assertEqual(p.kind, "mp3")

    def test_adts_frames_and_id3_skipped(self):
        id3 = b"ID3\x04\x00\x00\x00\x00\x00\x05" + b"abcde"
        p = ts.FrameParser()
        out = p.feed(id3 + adts_frame() + adts_frame(blocks=2) + adts_frame())
        self.assertEqual(len(out), 2)
        self.assertAlmostEqual(out[0][1], 1024 / 48000)
        self.assertAlmostEqual(out[1][1], 2048 / 48000)
        self.assertEqual(p.kind, "aac")

    def test_ts_demux_keeps_only_the_audio_stream(self):
        es = adts_frame() * 3
        data = ts_packets(b"\x00" * 50, pid=0x200, sid=0xBD) + ts_packets(es)
        self.assertTrue(ts.looks_like_ts(data))
        d = ts.TSDemux()
        self.assertEqual(d.feed(data[:300]) + d.feed(data[300:]), es)


class PlaylistTests(unittest.TestCase):
    def test_master_and_media(self):
        m = ts.parse_playlist("#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=48000\nlow.m3u8\n"
                              "#EXT-X-STREAM-INF:BANDWIDTH=96000\nhi.m3u8\n", "http://h/a/master.m3u8")
        self.assertEqual(max(m["variants"])[1], "http://h/a/hi.m3u8")
        p = ts.parse_playlist("#EXTM3U\n#EXT-X-TARGETDURATION:6\n#EXT-X-MEDIA-SEQUENCE:41\n"
                              "#EXTINF:6.4, x\ns41.ts\n#EXTINF:6.4,\ns42.ts\n", "http://h/a/hi.m3u8")
        self.assertEqual([(s, u) for s, u, _ in p["segments"]], [(41, "http://h/a/s41.ts"), (42, "http://h/a/s42.ts")])
        self.assertEqual(p["target"], 6.0)

    def test_encrypted_is_refused(self):
        with self.assertRaises(ValueError):
            ts.parse_playlist("#EXTM3U\n#EXT-X-KEY:METHOD=AES-128,URI=\"k\"\n", "http://h/")


class SettingsTests(unittest.TestCase):
    def test_normalize(self):
        self.assertEqual(ts.normalize(True, "8", "30", "immediate", ""),
                         {"enabled": True, "delay_minutes": 510, "switch": "immediate", "buffer_dir": ""})
        self.assertEqual(ts.normalize(False, "", "", "top_of_hour", "")["delay_minutes"], 0)
        for bad in ((True, "", "", "top_of_hour", ""), (True, "73", "0", "top_of_hour", ""),
                    (True, "x", "0", "top_of_hour", ""), (True, "8", "0", "later", ""),
                    (True, "8", "0", "top_of_hour", "relative/dir"), (True, "8", "0", "top_of_hour", "/a/../b")):
            with self.assertRaises(ValueError, msg=bad):
                ts.normalize(*bad)

    def test_active_needs_an_http_source(self):
        s = {"timeshift": {"enabled": True, "delay_minutes": 480}, "encoder": {"source_url": "http://x/s"}}
        self.assertTrue(ts.active(s))
        self.assertFalse(ts.active({**s, "encoder": {"source_url": "/tmp/a.wav"}}))
        self.assertFalse(ts.active({**s, "encoder": {"source_url": "http://x", "external": True}}))
        self.assertFalse(ts.active({**s, "timeshift": {"enabled": False, "delay_minutes": 480}}))
        self.assertEqual(ts.station_dir({}, 4), Path("/home/odr/timeshift/radio4"))
        self.assertEqual(ts.station_dir({"timeshift": {"buffer_dir": "/data/ts"}}, 4), Path("/data/ts/radio4"))


class Clock:
    def __init__(self, t=1_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


class StoreTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name) / "radio1"
        self.clock = Clock()

    def store(self, **kw):
        s = ts.Store(self.dir, clock=self.clock, min_free=kw.get("min_free", 0))
        self.addCleanup(s.close)
        return s

    def record(self, store, seconds, real_time=True):
        """seconds of MP3 frames, the clock moving with them (or not, for a burst)."""
        n = int(seconds / MP3_SECS)
        for _ in range(n):
            store.add_frame(mp3_frame(), MP3_SECS, "mp3")
            if real_time:
                self.clock.t += MP3_SECS

    def test_chunks_of_ten_seconds_survive_a_restart(self):
        s = self.store()
        self.record(s, 35)
        s.close()
        chunks = ts.scan_chunks(self.dir)
        self.assertEqual(len(chunks), 4)
        self.assertTrue(all(abs(c.dur - 10) < 0.1 for c in chunks[:3]))
        self.assertAlmostEqual(chunks[1].start, chunks[0].end, places=3)
        self.assertEqual(chunks[0].size, chunks[0].path.stat().st_size)
        again = self.store()
        self.assertEqual(len(again.snapshot()), 4)
        self.assertEqual(ts.runs(again.snapshot()), [[chunks[0].start, chunks[-1].end]])

    def test_a_long_break_splits_the_recording_a_reconnect_does_not(self):
        s = self.store()
        self.record(s, 20)
        s.begin_session()
        self.clock.t += 5                       # quick reconnect: joined
        self.record(s, 20)
        s.begin_session()
        self.clock.t += 120                     # the server was down
        self.record(s, 20)
        s.close()
        r = ts.runs(s.snapshot())
        self.assertEqual(len(r), 2)
        self.assertGreater(r[1][0] - r[0][1], 100)

    def test_a_slow_source_catches_up_without_a_break(self):
        s = self.store()
        for _ in range(12):                    # 12 x 10 s of audio over 12 x 20 s
            self.record(s, 10, real_time=False)
            self.clock.t += 20
        s.close()
        self.assertEqual(len(ts.runs(s.snapshot())), 1)
        self.assertLess(abs(s.snapshot()[-1].end - self.clock.t), 40)

    def test_titles_are_stamped_with_the_audio_time(self):
        s = self.store()
        self.record(s, 12)
        s.add_title("Queen - Bicycle")
        t = s.head
        self.record(s, 12)
        s.add_title("Queen - Bicycle")        # the same again: ignored
        s.add_title("Abba - Waterloo")
        self.assertEqual(s.title_at(t - 1), "")
        self.assertEqual(s.title_at(t + 1), "Queen - Bicycle")
        self.assertEqual(s.title_at(self.clock.t + 1), "Abba - Waterloo")
        s.close()
        self.assertEqual(len(self.store().titles), 2)

    def test_prune_and_low_disk(self):
        s = self.store()
        self.record(s, 40)
        s.close()
        first = s.snapshot()[0]
        s.prune(first.end + 1)
        self.assertFalse(first.path.exists())
        low = self.store(min_free=1 << 62)
        self.record(low, 15)
        self.assertTrue(low.disk_low)
        self.assertEqual(len(low.snapshot()), 3)      # nothing new on disk...
        self.assertTrue(low.live)                     # ...but live still plays

    def test_hls_resume_continues_the_timeline_exactly(self):
        s = self.store()
        self.record(s, 25)
        end = s.head
        s.pause()                               # the connection dropped
        self.clock.t += 40                      # 40 s reconnecting...
        self.record(s, 40, real_time=False)     # ...then the missed segments in one burst
        s.close()
        chunks = s.snapshot()
        self.assertEqual(len(ts.runs(chunks, bridge=0.01)), 1)  # not even a small gap
        self.assertAlmostEqual(chunks[-1].end, end + 40, delta=0.1)

    def test_ready_needs_an_unbroken_recording_reaching_now(self):
        s = self.store()
        self.record(s, 300)
        chunks = s.snapshot()
        self.assertTrue(ts.ready(chunks, self.clock.t, 200))
        self.assertFalse(ts.ready(chunks, self.clock.t, 400))
        self.assertFalse(ts.ready(chunks, self.clock.t + 3600, 200))    # not recording any more


def make_chunks(directory, start, end, step=10.0, size=1600, skip=()):
    directory.mkdir(parents=True, exist_ok=True)
    t = start
    while t < end:
        if not any(a <= t < b for a, b in skip):
            (directory / ts.chunk_name(t, step, "mp3")).write_bytes(b"\x00" * size)
        t += step


class PlayerTests(unittest.TestCase):
    """Chunks on disk up to "now"; the player decides at chunk boundaries."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name) / "radio1"
        # 12:00:20 local time, so the top of the hour is a known way off
        self.now = datetime.now().astimezone().replace(hour=12, minute=0, second=20, microsecond=0).timestamp()
        self.clock, self.mono = Clock(self.now), Clock(0.0)
        self.cfg = {"enabled": True, "delay_minutes": 60, "switch": "immediate", "buffer_dir": ""}

    def player(self, resume=False):
        self.store = ts.Store(self.dir, clock=self.clock, min_free=0)
        p = ts.Player(self.store, lambda: self.cfg, clock=self.clock, mono=self.mono, resume=resume,
                      log=lambda m: None)
        self.addCleanup(lambda: p.fh and p.fh.close())     # Windows won't delete an open file
        return p

    def run_for(self, p, seconds, grow=True):
        """Advance both clocks in 1 s steps; the recording keeps growing (a new chunk every 10 s)."""
        for _ in range(int(seconds)):
            self.clock.t += 1
            self.mono.t += 1
            if grow:
                last = self.store.snapshot()[-1]
                if self.clock.t - last.end >= 10:
                    with self.store.lock:
                        path = self.dir / ts.chunk_name(last.end, 10, "mp3")
                        path.write_bytes(b"\x00" * 1600)
                        self.store.chunks.append(ts.Chunk(last.end, 10, 1600, path))
                        self.store.head = last.end + 10
            p.step()

    def test_plays_live_until_the_delay_is_covered_then_cuts_over(self):
        make_chunks(self.dir, self.now - 1800, self.now)          # 30 min recorded, 60 wanted
        p = self.player()
        self.run_for(p, 5)
        self.assertEqual(p.mode, "live")
        self.assertIn("building up", p.reason)
        self.run_for(p, 1830)
        self.assertEqual(p.mode, "timeshift")
        self.assertLess(abs(p.delay_now() - 3600), 30)

    def test_top_of_the_hour_waits_for_the_hour(self):
        self.cfg["switch"] = "top_of_hour"
        make_chunks(self.dir, self.now - 7200, self.now)
        p = self.player()
        self.run_for(p, 5)
        self.assertEqual(p.mode, "live")
        top = ts.next_top_of_hour(self.now)
        self.assertEqual(p.pending, top)
        self.run_for(p, top - self.clock.t - 5)
        self.assertEqual(p.mode, "live")
        self.run_for(p, 15)
        self.assertEqual(p.mode, "timeshift")
        self.assertLess(abs(p.delay_now() - 3600), 30)

    def test_a_quick_restart_resumes_without_waiting_for_the_hour(self):
        self.cfg["switch"] = "top_of_hour"
        make_chunks(self.dir, self.now - 7200, self.now)
        p = self.player(resume=True)
        self.run_for(p, 2)
        self.assertEqual(p.mode, "timeshift")

    def test_after_a_reboot_plays_live_until_regrown(self):
        # 2 h recorded up to 3 minutes ago: the process was down (a reboot) since then.
        make_chunks(self.dir, self.now - 7200, self.now - 180)
        p = self.player()
        self.assertEqual(p.store.breaks, [self.now])                 # noted, and kept on disk
        self.assertEqual(json.loads((self.dir / "breaks.json").read_text()), [self.now])
        self.run_for(p, 30)
        self.assertEqual(p.mode, "live")
        self.assertIsNotNone(p.store.chunk_at(self.now - 3600))   # the old audio is still there
        self.assertIn("building up", p.reason)

    def test_a_quick_restart_is_not_a_break(self):
        make_chunks(self.dir, self.now - 7200, self.now - 20)
        p = self.player()
        self.assertEqual(p.store.breaks, [])
        self.run_for(p, 30)
        self.assertEqual(p.mode, "timeshift")

    def test_reconnect_gaps_dont_hold_the_timeshift_back(self):
        # Gaps from reconnects (the process kept running) are not breaks: no waiting.
        make_chunks(self.dir, self.now - 7200, self.now,
                    skip=[(self.now - 3000, self.now - 2900), (self.now - 600, self.now - 540)])
        p = self.player()
        self.run_for(p, 3)
        self.assertEqual(p.mode, "timeshift")

    def test_a_gap_reached_in_playback_is_filled_live_then_the_delay_resumes(self):
        make_chunks(self.dir, self.now - 7200, self.now)
        p = self.player()
        self.run_for(p, 3)
        self.assertEqual(p.mode, "timeshift")
        # The recorder lost the source for a while after the cut-over: playback reaches that gap.
        pos = p.position()
        with self.store.lock:
            self.store.chunks = [c for c in self.store.chunks if not pos + 15 < c.start < pos + 200]
        self.run_for(p, 30)
        self.assertEqual(p.mode, "fill")
        self.assertIn("gap", p.reason)
        self.assertIsNone(p.delay_now())
        self.run_for(p, 200)
        self.assertEqual(p.mode, "timeshift")
        self.assertLess(abs(p.delay_now() - 3600), 12)              # the delay as set

    def test_a_quick_restart_in_a_gap_fills_live_until_the_recording(self):
        make_chunks(self.dir, self.now - 7200, self.now, skip=[(self.now - 3610, self.now - 3500)])
        p = self.player(resume=True)
        self.run_for(p, 5)
        self.assertEqual(p.mode, "fill")
        self.run_for(p, 120)
        self.assertEqual(p.mode, "timeshift")
        self.assertLess(abs(p.delay_now() - 3600), 12)

    def test_a_shorter_delay_jumps_forward(self):
        make_chunks(self.dir, self.now - 7200, self.now)
        p = self.player()
        self.run_for(p, 3)
        self.cfg["delay_minutes"] = 30
        self.run_for(p, 15)
        self.assertEqual(p.mode, "timeshift")
        self.assertLess(abs(p.delay_now() - 1800), 30)

    def test_a_longer_delay_waits_until_recorded_then_jumps_back(self):
        make_chunks(self.dir, self.now - 4500, self.now)          # 75 min recorded
        p = self.player()
        self.run_for(p, 3)
        self.assertEqual(p.mode, "timeshift")
        self.cfg["delay_minutes"] = 90
        self.run_for(p, 30)
        self.assertLess(abs(p.delay_now() - 3600), 60)            # still the old delay
        self.assertIn("longer delay", p.reason)
        self.run_for(p, 930)                                      # now 90 min are recorded
        self.assertLess(abs(p.delay_now() - 5400), 30)

    def test_retention_keeps_the_delay_plus_the_margin(self):
        make_chunks(self.dir, self.now - 7200, self.now)
        p = self.player()
        self.run_for(p, 3, grow=False)
        self.assertEqual(ts.retention_start(p, self.clock.t), self.clock.t - 3600 - ts.MARGIN_SECONDS)

    def test_clients_get_the_bytes_and_the_title_follows_the_delay(self):
        import queue
        make_chunks(self.dir, self.now - 7200, self.now)
        p = self.player()
        self.store.titles = [(self.now - 4000, "Old - Song"), (self.now - 100, "New - Song")]
        q = queue.Queue()
        p.subscribe(q)
        self.run_for(p, 3)
        self.assertEqual(p.now_playing()["title"], "Old - Song")
        got = 0
        while not q.empty():
            got += len(q.get_nowait())
        self.assertGreater(got, 160 * 3)


class FakeResponse(io.BytesIO):
    def __init__(self, data, headers=None, url=""):
        super().__init__(data)
        self.headers, self.url = headers or {}, url

    def geturl(self):
        return self.url


class RecorderTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = ts.Store(Path(tmp.name) / "radio1", min_free=0)
        self.addCleanup(self.store.close)

    def test_icy_stream_audio_and_titles(self):
        metaint = 1000
        audio = b"".join(mp3_frame() for _ in range(10))
        title = b"StreamTitle='Queen - Bicycle';"
        meta = bytes([2]) + title.ljust(32, b"\x00")
        body = bytearray()
        for i in range(0, len(audio), metaint):
            body += audio[i:i + metaint]
            if len(audio[i:i + metaint]) == metaint:
                body += meta if i == 0 else b"\x00"
        rec = ts.Recorder(self.store, lambda: "http://s/x.mp3", log=lambda m: None,
                          opener=lambda url, headers=None, timeout=15: FakeResponse(bytes(body), {"icy-metaint": str(metaint)}))
        rec._pump("http://s/x.mp3")
        self.assertEqual(self.store.frames_in, 9)
        self.assertEqual(self.store.titles[0][1], "Queen - Bicycle")
        self.assertEqual(rec.state, "recording")
        self.assertEqual(self.store.kind, "mp3")

    def hls(self, first_seq, count, last=None):
        seg = ts_packets(adts_frame() * 4)
        names = [f"s{first_seq + i}.ts" for i in range(count)]
        playlist = (f"#EXTM3U\n#EXT-X-TARGETDURATION:6\n#EXT-X-MEDIA-SEQUENCE:{first_seq}\n"
                    + "".join(f"#EXTINF:6.4,\n{n}\n" for n in names) + "#EXT-X-ENDLIST\n").encode()
        pages = {"http://h/v.m3u8": playlist, **{f"http://h/{n}": seg for n in names}}
        opened, logs = [], []

        def opener(url, headers=None, timeout=15):
            opened.append(url)
            ctype = "application/vnd.apple.mpegurl" if url.endswith(".m3u8") else "video/mp2t"
            return FakeResponse(pages[url], {"Content-Type": ctype}, url)

        rec = ts.Recorder(self.store, lambda: "http://h/v.m3u8", log=logs.append, opener=opener)
        rec.hls_last = last
        return rec, opened, logs

    def test_hls_reconnect_carries_on_from_the_last_segment(self):
        rec, opened, logs = self.hls(7, 5, last=8)
        self.store.next_start = 123.0             # where the timeline stopped
        self.store.pause()
        rec._pump("http://h/v.m3u8")
        self.assertEqual(opened[1:], ["http://h/s9.ts", "http://h/s10.ts", "http://h/s11.ts"])
        self.assertEqual(rec.hls_last, 11)
        self.assertIn("carried on from segment 9", logs[0])
        self.assertEqual(self.store.snapshot()[0].start if self.store.snapshot() else self.store.cur[1], 123.0)

    def test_hls_reconnect_after_the_segments_are_gone_is_a_gap(self):
        rec, opened, logs = self.hls(20, 5, last=8)
        rec._pump("http://h/v.m3u8")
        self.assertEqual(opened[1:], ["http://h/s22.ts", "http://h/s23.ts", "http://h/s24.ts"])
        self.assertIn("no longer in the playlist", logs[0])

    def test_hls_master_then_segments(self):
        seg = ts_packets(adts_frame() * 4)
        pages = {
            "http://h/m.m3u8": b"#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=96000\nv.m3u8\n",
            "http://h/v.m3u8": (b"#EXTM3U\n#EXT-X-TARGETDURATION:6\n#EXT-X-MEDIA-SEQUENCE:7\n"
                                b"#EXTINF:6.4,\na.ts\n#EXTINF:6.4,\nb.ts\n#EXT-X-ENDLIST\n"),
            "http://h/a.ts": seg, "http://h/b.ts": seg,
        }
        opened = []

        def opener(url, headers=None, timeout=15):
            opened.append(url)
            ctype = "application/vnd.apple.mpegurl" if url.endswith(".m3u8") else "video/mp2t"
            return FakeResponse(pages[url], {"Content-Type": ctype}, url)

        rec = ts.Recorder(self.store, lambda: "http://h/m.m3u8", log=lambda m: None, opener=opener)
        rec._pump("http://h/m.m3u8")
        self.assertEqual(opened, ["http://h/m.m3u8", "http://h/v.m3u8", "http://h/a.ts", "http://h/b.ts"])
        self.assertEqual(self.store.kind, "aac")
        self.assertEqual(self.store.frames_in, 7)       # 8 frames; the last waits for a next header
        self.assertEqual(rec.source_kind, "hls")


class SupervisorTests(unittest.TestCase):
    def project(self, enabled):
        return {"multiplexes": [{"id": "a", "services": [{
            "name": "Absolute", "number": 3, "bitrate": 96, "protection": 3,
            "encoder": {"source_url": "http://live-absolute.sharp-stream.com/absoluteradio.mp3",
                        "stream_key": True},
            "timeshift": {"enabled": enabled, "delay_minutes": 480, "switch": "top_of_hour"}}]}]}

    def test_timeshifted_encoder_reads_the_player_and_the_recorder_is_a_program(self):
        with mock.patch.object(audioenc_config, "require_valid_services", lambda p: None):
            conf = audioenc_config.generate_supervisor_config(self.project(True))
        self.assertIn("[program:odcc-timeshift-radio3]", conf)
        self.assertIn("scripts/odcc_timeshift.py 3", conf)
        encoder = next(line for line in conf.splitlines()
                       if line.startswith("command=") and "odr-audioenc" in line)
        self.assertIn("-v http://127.0.0.1:19003/radio3", encoder)
        self.assertNotIn("odcc_streamkey", encoder)     # the recorder fetches the key

    def test_off_reads_the_source(self):
        conf = audioenc_config.generate_supervisor_config(self.project(False))
        self.assertNotIn("odcc-timeshift", conf)
        self.assertIn("odcc_streamkey", conf)


class EngineTests(unittest.TestCase):
    def test_title_comes_from_the_timeshift_player(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        d = Path(tmp.name)
        (d / "radio1").mkdir()
        import time
        (d / "now.json").write_text(json.dumps({"mode": "timeshift", "title": "Bicycle - Queen",
                                                "updated": time.time()}))
        with mock.patch.object(engine_mod, "PADROOT", d), \
                mock.patch.object(engine_mod, "record_history") as history:
            state = engine_mod.timeshift_job(1, "One", str(d), swap=True)
        self.assertEqual((state["artist"], state["title"]), ("Queen", "Bicycle"))
        self.assertEqual(state["timeshift"], "timeshift")
        history.assert_called_once_with(1, "Queen", "Bicycle")
        (d / "now.json").write_text(json.dumps({"mode": "live", "title": "", "updated": time.time()}))
        with mock.patch.object(engine_mod, "PADROOT", d):
            self.assertFalse(engine_mod.timeshift_job(1, "One", str(d))["ok"])


if __name__ == "__main__":
    unittest.main()
