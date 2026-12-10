"""Listening through EDInbark's stream server (core/listen.py)."""
import unittest
from unittest import mock

from tests import core_alias  # noqa: F401

from core import listen  # noqa: E402


def mux(edi=True, port=9201, services=None):
    return {
        "id": "odccmux",
        "edi_output": edi,
        "edi": {"tcp_port": port},
        "services": services if services is not None else [
            {"number": 1, "name": "One"},
            {"number": 2, "name": "Two", "service_id": "0x4dcf"},
            {"number": 3, "name": "Two B", "primary": 2},
        ],
    }


class ListenTests(unittest.TestCase):
    def setUp(self):
        listen._health.update(at=0.0, ok=False)

    def test_service_ids_as_dabmux_writes_them(self):
        m = mux()
        s1, s2, s3 = m["services"]
        self.assertEqual(listen.service_sid(m, s1), 0x8031)      # default: 0x8030 + position among primaries
        self.assertEqual(listen.service_sid(m, s2), 0x4DCF)
        self.assertEqual(listen.service_sid(m, s3), 0x4DCF)      # a secondary component shares its primary's

    def test_stream_path(self):
        m = mux()
        self.assertEqual(listen.stream_path(m, m["services"][1]),
                         "/api/v1/sources/127.0.0.1/9201/services/0x4DCF/stream.aac")

    def test_no_path_without_edi_tcp(self):
        for m in (mux(edi=False), mux(port=None), mux(port="x"), mux(port=70000)):
            self.assertIsNone(listen.stream_path(m, m["services"][0]))

    def test_find_station(self):
        m = mux()
        self.assertEqual(listen.find_station(m, 2)["name"], "Two")
        self.assertIsNone(listen.find_station(m, 9))

    def test_availability_reasons(self):
        self.assertIn("EDI TCP output", listen.availability(mux(edi=False))["reason"])
        with mock.patch.object(listen, "server_ok", return_value=False):
            self.assertIn("not running", listen.availability(mux())["reason"])
        with mock.patch.object(listen, "server_ok", return_value=True):
            self.assertEqual(listen.availability(mux()), {"ok": True, "reason": ""})

    def test_health_cached(self):
        calls = []

        def opener(url, timeout):
            calls.append(url)
            raise OSError("refused")

        with mock.patch.object(listen._opener, "open", side_effect=opener):
            self.assertFalse(listen.server_ok(now=1000))
            self.assertFalse(listen.server_ok(now=1005))
            self.assertEqual(len(calls), 1)
            listen.server_ok(now=1000 + listen.HEALTH_TTL + 1)
            self.assertEqual(len(calls), 2)

    def test_error_text(self):
        self.assertEqual(listen.error_text(404, b'{"error": "audio service 0x4DCF not found"}'),
                         "audio service 0x4DCF not found")
        self.assertEqual(listen.error_text(500, b"garbage"), "stream server answered 500")


if __name__ == "__main__":
    unittest.main()
