"""The sidebar logo (core/branding.py)."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests import core_alias  # noqa: F401

from core import branding  # noqa: E402

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
JPG = b"\xff\xd8\xff\xe0" + b"\x00" * 32
WEBP = b"RIFF\x24\x00\x00\x00WEBPVP8 " + b"\x00" * 32
GIF = b"GIF89a" + b"\x00" * 32


class BrandingTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name) / "branding"
        p = mock.patch.object(branding, "BRAND_DIR", self.dir)
        p.start()
        self.addCleanup(p.stop)

    def test_sniff_by_content(self):
        self.assertEqual([branding.sniff(d) for d in (PNG, JPG, WEBP, GIF)], ["png", "jpg", "webp", "gif"])
        self.assertIsNone(branding.sniff(b"<svg xmlns='http://www.w3.org/2000/svg'><script/></svg>"))
        self.assertIsNone(branding.sniff(b""))

    def test_default_until_uploaded(self):
        self.assertFalse(branding.is_custom())
        self.assertEqual(branding.logo_url(), branding.DEFAULT_LOGO)

    def test_upload_replaces_any_earlier_logo(self):
        self.assertEqual(branding.save_logo(PNG), "png")
        self.assertTrue(branding.logo_url().startswith("/branding/logo?v="))
        branding.save_logo(JPG)
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), ["logo.jpg"])
        self.assertEqual(branding.current().read_bytes(), JPG)

    def test_reset(self):
        branding.save_logo(GIF)
        branding.reset()
        self.assertIsNone(branding.current())
        branding.reset()        # nothing to remove: fine

    def test_rejects(self):
        with self.assertRaisesRegex(branding.BrandingError, "choose"):
            branding.save_logo(b"")
        with self.assertRaisesRegex(branding.BrandingError, "isn't a PNG"):
            branding.save_logo(b"<svg/>")
        with self.assertRaisesRegex(branding.BrandingError, "limit"):
            branding.save_logo(PNG + b"\x00" * branding.MAX_BYTES)
        self.assertIsNone(branding.current())


if __name__ == "__main__":
    unittest.main()
