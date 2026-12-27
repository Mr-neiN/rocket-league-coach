import hashlib
import io
import json
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import update

GOOD = {"coach.pyw": b"new coach", "engine.py": b"new engine", "extra.py": b"added", "FlipCoach.dll": b"new dll"}


def zipped(files, top=update.TOP):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name, content in files.items():
            z.writestr(top + name, content)
    return out.getvalue()


def answer(tag="v9.0.0", **asset):
    a = {"name": "x.zip", "digest": "sha256:ab", "browser_download_url": update.DOWNLOADS + "v9.0.0/x.zip", **asset}
    return lambda url, limit: json.dumps({"tag_name": tag, "assets": [a]}).encode()


class Newer(unittest.TestCase):
    def test_only_newer(self):
        self.assertEqual(update.newer(answer())["version"], "9.0.0")
        for tag in ("v" + update.VERSION, "v0.1.0", "v0.9.99", "nonsense"):
            self.assertIsNone(update.newer(answer(tag)))

    def test_compares_numbers_not_text(self):
        with mock.patch.object(update, "VERSION", "0.9.0"):
            self.assertIsNotNone(update.newer(answer("v0.10.0")))

    def test_ignores_what_it_cannot_trust(self):
        for bad in ({"digest": None}, {"digest": "md5:ab"}, {"name": "x.exe"},
                    {"browser_download_url": "https://example.com/x.zip"}):
            self.assertIsNone(update.newer(answer(**bad)), bad)

    def test_offline(self):
        def offline(*_):
            raise OSError
        self.assertIsNone(update.newer(offline))
        self.assertIsNone(update.newer(lambda *_: b"<html>"))


class Install(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.folder, self.plugin = Path(t.name) / "app", Path(t.name) / "plugins" / "FlipCoach.dll"
        self.folder.mkdir()
        self.plugin.parent.mkdir()
        self.old = {"coach.pyw": b"old coach", "engine.py": b"old engine", "FlipCoach.dll": b"old dll",
                    "history.jsonl": b"tries", "raw.jsonl": b"raw", "settings.json": b"{}"}
        for name, content in self.old.items():
            (self.folder / name).write_bytes(content)
        self.plugin.write_bytes(b"old dll")

    def now(self):
        return {f.name: f.read_bytes() for f in self.folder.iterdir() if f.is_file()}

    def run_it(self, data=None, sha=None, check=lambda folder: True):
        data = zipped(GOOD) if data is None else data
        release = {"version": "9.0.0", "url": "x", "sha256": sha or hashlib.sha256(data).hexdigest()}
        update.install(release, self.folder, lambda *_: data, self.plugin, check)

    def refused(self, *a, **kw):
        with self.assertRaises(update.UpdateError) as e:
            self.run_it(*a, **kw)
        self.assertEqual(self.now(), self.old)
        self.assertEqual(self.plugin.read_bytes(), b"old dll")
        return str(e.exception)

    def test_good(self):
        self.run_it()
        self.assertEqual(self.now(), {**self.old, **GOOD})  # tries and settings are untouched
        self.assertEqual((self.folder / "previous" / "coach.pyw").read_bytes(), b"old coach")
        self.assertEqual(self.plugin.read_bytes(), b"new dll")
        self.assertEqual([f.read_bytes() for f in self.plugin.parent.glob("*.old")], [b"old dll"])

    def test_checks_the_new_version_before_touching_this_one(self):
        seen = []
        def check(folder):
            seen.append(((folder / "coach.pyw").read_bytes(), self.now() == self.old))
            return False
        self.assertIn("doesn't start", self.refused(check=check))
        self.assertEqual(seen, [(b"new coach", True)])

    def test_tampered_or_cut_off(self):
        self.assertIn("damaged", self.refused(sha="0" * 64))
        self.assertIn("damaged", self.refused(data=b"not a zip"))

    def test_files_that_do_not_belong(self):
        for name in ("history.jsonl", "settings.json", "../evil.py", "sub/evil.py", "evil.exe", "C:evil.py"):
            self.assertIn("don't belong", self.refused(data=zipped({**GOOD, name: b"x"})), name)
        self.assertIn("don't belong", self.refused(data=zipped(GOOD, top="elsewhere/")))
        self.assertIn("incomplete", self.refused(data=zipped({"engine.py": b"x"})))

    def test_puts_everything_back_if_a_file_is_stuck(self):
        real, calls = os.replace, []
        def stuck(a, b):
            calls.append(b)
            if len(calls) == 3:
                raise PermissionError
            real(a, b)
        with mock.patch.object(update.os, "replace", stuck):
            self.assertIn("own folder", self.refused())

    def test_plugin_not_installed(self):
        self.plugin.unlink()
        self.run_it()
        self.assertFalse(self.plugin.exists())

    def test_never_over_a_git_checkout(self):
        (self.folder / ".git").mkdir()
        self.assertIn("git", self.refused())


class Changed(unittest.TestCase):
    def test_waits_until_files_settle(self):
        with tempfile.TemporaryDirectory() as t:
            f = Path(t) / "coach.pyw"
            f.write_text("1")
            c = update.Changes(Path(t))
            self.assertFalse(c.settled())
            (Path(t) / "history.jsonl").write_text("a try")
            (Path(t) / "test_x.py").write_text("a test")
            self.assertFalse(c.settled() or c.settled())
            os.utime(f, (1, 1))
            self.assertFalse(c.settled())  # just changed
            os.utime(f, (2, 2))
            self.assertFalse(c.settled())  # still changing
            self.assertTrue(c.settled())
            c.forget()
            self.assertFalse(c.settled())

    def test_a_broken_coach_does_not_count_as_working(self):
        with tempfile.TemporaryDirectory() as t:
            (Path(t) / "coach.pyw").write_text("import nothing_like_this")
            self.assertFalse(update.works(Path(t)))
        self.assertTrue(update.works(Path(update.__file__).resolve().parent))


if __name__ == "__main__":
    unittest.main()
