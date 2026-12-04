import shlex
import tempfile
import unittest
from pathlib import Path

from app.core.audioenc_config import audioenc_command
from app.core.codec_rules import (
    all_bitrate_options,
    all_sample_rate_options,
    audio_format_error,
    bitrate_choices,
    channel_mode_error,
    dabmode_args,
    form_rules,
    service_config_error,
    service_sample_rate,
    service_stereo_mode,
)
from app.core.dabmux import generate_dabmux
from app.core.dabmux_validator import analyze_dabmux_conf


class SampleRateTests(unittest.TestCase):
    def test_dabplus_accepts_32_and_48_khz_only(self):
        self.assertIsNone(audio_format_error("dabplus", 96, 48000))
        self.assertIsNone(audio_format_error("dabplus", 96, 32000))
        self.assertIn("32000 or 48000", audio_format_error("dabplus", 96, 24000))

    def test_mp2_accepts_24_and_48_khz_only(self):
        self.assertIsNone(audio_format_error("dab", 128, 48000))
        self.assertIsNone(audio_format_error("dab", 128, 24000))
        self.assertIn("24000 or 48000", audio_format_error("dab", 128, 32000))

    def test_service_sample_rate_defaults_to_48k(self):
        self.assertEqual(service_sample_rate({}), 48000)
        self.assertEqual(service_sample_rate({"encoder": {"sample_rate": 24000}}), 24000)


class BitrateTests(unittest.TestCase):
    def test_mp2_48k_table(self):
        self.assertEqual(bitrate_choices("dab", 48000),
                         (32, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320, 384))

    def test_mp2_rejects_bitrates_that_make_toolame_exit(self):
        for kbps in (72, 88, 144):
            self.assertIn("no %d kbps" % kbps, audio_format_error("dab", kbps, 48000))

    def test_mp2_24k_lsf_table(self):
        self.assertIsNone(audio_format_error("dab", 144, 24000))
        self.assertIsNone(audio_format_error("dab", 8, 24000))
        self.assertIn("no 192 kbps", audio_format_error("dab", 192, 24000))

    def test_dabplus_range(self):
        self.assertIsNone(audio_format_error("dabplus", 72, 48000))
        self.assertIsNone(audio_format_error("dabplus", 8, 48000))
        self.assertIn("8 to 192", audio_format_error("dabplus", 224, 48000))
        self.assertIn("multiple of 8", audio_format_error("dabplus", 100, 48000))

    def test_form_options_cover_every_mode_and_keep_current_value(self):
        options = all_bitrate_options(100)
        for kbps in (8, 72, 144, 384, 100):
            self.assertIn(kbps, options)
        self.assertEqual(all_sample_rate_options(), [48000, 32000, 24000])

    def test_form_rules_shape(self):
        rules = form_rules()
        self.assertEqual(rules["sampleRates"]["dab"], [48000, 24000])
        self.assertIn(144, rules["bitrates"]["dab"]["24000"])
        self.assertNotIn(144, rules["bitrates"]["dab"]["48000"])
        self.assertEqual(rules["uep"]["128"], [1, 2, 3, 4, 5])


class ServiceConfigTests(unittest.TestCase):
    def test_audio_error_reported_before_protection_error(self):
        svc = {"broadcast_mode": "dab", "bitrate": 72, "protection": 3}
        self.assertIn("MP2 at 48 kHz has no 72 kbps", service_config_error(svc))

    def test_valid_mp2_eep_service(self):
        svc = {"broadcast_mode": "dab", "protection_profile": "EEP_A", "bitrate": 96, "protection": 3}
        self.assertIsNone(service_config_error(svc))

    def test_validator_warns_on_unencodable_mp2_bitrate(self):
        mux = {"services": [{"name": "L", "broadcast_mode": "dab", "protection_profile": "EEP_A",
                             "bitrate": 72, "protection": 3, "zmq_port": 9001}]}
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "dabmux.conf"
            path.write_text(generate_dabmux(mux), encoding="utf-8")
            report = analyze_dabmux_conf(path)
        warnings = " | ".join(c["text"] for c in report["checks"] if c["level"] == "warn")
        self.assertIn("72 kbps", warnings)


class ChannelModeTests(unittest.TestCase):
    def test_mono_only_bitrates_at_48k(self):
        for kbps in (32, 48, 56, 80):
            self.assertIsNone(channel_mode_error("dab", 1, "mono", kbps, 48000))
            for mode in ("stereo", "joint", "dual"):
                self.assertIn("mono only", channel_mode_error("dab", 2, mode, kbps, 48000))

    def test_stereo_only_bitrates_at_48k(self):
        for kbps in (224, 256, 320, 384):
            self.assertIsNone(channel_mode_error("dab", 2, "joint", kbps, 48000))
            self.assertIn("up to 192", channel_mode_error("dab", 1, "mono", kbps, 48000))

    def test_bitrates_allowed_for_every_mode(self):
        for kbps in (64, 96, 112, 128, 160, 192):
            self.assertIsNone(channel_mode_error("dab", 1, "mono", kbps, 48000))
            self.assertIsNone(channel_mode_error("dab", 2, "stereo", kbps, 48000))

    def test_24k_lsf_has_no_mode_limits(self):
        self.assertIsNone(channel_mode_error("dab", 2, "joint", 32, 24000))
        self.assertIsNone(channel_mode_error("dab", 1, "mono", 160, 24000))

    def test_channels_and_mode_must_agree_for_mp2(self):
        self.assertIn("must use mono", channel_mode_error("dab", 1, "joint", 96, 48000))
        self.assertIn("needs 1 channel", channel_mode_error("dab", 2, "mono", 96, 48000))
        self.assertIn("1 (mono) or 2", channel_mode_error("dab", 6, "joint", 96, 48000))

    def test_dabplus_has_no_mode_limits(self):
        self.assertIsNone(channel_mode_error("dabplus", 2, "stereo", 32, 48000))
        self.assertIsNone(channel_mode_error("dabplus", 1, None, 48, 48000))

    def test_bitrate_choices_by_channel_mode(self):
        self.assertNotIn(224, bitrate_choices("dab", 48000, "mono"))
        self.assertIn(56, bitrate_choices("dab", 48000, "mono"))
        self.assertNotIn(56, bitrate_choices("dab", 48000, "joint"))
        self.assertIn(56, bitrate_choices("dab", 24000, "joint"))

    def test_service_level_check_uses_encoder_settings(self):
        svc = {"broadcast_mode": "dab", "protection_profile": "EEP_A", "bitrate": 48, "protection": 3,
               "encoder": {"codec": "mp2", "channels": 2, "stereo_mode": "joint"}}
        self.assertIn("mono only", service_config_error(svc))
        svc["encoder"].update(channels=1, stereo_mode="mono")
        self.assertIsNone(service_config_error(svc))


class StereoModeWiringTests(unittest.TestCase):
    def test_dabmode_flag_per_mode(self):
        self.assertEqual(dabmode_args("mp2", 2, "stereo"), ["--dabmode=s"])
        self.assertEqual(dabmode_args("mp2", 2, "joint"), ["--dabmode=j"])
        self.assertEqual(dabmode_args("mp2", 2, "dual"), ["--dabmode=d"])
        self.assertEqual(dabmode_args("mp2", 1, "mono"), ["--dabmode=m"])

    def test_dabmode_defaults_match_odr_audioenc(self):
        self.assertEqual(dabmode_args("mp2", 2, None), ["--dabmode=j"])
        self.assertEqual(dabmode_args("mp2", 1, ""), ["--dabmode=m"])

    def test_no_dabmode_for_dabplus(self):
        self.assertEqual(dabmode_args("aacplus", 2, "joint"), [])

    def test_service_stereo_mode(self):
        self.assertEqual(service_stereo_mode({"encoder": {"codec": "mp2", "channels": 2}}), "joint")
        self.assertEqual(service_stereo_mode({"encoder": {"codec": "mp2", "channels": 2, "stereo_mode": "dual"}}), "dual")
        # DAB+ follows the channel count, whatever is stored.
        self.assertEqual(service_stereo_mode({"encoder": {"codec": "aacplus", "channels": 1, "stereo_mode": "joint"}}), "mono")

    def test_supervisor_command_carries_dabmode(self):
        mp2 = {"zmq_port": 9001, "bitrate": 128,
               "encoder": {"source_url": "http://x/stream", "codec": "mp2", "bitrate": 128, "channels": 2,
                           "stereo_mode": "stereo"}}
        cmd = shlex.split(audioenc_command(mp2, 1))
        self.assertIn("-a", cmd)
        self.assertIn("--dabmode=s", cmd)
        self.assertEqual(cmd[cmd.index("-c") + 1], "2")

        aac = {"zmq_port": 9002, "bitrate": 96,
               "encoder": {"source_url": "http://x/stream", "codec": "aacplus", "bitrate": 96, "channels": 2}}
        self.assertFalse(any(a.startswith("--dabmode") for a in shlex.split(audioenc_command(aac, 2))))


if __name__ == "__main__":
    unittest.main()
