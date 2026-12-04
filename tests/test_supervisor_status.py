import subprocess
import unittest
from unittest import mock

from app.core import audioenc_config

STATUS = (
    "odcc-audioenc-radio1             RUNNING   pid 101, uptime 0:10:00\n"
    "odcc-audioenc-radio2             FATAL     Exited too quickly (process log may have details)\n"
    "odr-dabmux                       RUNNING   pid 99, uptime 0:10:05\n"
)


def _exit3(*args, **kwargs):
    # What supervisorctl status does when any program isn't RUNNING.
    raise subprocess.CalledProcessError(3, args[0], output=STATUS)


class SupervisorStatusTests(unittest.TestCase):
    def test_exit_status_3_still_returns_the_status_table(self):
        with mock.patch.object(audioenc_config.subprocess, "check_output", side_effect=_exit3):
            text = audioenc_config.supervisor_status_text()
        self.assertIn("odcc-audioenc-radio2             FATAL", text)
        self.assertNotIn("non-zero exit status", text)

    def test_start_all_finds_programs_when_one_is_down(self):
        calls = []

        def fake(cmd, **kwargs):
            if cmd[-1] == "status":
                _exit3(cmd)
            calls.append(cmd[-2:])
            return f"{cmd[-1]}: started\n"

        with mock.patch.object(audioenc_config.subprocess, "check_output", side_effect=fake):
            out = audioenc_config.action_all("start")
        self.assertEqual(calls, [["start", "odcc-audioenc-radio1"], ["start", "odcc-audioenc-radio2"]])
        self.assertNotIn("No configured AudioEnc programs", out)


def _project(*encoders):
    services = []
    for i, enc in enumerate(encoders, 1):
        services.append({"name": f"S{i}", "bitrate": 96, "protection": 3, "zmq_port": 9000 + i, "encoder": enc})
    return {"multiplexes": [{"services": services}]}


class EncoderStateTests(unittest.TestCase):
    def test_parse_status(self):
        states = audioenc_config.parse_status(STATUS + "unix:///var/run/supervisor.sock no such file\n")
        self.assertEqual(states, {
            "odcc-audioenc-radio1": "RUNNING",
            "odcc-audioenc-radio2": "FATAL",
            "odr-dabmux": "RUNNING",
        })

    def test_states_explain_why_there_is_no_audio(self):
        project = _project(
            {"source_url": "http://a", "autostart": True},
            {"source_url": "http://b", "autostart": True},
            {"source_url": "http://c", "autostart": False},
            {"source_url": ""},
            {"source_url": "http://e"},
        )
        status = STATUS + "odcc-audioenc-radio3             STOPPED   Not started\n"
        rows = audioenc_config.encoder_states(project, status)
        self.assertEqual([r["state"] for r in rows], ["RUNNING", "FATAL", "STOPPED", "NO SOURCE", "NOT DEPLOYED"])
        self.assertIn("radio2.err", rows[1]["reason"])
        self.assertIn("Auto start is disabled", rows[2]["reason"])
        self.assertIn("Deploy", rows[4]["reason"])

    def test_deploy_summary(self):
        project = _project(
            {"source_url": "http://a", "autostart": True},
            {"source_url": "http://b", "autostart": True},
            {"source_url": "http://c", "autostart": False},
            {"source_url": ""},
        )
        status = STATUS + "odcc-audioenc-radio3             STOPPED   Not started\n"
        summary = audioenc_config.deploy_summary(project, status)
        self.assertIn("Deployed 3 encoder program(s).", summary)
        self.assertIn("Running: radio1.", summary)
        self.assertIn("Failing: radio2.", summary)
        self.assertIn("auto start disabled (use Start All): radio3.", summary)
        self.assertIn("Skipped, no source URL: radio4.", summary)


if __name__ == "__main__":
    unittest.main()
