"""Checks on the generated markup, against dist/ after the page build."""
import subprocess
import sys
import unittest
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"


class Markup(HTMLParser):
    """Heading levels, image attributes and the same-origin links of one document."""

    def __init__(self, text):
        super().__init__()
        self.headings = []
        self.images = []
        self.links = []
        self.button_label = None
        self.button_name = None
        self._capturing = False
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag in {"h1", "h2", "h3", "h4", "h5", "h6"}:
            self.headings.append(int(tag[1]))
        if tag == "img":
            self.images.append(attrs)
        if tag == "a" and "language-button" in (attrs.get("class") or "").split():
            self.button_label = attrs.get("aria-label")
        if tag == "span" and (attrs.get("class") or "") == "language-button-label":
            self._capturing = True
        for key in ("href", "src"):
            if (attrs.get(key) or "").startswith("/"):
                self.links.append(urlsplit(attrs[key]))

    def handle_data(self, data):
        if self._capturing:
            self.button_name = data
            self._capturing = False


class MarkupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not (DIST / "index.html").is_file():
            subprocess.run([sys.executable, "scripts/build.py"], cwd=ROOT, check=True)
        cls.pages = sorted(DIST.rglob("*.html"))
        cls.documents = {page: Markup(page.read_text(encoding="utf-8")) for page in cls.pages}

    def test_pages_have_one_heading_outline_without_gaps(self):
        """Every page opens with one h1 and never skips a level."""
        for page, document in self.documents.items():
            levels = document.headings
            self.assertEqual(1, levels.count(1), f"{page}: {levels}")
            self.assertEqual(1, levels[0], f"{page}: {levels}")
            for above, below in zip(levels, levels[1:]):
                self.assertLessEqual(below - above, 1, f"{page}: {levels}")

    def test_images_carry_alt_text_and_dimensions(self):
        """A screenshot without dimensions pushes the text below it while it loads."""
        for page, document in self.documents.items():
            for attrs in document.images:
                reference = attrs.get("src", "?")
                self.assertIn("alt", attrs, f"{page}: {reference}")
                self.assertTrue(attrs["width"].isdigit() and attrs["height"].isdigit(),
                                f"{page}: {reference} {attrs}")

    def test_local_assets_are_versioned(self):
        """Copied assets are linked with a digest so they can be served immutable."""
        for page, document in self.documents.items():
            for link in document.links:
                if not link.path.startswith("/assets/") or "/wasm/" in link.path:
                    continue  # wasm-pack writes that pair after this build; see _headers
                self.assertIn("v=", link.query, f"{page}: {link.geturl()}")

    def test_language_picker_advertises_only_built_locales(self):
        """The directory lists one card per locale whose pages exist."""
        built = {"en"} if (DIST / "index.html").is_file() else set()
        built |= {page.parent.parent.name for page in DIST.glob("*/languages/index.html")}
        for page, document in self.documents.items():
            if page.parent.name != "languages":
                continue
            cards = page.read_text(encoding="utf-8").count("data-language-card")
            self.assertEqual(len(built), cards, f"{page}: built {sorted(built)}")

    def test_language_buttons_name_their_visible_text(self):
        """WCAG 2.5.3: the accessible name contains the text the button shows."""
        checked = 0
        for page, document in self.documents.items():
            if document.button_label is None:
                continue
            checked += 1
            self.assertIn(document.button_name.strip(), document.button_label, str(page))
        self.assertGreater(checked, len(self.documents) // 2)


if __name__ == "__main__":
    unittest.main()
