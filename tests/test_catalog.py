import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from catalog import digest, load_catalog, normalize, parse_index
from refresh import refresh


def archive(version, timestamp, architecture="x86_64", project="uflinux"):
    return {f"uflinux-test+doc-{version}.apk": {
        "name": "uflinux-test+doc", "version": version, "arch": architecture, "hashes": "1"*40,
        "project": project, "description": "Test: docs", "build-time": timestamp,
        "url": "javascript:example", "provides": ["cmd:test=1.0"], "depends": ["so:libx.so", "cmd:test"]
    }}


class CatalogTests(unittest.TestCase):
    def test_manifest_fields_and_architecture(self):
        pkg, = parse_index(archive("1.0-r0", 42, "noarch"), "x86_64")
        self.assertEqual(pkg["description"], "Test: docs")
        self.assertEqual(pkg["depends"], ["so:libx.so", "cmd:test"])
        self.assertEqual(pkg["provides"], ["cmd:test=1.0"])
        self.assertEqual(pkg["packageArchitecture"], "noarch")
        self.assertEqual(pkg["projectUrl"], "")
        self.assertIn("uflinux-test%2Bdoc-1.0-r0.apk", pkg["downloadUrl"])

    def test_kernel_download_uses_unified_origin(self):
        pkg, = parse_index(archive("7.0-r1", 1, project="kernel"), "x86_64")
        self.assertEqual(pkg["repository"], "kernel")
        self.assertTrue(pkg["downloadUrl"].startswith("https://repo.uflinux.org/apk/v3.25/uflinux/x86_64/"))

    def test_every_project_the_feed_publishes_is_catalogued(self):
        for project, repository in (("uflinux", "uflinux"), ("apps", "uflinux-apps"),
                                    ("apps-extra", "uflinux-apps-extra"), ("kernel", "kernel")):
            with self.subTest(project=project):
                pkg, = parse_index(archive("1.0-r1", 1, project=project), "x86_64")
                self.assertEqual(pkg["repository"], repository)

    def test_a_project_the_feed_newly_adds_is_reported_not_dropped(self):
        with self.assertRaisesRegex(ValueError, "Unknown project.*horizon"):
            parse_index(archive("1.0-r1", 1, project="horizon"), "x86_64")

    def test_latest_and_digest_independent_of_input_order(self):
        older = parse_index(archive("1.0-r0", 40), "x86_64")
        latest = parse_index(archive("1.0-r2", 42), "x86_64")
        apps = parse_index(archive("1.0-r1", 41, project="apps"), "x86_64")
        first = normalize(older + latest + apps)
        second = normalize(apps + latest + older)
        self.assertEqual(digest(first), digest(second))
        self.assertEqual(
            [(pkg["repository"], pkg["version"]) for pkg in first["packages"] if pkg["latest"]],
            [("uflinux", "1.0-r2"), ("uflinux-apps", "1.0-r1")],
        )

    def test_live_build_rejects_missing_or_malformed_source(self):
        for fixture in (OSError("unavailable"), b"not an index"):
            with self.subTest(fixture=fixture), patch("catalog.fetch") as get:
                if isinstance(fixture, OSError):
                    get.side_effect = fixture
                else:
                    get.return_value = fixture
                with self.assertRaisesRegex(ValueError, r"manifest\.json"):
                    load_catalog()


class RefreshTests(unittest.TestCase):
    @patch("refresh.urlopen")
    @patch("refresh.fetch")
    @patch("refresh.load_catalog")
    def test_refresh_only_on_change(self, load, fetch, post):
        load.return_value = normalize([])
        fetch.return_value = digest(load.return_value).encode()
        refresh("https://example.org", "https://example.org/hook")
        post.assert_not_called()

        fetch.return_value = b"a" * 64
        response = MagicMock(status=200)
        post.return_value.__enter__.return_value = response
        refresh("https://example.org", "https://example.org/hook")
        self.assertEqual(post.call_args.args[0].get_method(), "POST")

        post.reset_mock()
        load.side_effect = OSError("index unavailable")
        with self.assertRaises(OSError):
            refresh("https://example.org", "https://example.org/hook")
        post.assert_not_called()
