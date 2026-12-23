"""Exercise the maintenance file rules without loading Kodi or using a real profile."""

import os
import sqlite3
import sys
import time
import unittest
import zipfile
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "repo" / "script.pirate.maintenance"))
from resources.lib import housekeeping as hk


class MaintenanceTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.cache = self.home / "cache"
        self.packages = self.home / "addons/packages"
        self.user = self.home / "userdata"
        self.thumbs = self.user / "Thumbnails"
        self.database = self.user / "Database"
        self.paths = {"home": self.home, "temp": self.cache, "profile": self.user,
                      "thumbnails": self.thumbs, "database": self.database}
        self.now = int(time.time())

    def scan(self, scopes=hk.ALL, measure=False):
        def translate(key):
            return str(self.paths[key.split("://")[1]])
        return hk.Plan(translate, lambda: None, scopes, self.now).scan(measure)

    def clean(self, plan=None, scopes=hk.ALL):
        return (plan or self.scan()).clean(scopes, lambda *args: None)

    def put(self, path, data=b"keep", age=2 * hk.DAY):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        os.utime(path, (self.now - age,) * 2)
        return path

    def package(self, version="1.0.1", age=3600, name=None):
        path = self.packages / (name or "test.plugin-" + version + ".zip")
        path.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("test.plugin/addon.xml", '<addon id="test.plugin" version="%s"/>' % version)
        os.utime(path, (self.now - age,) * 2)
        return path

    def index(self, name, url):
        self.database.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(str(self.database / name))) as db:
            db.execute("CREATE TABLE IF NOT EXISTS texture (cachedurl TEXT)")
            db.execute("INSERT INTO texture VALUES (?)", (url,))
            db.commit()

    def test_eligibility_and_exact_bytes(self):
        remove = [self.package("2.1.4-1"), self.package("1.0+matrix", name="test.plugin-1.0 matrix.zip"),
                  self.put(self.cache / "filecache023.cache"), self.put(self.cache / "archive_cache/10025-abcdeeef.fi")]
        keep = [self.package("1.0.3", hk.PACKAGE_GRACE - 1), self.package("1.0.4", -20),
                self.package(name="other.id-1.0.1.zip"), self.put(self.packages / "unrelated.zip"),
                self.put(self.cache / "filecache002.cache", age=150), self.put(self.cache / "unrelated.tmp"),
                self.put(self.cache / "commoncache.db"), self.put(self.cache / "important.cache"),
                self.put(self.user / "addon_data/plugin.video.pirate/settings.xml"),
                self.put(self.user / "Database/MyVideos131.db")]
        expected = sum(p.stat().st_size for p in remove)
        contents = {p: p.read_bytes() for p in keep}
        scan = self.scan()
        self.assertEqual(scan.eligible(hk.ALL), (len(remove), expected))
        self.assertEqual(scan.report.files[hk.PACKAGES], 6)
        self.assertEqual(scan.report.sizes[hk.PACKAGES], sum(p.stat().st_size for p in self.packages.iterdir()))
        report = self.clean(scan)
        self.assertTrue(report.complete)
        self.assertEqual(report.freed, expected)
        self.assertEqual(sum(report.removed.values()), len(remove))
        self.assertFalse(any(p.exists() for p in remove))
        self.assertEqual(self.clean().freed, 0)
        self.assertEqual(contents, {p: p.read_bytes() for p in keep})

    def test_interrupted_downloads_require_ownership(self):
        payload = self.package(age=2).read_bytes()[:73]
        marker = self.put(self.home / "addons/test.plugin/addon.xml")
        part = self.put(self.packages / "test.plugin-1.0.2.zip.part", payload)
        broken = self.put(self.packages / "test.plugin-1.0.3.zip", payload)
        keep = [marker, self.put(self.packages / "unknown.id-1.0.2.zip.part", payload),
                self.put(self.packages / "test.plugin-1.0.1.zip.tmp", payload, age=30),
                self.put(self.packages / "test.plugin-1.0.5.zip.partial", b"unrelated")]
        self.assertEqual(self.clean().freed, len(payload) * 2)
        self.assertFalse(part.exists() or broken.exists())
        self.assertTrue(all(p.exists() for p in keep))

    def test_pirate_temporary_files(self):
        data = self.user / "addon_data"
        shortcuts = data / "script.pirate.shortcuts"
        temp = self.put(shortcuts / ".pirate-import-wcc_1256")
        logos = data / "plugin.video.pirate/tv_guide/channel_logos_v2"
        logo = self.put(logos / "example.png")
        scratch = self.put(logos / "example.png.221.tmp")
        self.assertEqual(self.clean().removed[hk.PIRATE], 1)
        self.assertTrue(temp.exists() and logo.exists() and not scratch.exists())
        marker = self.put(shortcuts / ".pirate-v2-imported")
        self.assertEqual(self.clean().removed[hk.PIRATE], 1)
        self.assertTrue(not temp.exists() and marker.exists())

    def test_all_texture_indexes_protect_images(self):
        keep = self.put(self.thumbs / "a/ab12cd34.jpg", b"\xff\xd8\xffindexed")
        previous = self.put(self.thumbs / "b/bb12cd34.jpg", keep.read_bytes())
        unknown = self.put(self.thumbs / "f/fb12cd34.jpg", b"not a JPEG")
        orphan = self.put(self.thumbs / "c/cb12cd34.jpg", keep.read_bytes())
        self.index("Textures13.db", r"b\bb12cd34.jpg")
        self.index("Textures14.db", "a/ab12cd34.jpg")
        indexes = {p: p.read_bytes() for p in self.database.iterdir()}
        self.assertEqual(self.clean().freed, len(keep.read_bytes()))
        self.assertFalse(orphan.exists())
        self.assertTrue(previous.exists() and unknown.exists())
        self.assertEqual(indexes, {p: p.read_bytes() for p in self.database.iterdir()})

    def test_unknown_or_changed_texture_index_keeps_art(self):
        art = self.put(self.thumbs / "c/cb12cd34.jpg", b"\xff\xd8\xffimage")
        self.assertFalse(self.clean().complete)
        self.index("Textures14.db", "a/ab12cd34.jpg")
        plan = self.scan()
        self.assertEqual(plan.eligible(hk.ALL)[0], 1)
        self.index("Textures14.db", "c/cb12cd34.jpg")
        self.assertEqual(self.clean(plan).changed, 1)
        self.put(self.database / "Textures13.db", b"not sqlite")
        self.assertFalse(self.clean().complete)
        self.assertTrue(art.exists())

    def test_monitoring_never_builds_a_delete_list(self):
        size = self.package().stat().st_size
        self.put(self.thumbs / "d/d0123456.png")
        plan = self.scan((), measure=True)
        self.assertEqual(plan.report.sizes[hk.PACKAGES], size)
        self.assertEqual(plan.report.sizes[hk.THUMBNAILS], 4)
        self.assertEqual(plan.candidates, [])

    def test_confirmed_snapshot_does_not_expand(self):
        first = self.put(self.cache / "filecache123.cache")
        gone = self.put(self.cache / "filecache124.cache")
        plan = self.scan()
        first.write_bytes(b"changed")
        gone.unlink()
        later = self.package()
        result = self.clean(plan)
        self.assertEqual((result.freed, result.changed), (0, 2))
        self.assertTrue(first.exists() and later.exists())

    def test_failure_or_no_op_never_counts_as_freed(self):
        path = self.package()
        for err in (PermissionError(13, "locked"), None):
            with patch.object(hk.os, "remove", side_effect=err):
                result = self.clean()
            self.assertEqual((result.freed, result.failures), (0, 1))
            self.assertTrue(path.exists())
        with patch.object(hk.os, "scandir", side_effect=PermissionError(13, "denied")):
            self.assertIn(hk.PACKAGES, self.scan().report.problems)

    def test_interruption_preserves_partial_totals(self):
        def stop(index, total, kind):
            if index == 1:
                raise hk.Interrupted(32015)
        self.put(self.cache / "filecache101.cache")
        self.put(self.cache / "filecache102.cache")
        plan = self.scan()
        with self.assertRaises(hk.Interrupted):
            plan.clean(hk.ALL, stop)
        self.assertEqual(plan.report.freed, 4)
        self.assertEqual(len(list(self.cache.iterdir())), 1)

    def test_links_and_unresolved_locations(self):
        source = self.put(self.home / "media")
        self.cache.mkdir()
        os.link(str(source), str(self.cache / "filecache123.cache"))
        self.paths["temp"] = "special://temp"
        plan = self.scan()
        self.assertFalse(plan.report.complete)
        self.assertEqual(self.clean(plan).freed, 0)
        self.assertTrue(source.exists())
        with self.assertRaises(ValueError):
            hk.directory(self.home.anchor)


if __name__ == "__main__":
    unittest.main()
