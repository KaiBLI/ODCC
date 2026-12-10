"""The UI accent theme (core/theme.py)."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests import core_alias  # noqa: F401

from core import branding, theme  # noqa: E402


class ThemeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        p = mock.patch.object(branding, "BRAND_DIR", self.dir / "branding")
        p.start()
        self.addCleanup(p.stop)

    def test_default_until_saved(self):
        self.assertEqual(theme.current(), "ember")
        theme.save("ocean")
        self.assertEqual(theme.current(), "ocean")

    def test_unknown_theme_refused(self):
        with self.assertRaises(ValueError):
            theme.save("nope")
        self.assertEqual(theme.current(), "ember")

    def test_corrupt_file_falls_back(self):
        (self.dir / "branding").mkdir()
        (self.dir / "branding" / "theme.json").write_text("{not json")
        self.assertEqual(theme.current(), "ember")

    def test_default_leaves_css_untouched(self):
        css = ".a{color:#ff7a00;background:rgba(255,122,0,.2)}"
        self.assertEqual(theme.recolor(css, "ember"), css)
        self.assertEqual(theme.theme_css("ember"), "")

    def test_accents_recoloured_keeping_alpha(self):
        out = theme.recolor(".a{color:#ff7a00;background:rgba(255,122,0,.2)}", "ocean")
        self.assertNotIn("#ff7a00", out)
        self.assertIn(",.2)", out)
        self.assertNotIn("255,122,0", out)

    def test_status_colours_kept(self):
        css = ".ok{color:#43df6c}.bad{color:#ff4c4c}.warn{color:#ffb020}.w2{color:#e4aa2e}.t{color:#fff}.p{color:#101720}"
        self.assertEqual(theme.recolor(css, "violet"), css)

    def test_gradient_direction(self):
        """An amber-ish orange lands near the first colour, a red-orange near the second."""
        light = theme.map_rgb(0xff, 0x9d, 0x2e, "ocean")   # hue ~32
        red = theme.map_rgb(0xff, 0x3d, 0x00, "ocean")     # hue ~14
        self.assertGreater(light[1], red[1])                # ocean: #38c8ff (more green) -> #2363ff

    def test_dark_tints_stay_dark(self):
        r, g, b = theme.map_rgb(0x49, 0x30, 0x1a, "ocean")
        self.assertLess(max(r, g, b), 140)

    def test_stylesheet_cache_follows_file(self):
        f = self.dir / "a.css"
        f.write_text(".a{color:#ff7a00}")
        first = theme.stylesheet(f, "ocean")
        self.assertNotIn(b"#ff7a00", first)
        f.write_text(".a{color:#43df6c;padding:1px}")
        self.assertEqual(theme.stylesheet(f, "ocean"), b".a{color:#43df6c;padding:1px}")

    def test_theme_css_has_gradient(self):
        css = theme.theme_css("sunset")
        self.assertIn("linear-gradient(135deg,#ffa43c,#ff3d7f)", css)
        self.assertIn(".nav a.active", css)


if __name__ == "__main__":
    unittest.main()
