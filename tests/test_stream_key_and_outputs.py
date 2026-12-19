"""Bauer stream keys, supervisor % escaping, and the optional ETI TCP / ZMQ metadata outputs."""
import re
import shlex
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests import core_alias  # noqa: F401

from core import audioenc_config  # noqa: E402
from core.dabmux import generate_dabmux  # noqa: E402
from core.ensembles import ensemble_errors  # noqa: E402

SCRIPT = Path(__file__).resolve().parent.parent / "app" / "tools" / "odcc_streamkey.sh"
BAUER = "http://edge-bauerabsolute-05-gos2.sharp-stream.com/absolute80s.mp3"


def _service(number, url, **enc):
    return {"name": f"S{number}", "number": number, "service_id": f"0x{0xC000 + number:x}",
            "bitrate": 80, "protection": 3, "zmq_port": 11000 + number, "broadcast_mode": "dab",
            "encoder": {"source_url": url, "codec": "mp2", "bitrate": 80, "channels": 1,
                        "stereo_mode": "mono", **enc}}


class StreamKeyUrlTests(unittest.TestCase):
    def test_adds_or_replaces_the_key(self):
        self.assertEqual(audioenc_config.stream_key_url(BAUER, 1700000000),
                         BAUER + "?aw_0_1st.skey=1700000000")
        self.assertEqual(audioenc_config.stream_key_url(BAUER + "?ref=RF", 5), BAUER + "?ref=RF&aw_0_1st.skey=5")
        self.assertEqual(audioenc_config.stream_key_url(BAUER + "?aw_0_1st.skey=123&x=1", 5),
                         BAUER + "?aw_0_1st.skey=5&x=1")

    @unittest.skipUnless(shutil.which("bash"), "no bash")
    def test_script_builds_the_same_url(self):
        out = subprocess.run(["bash", str(SCRIPT), "-u", BAUER + "?aw_0_1st.skey="],
                             capture_output=True, text=True, check=True).stdout
        self.assertRegex(out, r"^" + re.escape(BAUER) + r"\?aw_0_1st\.skey=\d{10}\n$")


PLS = ("[playlist]\r\nNumberOfEntries=1\r\n"
       "File1=http://live-kiss.sharp-stream.com/kissnational.mp3?aw_0_1st.skey=K3y99&aw_0_1st.playerid=x\r\n")


class HarvestTests(unittest.TestCase):
    def setUp(self):
        audioenc_config._keys.clear()

    def test_parse_skey(self):
        self.assertEqual(audioenc_config.parse_skey(PLS), "K3y99")
        self.assertIsNone(audioenc_config.parse_skey("File1=http://x/kissnational.mp3\n"))

    def test_harvest_url_setting(self):
        self.assertEqual(audioenc_config.harvest_url({}), audioenc_config.DEFAULT_HARVEST_URL)
        self.assertEqual(audioenc_config.harvest_url({"bauer": {"harvest_url": " http://h/x.pls "}}), "http://h/x.pls")

    def test_key_is_reused_then_kept_when_a_fetch_fails(self):
        keys = iter(["A", audioenc_config.StreamKeyError("down"), "C"])

        def fetch(url):
            k = next(keys)
            if isinstance(k, Exception):
                raise k
            return k
        with mock.patch.object(audioenc_config, "fetch_skey", side_effect=fetch) as f:
            self.assertEqual(audioenc_config.harvested_key("u", now=0), "A")
            self.assertEqual(audioenc_config.harvested_key("u", now=100), "A")    # cached
            self.assertEqual(f.call_count, 1)
            self.assertEqual(audioenc_config.harvested_key("u", now=400), "A")    # fetch failed: last key
            self.assertEqual(audioenc_config.harvested_key("u", now=800), "C")

    def test_no_key_ever_is_an_error(self):
        with mock.patch.object(audioenc_config, "fetch_skey", side_effect=audioenc_config.StreamKeyError("x")):
            with self.assertRaises(audioenc_config.StreamKeyError):
                audioenc_config.harvested_key("u2", now=0)

    def test_config_uses_the_projects_harvest_url(self):
        project = {"bauer": {"harvest_url": "http://h/b.pls?station=x"},
                   "multiplexes": [{"id": "a", "services": [_service(1, BAUER, stream_key=True)]}]}
        conf = audioenc_config.generate_supervisor_config(project)
        line = next(l for l in conf.splitlines() if l.startswith("command="))
        self.assertIn("-H 'http://h/b.pls?station=x')\"", shlex.split(line[len("command="):])[2])

    @unittest.skipUnless(shutil.which("bash") and shutil.which("curl"), "no bash/curl")
    def test_script_harvests_the_key(self):
        with tempfile.TemporaryDirectory() as d:
            pls = Path(d) / "b.pls"
            pls.write_bytes(PLS.encode())
            run = lambda url: subprocess.run(["bash", str(SCRIPT), "-u", BAUER + "?aw_0_1st.skey=", "-H", url],
                                             capture_output=True, text=True)
            out = run(pls.as_uri())
            self.assertEqual(out.stdout, BAUER + "?aw_0_1st.skey=K3y99\n")
            # The playlist gone: the last key fetched is used again.
            again = run((Path(d) / "gone.pls").as_uri())
            self.assertEqual((again.returncode, again.stdout), (0, BAUER + "?aw_0_1st.skey=K3y99\n"))
            self.assertIn("WARNING", again.stderr)


class EncoderCommandTests(unittest.TestCase):
    def test_stream_key_builds_the_url_at_each_start(self):
        cmd = audioenc_config.audioenc_command(_service(1, BAUER, stream_key=True), 1)
        argv = shlex.split(cmd)  # how supervisor splits command=
        self.assertEqual(argv[:2], ["/bin/sh", "-c"])
        inner = argv[2]
        self.assertTrue(inner.startswith("exec /usr/bin/odr-audioenc -v "))
        self.assertIn(f'"$(/bin/bash {audioenc_config.STREAM_KEY_SCRIPT} -u {BAUER} '
                      f'-H \'{audioenc_config.DEFAULT_HARVEST_URL}\')"', inner)
        self.assertIn("-o tcp://127.0.0.1:11001", inner)

    def test_stream_key_wraps_the_limiter(self):
        cmd = audioenc_config.audioenc_command(_service(1, BAUER, stream_key=True, limiter_enabled=True), 1)
        inner = shlex.split(cmd)[2]
        # The limiter wrapper still gets /usr/bin/odr-audioenc right after "--".
        self.assertRegex(inner, r"^exec /usr/bin/python3 \S+odcc_audio_limiter_wrapper\.py --radio 1 -- "
                                r"/usr/bin/odr-audioenc -v ")

    def test_without_stream_key_nothing_changes(self):
        cmd = audioenc_config.audioenc_command(_service(1, BAUER), 1)
        self.assertTrue(cmd.startswith("/usr/bin/odr-audioenc -v " + BAUER + " "))

    def test_percent_is_escaped_for_supervisor(self):
        url = "http://as-hls-ww-live.akamaized.net/x/bbc_radio_one-audio%3d96000.norewind.m3u8"
        project = {"multiplexes": [{"id": "a", "services": [_service(1, url)]}], "next_service_number": 2}
        conf = audioenc_config.generate_supervisor_config(project)
        line = next(l for l in conf.splitlines() if l.startswith("command="))
        self.assertIn("audio%%3d96000", line)
        self.assertNotRegex(line, r"(?<!%)%(?!%)")


class FileSourceTests(unittest.TestCase):
    def args(self, url, **enc):
        return shlex.split(audioenc_config.audioenc_command(_service(50, url, **enc), 50))

    def test_plain_path_is_given_to_vlc_as_a_file_url(self):
        args = self.args("/home/odr/encoder-clips/BBC7 Promo.mp2", input_type="file")
        self.assertEqual(args[args.index("-v") + 1], "file:///home/odr/encoder-clips/BBC7%20Promo.mp2")
        self.assertNotIn("-L", args)

    def test_loop_repeats_the_file_in_vlc(self):
        args = self.args("file:///home/odr/encoder-clips/BBC7Promo.mp2", loop=True)
        self.assertEqual(args[args.index("-v") + 1], "file:///home/odr/encoder-clips/BBC7Promo.mp2")
        self.assertEqual(args[args.index("-L") + 1], "--input-repeat=65535")

    def test_looped_wav_goes_through_vlc_not_read_directly(self):
        args = self.args("/home/odr/encoder-clips/promo.wav", loop=True)
        self.assertNotIn("-i", args)
        self.assertEqual(args[args.index("-v") + 1], "file:///home/odr/encoder-clips/promo.wav")
        self.assertIn("-L", args)

    def test_a_wav_without_loop_is_still_read_directly(self):
        args = self.args("/home/odr/encoder-clips/promo.wav")
        self.assertEqual(args[args.index("-i") + 1], "/home/odr/encoder-clips/promo.wav")

    def test_loop_is_ignored_for_streams(self):
        args = self.args("http://example.com/live.mp3", loop=True)
        self.assertNotIn("-L", args)

    def test_preview_matches(self):
        from core.audioenc_config import vlc_args
        self.assertEqual(vlc_args("/a/b.mp2", 3000, True),
                         ["-v", "file:///a/b.mp2", "-C", "3000", "-L", "--input-repeat=65535"])


class MuxOutputTests(unittest.TestCase):
    def _mux(self, **kw):
        m = {"id": "a", "label": "A", "ports": {"management": 12725, "telnet": 13725, "zmq_remote": 14725,
                                               "output": 10205}, "services": []}
        m.update(kw)
        return m

    def test_default_output_is_unchanged(self):
        conf = generate_dabmux(self._mux())
        self.assertIn('    zmq "zmq+tcp://*:10205"\n    throttle "simul://"\n}', conf)

    def test_metadata_and_eti_tcp(self):
        conf = generate_dabmux(self._mux(zmq_metadata=True, eti_tcp_port=9205))
        self.assertIn('    zeromq {\n        endpoint "tcp://*:10205"\n        allowmetadata true\n    }', conf)
        self.assertIn('    tcp "tcp://*:9205"', conf)
        self.assertNotIn("zmq+tcp", conf)

    def test_edi_tcp_and_udp(self):
        conf = generate_dabmux(self._mux(edi_output=True, edi={"tcp_port": 13000, "udp_destination": "239.1.1.1",
                                                                "udp_port": 12000}))
        self.assertIn('    zmq "zmq+tcp://*:10205"', conf)
        self.assertIn("    edi {\n        destinations {\n"
                      "            edi_tcp {\n                protocol tcp\n                listenport 13000\n"
                      "            }\n"
                      "            edi_udp {\n                protocol udp\n                destination \"239.1.1.1\"\n"
                      "                port 12000\n            }\n"
                      "        }\n    }\n    throttle", conf)

    def test_edi_settings_kept_while_edi_is_off(self):
        conf = generate_dabmux(self._mux(edi_output=False, edi={"tcp_port": 13000}))
        self.assertNotIn("edi {", conf)

    def test_zmq_off(self):
        mux = self._mux(zmq_output=False, edi_output=True, edi={"tcp_port": 13000})
        outputs = generate_dabmux(mux).split("outputs {", 1)[1]
        self.assertNotIn("zmq", outputs)
        self.assertNotIn("zeromq", outputs)
        self.assertEqual(ensemble_errors({"multiplexes": [mux]}), [])

    def test_zmq_off_frees_its_port(self):
        a = self._mux(zmq_output=False, eti_tcp_port=9205)
        b = self._mux(id="b", label="B", ports={"management": 12726, "telnet": 13726, "zmq_remote": 14726,
                                                  "output": 10205})
        self.assertEqual(ensemble_errors({"multiplexes": [a, b]}), [])

    def test_output_errors(self):
        def errors(**kw):
            return ensemble_errors({"multiplexes": [self._mux(**kw)]})
        self.assertTrue(any("send nothing" in e for e in errors(zmq_output=False)))
        self.assertTrue(any("no TCP port and no UDP" in e for e in errors(edi_output=True)))
        self.assertTrue(any("destination port" in e
                            for e in errors(edi_output=True, edi={"udp_destination": "10.0.0.1"})))
        self.assertTrue(any("destination address" in e for e in errors(edi_output=True, edi={"udp_port": 12000})))
        self.assertTrue(any("EDI TCP output port" in e
                            for e in errors(edi_output=True, edi={"tcp_port": 10205})))

    def test_short_label_keeps_its_spaces(self):
        svc = _service(1, BAUER)
        svc.update(name="BBC Radio 1", shortlabel="BBC R1")
        self.assertIn('shortlabel "BBC R1"', generate_dabmux(self._mux(services=[svc])))

    def test_eti_port_takes_part_in_the_clash_check(self):
        a = self._mux(eti_tcp_port=9205)
        b = self._mux(id="b", label="B", ports={"management": 12726, "telnet": 13726, "zmq_remote": 14726,
                                                  "output": 9205})
        errors = ensemble_errors({"multiplexes": [a, b]})
        self.assertTrue(any("9205" in e for e in errors), errors)


if __name__ == "__main__":
    unittest.main()
