"""Bauer stream keys, supervisor % escaping, and the optional ETI TCP / ZMQ metadata outputs."""
import re
import shlex
import shutil
import subprocess
import unittest
from pathlib import Path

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


class EncoderCommandTests(unittest.TestCase):
    def test_stream_key_builds_the_url_at_each_start(self):
        cmd = audioenc_config.audioenc_command(_service(1, BAUER, stream_key=True), 1)
        argv = shlex.split(cmd)  # how supervisor splits command=
        self.assertEqual(argv[:2], ["/bin/sh", "-c"])
        inner = argv[2]
        self.assertTrue(inner.startswith("exec /usr/bin/odr-audioenc -v "))
        self.assertIn(f'"$(/bin/bash {audioenc_config.STREAM_KEY_SCRIPT} -u {BAUER})"', inner)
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
