"""Offline checks for the public page and its assets under a Pages project path."""

from html.parser import HTMLParser
from pathlib import Path
import re
import unittest
from urllib.parse import unquote, urlsplit
import xml.etree.ElementTree as ET


SITE = Path(__file__).resolve().parents[1] / "site"
REPO = "https://github.com/JaredReabow/Mediatovideo-Converter"


class Page(HTMLParser):
    """Record tags and visible text without adding a browser dependency."""

    def __init__(self):
        super().__init__()
        self.tags, self.text = [], []
        self.feed((SITE / "index.html").read_text(encoding="utf-8"))
        self.close()

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))

    def handle_data(self, data):
        self.text.append(data)


class SiteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.page = Page()
        cls.tags = [tag for tag, _ in cls.page.tags]
        cls.copy = " ".join(" ".join(cls.page.text).split())

    def test_landmarks_and_accessibility(self):
        for tag in ("main", "h1", "header", "footer", "nav"):
            self.assertEqual(self.tags.count(tag), 1, tag)
        first_link = next(attrs for tag, attrs in self.page.tags if tag == "a")
        self.assertEqual(first_link["href"], "#main-content")
        self.assertIn(("main", {"id": "main-content"}), self.page.tags)
        self.assertEqual(self.tags.count("details"), self.tags.count("summary"))
        for tag, attrs in self.page.tags:
            if tag == "img":
                self.assertIn("alt", attrs)
                self.assertGreater(int(attrs["width"]), 0)
                self.assertGreater(int(attrs["height"]), 0)

    def test_links_and_project_relative_assets(self):
        ids = [attrs["id"] for _, attrs in self.page.tags if "id" in attrs]
        self.assertEqual(len(ids), len(set(ids)))
        external = set()
        for tag, attrs in self.page.tags:
            for key in ("href", "src"):
                if key not in attrs:
                    continue
                value = attrs[key]
                url = urlsplit(value)
                if url.scheme or url.netloc:
                    self.assertEqual((tag, key), ("a", "href"))
                    external.add(value)
                    continue
                if url.fragment:
                    self.assertIn(url.fragment, ids)
                if url.path:
                    path = unquote(url.path)
                    self.assertFalse(path.startswith("/"), value)
                    target = (SITE / path).resolve()
                    self.assertIn(SITE, target.parents)
                    self.assertIn(target.suffix, {".css", ".svg", ".png", ".webp", ".jpg"})
                    self.assertTrue(target.is_file(), value)
                    self.assertGreater(target.stat().st_size, 0)
                else:
                    self.assertTrue(url.fragment, value)
        self.assertEqual(external, {
            REPO,
            REPO + "/issues",
            REPO + "/releases/tag/v0.5.0-support-files",
            REPO + "/releases/tag/v0.5.1-support-files",
            "https://jaredreabow.itch.io/mediatovideo-converter",
            "https://apps.microsoft.com/detail/9nf5wrhr0t4l",
        })

    def test_no_remote_dependencies_or_scripts(self):
        self.assertFalse({"script", "iframe", "object", "embed", "base", "form"} & set(self.tags))
        for _, attrs in self.page.tags:
            self.assertFalse(any(key.startswith("on") or key == "srcset" for key in attrs))
        css = (SITE / "styles.css").read_text(encoding="utf-8")
        self.assertNotRegex(css, r"(?i)@import|url\(")
        for path in SITE.glob("assets/*.svg"):
            svg = ET.parse(path).getroot()
            ids = {node.get("id") for node in svg.iter()}
            for node in svg.iter():
                self.assertNotIn(node.tag.split("}")[-1], {"script", "foreignObject", "style"})
                for key, value in node.items():
                    name = key.split("}")[-1]
                    self.assertFalse(name.startswith("on"))
                    if name == "href":
                        self.assertTrue(value.startswith("#"))
                        self.assertIn(value[1:], ids)
                    for ref in re.findall(r"url\(([^)]+)\)", value):
                        self.assertTrue(ref.startswith("#"))
                        self.assertIn(ref[1:], ids)

    def test_release_and_purchase_status(self):
        self.assertIn("macOS 13+ Apple silicon Upcoming", self.copy)
        self.assertIn("Windows 10 or 11 x64 Available · A$2.10 in Australia", self.copy)
        self.assertIn("Ubuntu 24.04 x64 Available now · US$1.35+", self.copy)
        self.assertIn("Get for Windows · A$2.10", self.copy)
        self.assertIn("Get for Linux · US$1.35+", self.copy)
        self.assertIn("Both editions are one-time purchases", self.copy)
        self.assertIn("In Australia, Windows is A$2.10 on the Microsoft Store", self.copy)
        self.assertIn("Linux starts at US$1.35 on itch.io", self.copy)
        self.assertIn("Prices may vary by region", self.copy)
        self.assertIn("one-time purchase", self.copy)
        self.assertNotIn("Coming to macOS, Windows and Ubuntu", self.copy)
        links = {attrs.get("href") for tag, attrs in self.page.tags if tag == "a"}
        self.assertIn("https://jaredreabow.itch.io/mediatovideo-converter", links)
        self.assertIn("https://apps.microsoft.com/detail/9nf5wrhr0t4l", links)
        self.assertIn(REPO + "/releases/tag/v0.5.0-support-files", links)
        self.assertIn(REPO + "/releases/tag/v0.5.1-support-files", links)

    def test_linux_source_kit_labels_match_release_links(self):
        html = (SITE / "index.html").read_text(encoding="utf-8")
        for version in ("0.5.1", "0.5.0"):
            link = REPO + f"/releases/tag/v{version}-support-files"
            self.assertRegex(
                html,
                rf'<a\b[^>]*href="{re.escape(link)}"[^>]*>FFmpeg source kit · {re.escape(version)}</a>',
            )

    def test_customer_guidance(self):
        for topic in ("preview frame", "Export all", ".media", "MKV", "MP4", "Audio",
                      "Setup & help", "read access", "offline", "local log", "public"):
            self.assertIn(topic, self.copy)
