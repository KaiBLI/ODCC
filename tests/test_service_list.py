"""The service table rows (app/core/service_list.py): order, numbering and columns."""
import unittest

from app.core.service_list import service_rows


def svc(n, **kw):
    return {"name": f"Station {n}", "number": n, "bitrate": 96, "protection": 3,
            "pty": 10, "language": 9, "broadcast_mode": "dabplus", **kw}


class ServiceRowTests(unittest.TestCase):
    def test_secondary_is_listed_under_its_primary_and_numbered_from_it(self):
        services = [svc(n) for n in range(1, 15)] + [svc(15, name="KNKX-HD2", primary=8)]
        rows = service_rows({"services": services})
        labels = [r["label"] for r in rows]
        self.assertEqual(labels, ["1", "2", "3", "4", "5", "6", "7", "8.1", "8.2",
                                  "9", "10", "11", "12", "13", "14"])
        hd2 = rows[8]
        self.assertEqual((hd2["service"]["name"], hd2["pos0"], hd2["pos"]), ("KNKX-HD2", 14, 15))
        self.assertTrue(hd2["secondary"])
        self.assertEqual(hd2["primary"]["number"], 8)
        self.assertEqual(rows[9]["pos0"], 8)            # the services after it keep their place

    def test_more_secondaries_count_on(self):
        services = [svc(1), svc(2, primary=1), svc(3), svc(4, primary=1)]
        self.assertEqual([(r["label"], r["pos0"]) for r in service_rows({"services": services})],
                         [("1.1", 0), ("1.2", 1), ("1.3", 3), ("2", 2)])

    def test_primaries_are_numbered_without_their_secondaries(self):
        services = [svc(1), svc(2, primary=1), svc(3)]
        self.assertEqual([r["label"] for r in service_rows({"services": services})], ["1.1", "1.2", "2"])

    def test_secondary_without_its_primary_is_listed_last(self):
        services = [svc(1), svc(2, primary=9), svc(3)]
        rows = service_rows({"services": services})
        self.assertEqual([(r["label"], r["pos0"]) for r in rows], [("1", 0), ("2", 2), ("?", 1)])
        self.assertIsNone(rows[2]["primary"])

    def test_columns(self):
        rows = service_rows({"services": [
            svc(1, broadcast_mode="dab", protection_profile="UEP", bitrate=128, pty=24, language=9),
            svc(2),
            svc(3, primary=2, bitrate=64),
        ]})
        dab, plus, sub = rows[0], rows[1], rows[2]
        self.assertEqual((dab["mode"], dab["protection"], dab["cu"]), ("DAB", "UEP 3", 96))
        self.assertEqual((dab["pty"], dab["pty_name"], dab["language"], dab["language_name"]),
                         (24, "Jazz Music", 9, "English"))
        self.assertEqual((plus["mode"], plus["protection"], plus["cu"]), ("DAB+", "EEP 3-A", 72))
        # A secondary has no PTY or language of its own: radios list it under the primary.
        self.assertEqual((sub["pty"], sub["pty_name"], sub["language"], sub["language_name"]),
                         (None, "", None, ""))

    def test_empty(self):
        self.assertEqual(service_rows({}), [])
        self.assertEqual(service_rows(None), [])


if __name__ == "__main__":
    unittest.main()
