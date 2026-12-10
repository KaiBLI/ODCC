"""EasyDABv2 transmitters (core/transmitters.py): the flash struct, the live status, the client
against a fake board, and the project helpers."""
import base64
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from tests import core_alias  # noqa: F401

from core import transmitters as txm  # noqa: E402


def make_cfg(hz=190640000, amplitude=100, dac=200, tii_main=None, tii_sub=0, byte53=0x40):
    cfg = bytearray(txm.CFG_LEN)
    cfg[22:26] = bytes([192, 168, 1, 10])
    cfg[26:28] = (9100).to_bytes(2, "big")
    cfg[28] = 0x04
    cfg[53] = byte53
    txm.set_frequency(cfg, hz)
    cfg[31] = amplitude
    cfg[48] = dac
    cfg[59] = txm.TII_PAT[tii_main] if tii_main is not None else 0
    cfg[58] = tii_sub
    return cfg


ON_AIR = bytes([0, 0, 0, 0, 0x02, 0, 0, 0, 0, 0x04, 0x00, 0x17, 255, 0x40])


class FakeBoard:
    """An HTTP server speaking the board's protocol, with Basic auth admin/secret."""

    def __init__(self, cfg, live=ON_AIR, password="secret", post_delay=0, post_lands=True):
        self.cfg = bytearray(cfg)
        self.post_delay = post_delay        # seconds before answering the write (it lands first)
        self.post_lands = post_lands        # False: the write is lost
        self.content_types = []
        self.live = live
        self.calls = []
        self.erased = False
        token = base64.b64encode(f"admin:{password}".encode()).decode()
        board = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _authorised(self):
                if self.headers.get("Authorization") != f"Basic {token}":
                    self.send_response(401)
                    self.end_headers()
                    return False
                return True

            def _send(self, body=b""):
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                if not self._authorised():
                    return
                path = self.path.lstrip("/")
                board.calls.append(("GET", path))
                if path == "b_070000":
                    self._send(bytes(board.cfg) + b"\xff" * 34)
                elif path == "s_000000":
                    self._send(board.live)
                elif path == "e_070000":
                    board.erased = True
                    board.cfg = bytearray(b"\xff" * txm.CFG_LEN)
                    self._send()
                else:
                    self._send()

            def do_POST(self):
                if not self._authorised():
                    return
                path = self.path.lstrip("/")
                body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
                board.calls.append(("POST", path))
                board.content_types.append(self.headers.get("Content-Type"))
                if path == "_070000" and board.erased and board.post_lands:
                    board.cfg = bytearray(body)
                if board.post_delay:
                    threading.Event().wait(board.post_delay)
                try:
                    self._send()
                except OSError:
                    pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.host = f"127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class StructTests(unittest.TestCase):
    def test_frequency_round_trips_for_every_source_clock(self):
        for byte53 in txm.SRC_FREQ_BY_BYTE53:
            for block, hz in (("5A", 174928000), ("7B", 190640000), ("13F", 239200000)):
                cfg = make_cfg(hz=hz, byte53=byte53)
                self.assertAlmostEqual(txm.frequency_hz(cfg), hz, delta=10)
                self.assertEqual(txm.block_of(txm.frequency_hz(cfg)), block)

    def test_unknown_source_clock_is_not_guessed(self):
        cfg = make_cfg()
        cfg[53] = 0x11
        self.assertIsNone(txm.frequency_hz(cfg))
        with self.assertRaises(txm.TransmitterError):
            txm.set_frequency(cfg, 190640000)

    def test_decode_config(self):
        d = txm.decode_config(make_cfg(amplitude=180, dac=90, tii_main=12, tii_sub=5))
        self.assertEqual(d["block"], "7B")
        self.assertEqual(d["frequency_hz"], 190640000)
        self.assertEqual((d["amplitude"], d["dac_current"]), (180, 90))
        self.assertEqual((d["tii_enabled"], d["tii_main"], d["tii_sub"]), (True, 12, 5))
        self.assertEqual(d["eti_remote"], "192.168.1.10:9100")
        self.assertEqual(d["connection_mode"], "client")

    def test_tii_off_is_byte_59_zero(self):
        d = txm.decode_config(make_cfg())
        self.assertFalse(d["tii_enabled"])

    def test_apply_settings_touches_only_its_bytes(self):
        cfg = make_cfg()
        new = txm.apply_settings(cfg, {"tii_enabled": True, "tii_main": 3, "tii_sub": 7,
                                       "amplitude": 50, "dac_current": 60}, 223936000)
        changed = {i for i in range(txm.CFG_LEN) if cfg[i] != new[i]}
        self.assertTrue(changed <= {31, 34, 35, 36, 37, 48, 58, 59})
        d = txm.decode_config(new)
        self.assertEqual((d["block"], d["amplitude"], d["dac_current"]), ("12A", 50, 60))
        self.assertEqual((d["tii_main"], d["tii_sub"]), (3, 7))
        off = txm.apply_settings(new, {"tii_enabled": False, "tii_main": 3, "tii_sub": 7,
                                       "amplitude": 50, "dac_current": 60}, None)
        self.assertEqual(off[59], 0)
        self.assertEqual(off[34:38], new[34:38])

    def test_set_source_points_the_board_at_the_mux_as_a_client(self):
        cfg = make_cfg()
        cfg[28] = 0x10
        new = txm.apply_settings(cfg, None, None, ("10.1.2.3", 9088))
        changed = {i for i in range(txm.CFG_LEN) if cfg[i] != new[i]}
        self.assertTrue(changed <= set(range(22, 29)))
        d = txm.decode_config(new)
        self.assertEqual((d["eti_remote"], d["connection_mode"]), ("10.1.2.3:9088", "client"))

    def test_decode_live(self):
        s = txm.decode_live(ON_AIR)
        self.assertEqual((s["rf_frontend"], s["eti"], s["broadcasting"], s["buffer_pct"]),
                         ("active", "connected", True, 100))
        off = txm.decode_live(bytes([0, 0, 0, 0, 0x50, 0, 0, 0, 0, 0x00, 0x01, 0, 0, 0x05]))
        self.assertEqual((off["rf_frontend"], off["eti"], off["broadcasting"]), ("off", "off (admin)", False))
        self.assertEqual((off["ifft_overflow"], off["fir_clipped"]), ("active", "ok"))
        with self.assertRaises(txm.TransmitterError):
            txm.decode_live(b"\x00" * 5)


class ClientTests(unittest.TestCase):
    def setUp(self):
        self.board = FakeBoard(make_cfg(amplitude=100, dac=200))
        self.addCleanup(self.board.close)
        self.backups = tempfile.TemporaryDirectory()
        self.addCleanup(self.backups.cleanup)
        for patch in (mock.patch.object(txm.time, "sleep"), mock.patch.object(txm, "WRITE_TIMEOUT", 1),
                      mock.patch.object(txm, "BACKUP_DIR", Path(self.backups.name))):
            patch.start()
            self.addCleanup(patch.stop)

    SETTINGS = {"tii_enabled": True, "tii_main": 1, "tii_sub": 2, "amplitude": 150, "dac_current": 210}

    def use(self, **kw):
        self.board.close()
        self.board = FakeBoard(make_cfg(amplitude=100, dac=200), **kw)

    def test_write_sends_octet_stream_and_keeps_a_backup(self):
        before = bytes(self.board.cfg)
        self.client().write(self.SETTINGS, None)
        self.assertEqual(self.board.content_types, ["application/octet-stream"])
        backups = list(Path(self.backups.name).iterdir())
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_bytes(), before)

    def test_slow_write_that_lands_is_checked_and_not_resent(self):
        self.use(password="secret", post_delay=2)
        self.assertTrue(self.client().write(self.SETTINGS, None))
        paths = [p for _, p in self.board.calls]
        self.assertEqual(paths.count("_070000"), 1)          # a timeout is not retried
        self.assertEqual(paths[-1], "r_000000")
        self.assertEqual(txm.decode_config(self.board.cfg)["amplitude"], 150)

    def test_lost_write_is_tried_twice_then_no_reboot(self):
        self.use(password="secret", post_lands=False)
        with self.assertRaisesRegex(txm.TransmitterError, "NOT restarted"):
            self.client().write(self.SETTINGS, None)
        paths = [p for _, p in self.board.calls]
        self.assertEqual(paths.count("e_070000"), 2)
        self.assertNotIn("r_000000", paths)

    def test_blank_sector_is_not_written(self):
        self.board.cfg = bytearray(b"\xff" * txm.CFG_LEN)
        with self.assertRaisesRegex(txm.TransmitterError, "blank"):
            self.client().write(self.SETTINGS, None)
        self.assertNotIn("e_070000", [p for _, p in self.board.calls])

    def client(self, password="secret"):
        return txm.Client(self.board.host, "admin", password, timeout=2)

    def test_status_reads_frequency_and_power(self):
        s = self.client().status()
        self.assertEqual((s["frequency_hz"], s["block"], s["amplitude"], s["broadcasting"]),
                         (190640000, "7B", 100, True))

    def test_wrong_password_says_so(self):
        with self.assertRaisesRegex(txm.TransmitterError, "login refused"):
            self.client("nope").status()

    def test_write_erases_writes_and_reboots(self):
        settings = {"tii_enabled": True, "tii_main": 1, "tii_sub": 2, "amplitude": 150, "dac_current": 210}
        self.assertTrue(self.client().write(settings, 223936000))
        paths = [p for _, p in self.board.calls]
        self.assertEqual(paths[-5:], ["s_010000", "e_070000", "_070000", "b_070000", "r_000000"])
        d = txm.decode_config(self.board.cfg)
        self.assertEqual((d["block"], d["amplitude"], d["dac_current"], d["tii_main"], d["tii_sub"]),
                         ("12A", 150, 210, 1, 2))

    def test_write_without_settings_changes_only_the_frequency(self):
        before = bytearray(self.board.cfg)
        self.assertTrue(self.client().write(None, 223936000))
        changed = {i for i in range(txm.CFG_LEN) if before[i] != self.board.cfg[i]}
        self.assertTrue(changed and changed <= {34, 35, 36, 37})
        self.assertEqual(txm.decode_config(self.board.cfg)["block"], "12A")
        self.assertIn("r_000000", [p for _, p in self.board.calls])

    def test_write_with_nothing_to_change_does_not_reboot(self):
        settings = {"tii_enabled": False, "tii_main": 0, "tii_sub": 0, "amplitude": 100, "dac_current": 200}
        self.assertFalse(self.client().write(settings, 190640000))
        self.assertNotIn("r_000000", [p for _, p in self.board.calls])

    def test_write_with_source(self):
        self.assertTrue(self.client().write(None, None, ("10.0.0.9", 9100)))
        self.assertEqual(txm.decode_config(self.board.cfg)["eti_remote"], "10.0.0.9:9100")

    def test_write_many_sets_this_servers_address(self):
        tx = {"id": "a", "host": self.board.host, "username": "admin", "password": "secret", "settings": None}
        self.assertIs(txm.write_many([tx], 223936000, 9200)["a"], True)
        # Reached over loopback, so this server is 127.0.0.1 to it.
        self.assertEqual(txm.decode_config(self.board.cfg)["eti_remote"], "127.0.0.1:9200")
        self.assertIs(txm.write_many([tx], 223936000, 9200, "192.168.5.5")["a"], True)
        self.assertEqual(txm.decode_config(self.board.cfg)["eti_remote"], "192.168.5.5:9200")

    def test_write_many_reports_each_board(self):
        s = {"tii_enabled": True, "tii_main": 2, "tii_sub": 1, "amplitude": 130, "dac_current": 200}
        txs = [{"id": "a", "host": self.board.host, "username": "admin", "password": "secret", "settings": s},
               {"id": "b", "host": "127.0.0.1:1", "username": "admin", "password": "x", "settings": None}]
        r = txm.write_many(txs, 223936000)
        self.assertIs(r["a"], True)
        self.assertIsInstance(r["b"], str)
        d = txm.decode_config(self.board.cfg)
        self.assertEqual((d["block"], d["amplitude"], d["tii_main"]), ("12A", 130, 2))
        self.assertIs(txm.write_many(txs[:1], 223936000)["a"], False)

    def test_unreachable_board_is_an_error_status(self):
        tx = {"id": "tx1", "host": "127.0.0.1:1", "username": "admin", "password": "x"}
        s = txm.read_status(tx, fresh=True)
        self.assertFalse(s["ok"])
        self.assertIn("error", s)

    def test_read_statuses_and_cache(self):
        tx = {"id": "tx1", "host": self.board.host, "username": "admin", "password": "secret"}
        first = txm.read_statuses([tx])["tx1"]
        self.assertTrue(first["ok"])
        n = len(self.board.calls)
        self.assertIs(txm.read_status(tx), first)          # within STATUS_TTL: no request
        self.assertEqual(len(self.board.calls), n)
        txm.forget_status(tx)
        txm.read_status(tx)
        self.assertGreater(len(self.board.calls), n)


class ProjectTests(unittest.TestCase):
    def test_host_error(self):
        for ok in ("192.168.1.50", "tx1.example.net", "easydab", "10.0.0.1:8080", "[::1]"):
            self.assertIsNone(txm.host_error(ok), ok)
        for bad in ("", "http://x", "a b", "host:99999", "-bad.example"):
            self.assertIsNotNone(txm.host_error(bad), bad)

    def test_normalize_settings(self):
        s = txm.normalize_settings({"tii_enabled": "on", "tii_main": "5", "tii_sub": "3",
                                    "amplitude": "255", "dac_current": "0"})
        self.assertEqual(s, {"tii_enabled": True, "tii_main": 5, "tii_sub": 3, "amplitude": 255, "dac_current": 0})
        with self.assertRaisesRegex(ValueError, "TII Sub Id"):
            txm.normalize_settings({"tii_main": "1", "tii_sub": "24", "amplitude": "1", "dac_current": "1"})
        with self.assertRaisesRegex(ValueError, "transmit power"):
            txm.normalize_settings({"tii_main": "1", "tii_sub": "1", "amplitude": "x", "dac_current": "1"})

    def test_new_id_and_of_mux(self):
        project = {"transmitters": [{"id": "tx1", "mux": "a"}, {"id": "tx3", "mux": "b"}]}
        self.assertEqual(txm.new_id(project), "tx2")
        self.assertEqual([t["id"] for t in txm.of_mux(project, {"id": "b"})], ["tx3"])
        self.assertEqual(txm.transmitters({}), [])

    def test_split_host_and_server_ip(self):
        self.assertEqual(txm.split_host("tx1.example.net:8080"), ("tx1.example.net", 8080))
        self.assertEqual(txm.split_host("192.168.1.5"), ("192.168.1.5", None))
        self.assertEqual(txm.split_host("[::1]:81"), ("::1", 81))
        self.assertEqual(txm.server_ip_toward("127.0.0.1:1234"), "127.0.0.1")

    def test_mux_eti_port(self):
        self.assertEqual(txm.mux_eti_port({"ports": {"output": 9100}}), 9100)
        self.assertEqual(txm.mux_eti_port({}), 9088)
        with self.assertRaisesRegex(txm.TransmitterError, "switched off"):
            txm.mux_eti_port({"zmq_output": False, "label": "X"})
        self.assertIsNone(txm.server_ip_setting({}))
        self.assertEqual(txm.server_ip_setting({"transmission": {"server_ip": "10.0.0.1"}}), "10.0.0.1")

    def test_mux_frequency(self):
        self.assertEqual(txm.mux_frequency_hz({"channel": "7b"}), 190640000)
        self.assertEqual(txm.mux_frequency_hz({"channel": "", "frequency_mhz": "190.640"}), 190640000)
        self.assertIsNone(txm.mux_frequency_hz({}))

    def test_tii_clashes(self):
        s = {"tii_enabled": True, "tii_main": 1, "tii_sub": 2, "amplitude": 1, "dac_current": 1}
        project = {"transmitters": [
            {"id": "tx1", "name": "A", "mux": "m", "settings": s},
            {"id": "tx2", "name": "B", "mux": "m", "settings": dict(s)},
            {"id": "tx3", "name": "C", "mux": "m", "settings": dict(s, tii_sub=3)},
            {"id": "tx4", "name": "D", "mux": "m", "settings": None},
        ]}
        lines = txm.tii_clashes(project, {"id": "m"})
        self.assertEqual(len(lines), 1)
        self.assertIn("B and A", lines[0])


if __name__ == "__main__":
    unittest.main()
