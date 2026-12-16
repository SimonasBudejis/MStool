import io
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from mstool import updater


def git(root, *args):
    return updater.git(root, "-c", "user.name=test", "-c", "user.email=test@example.invalid", *args)


class UpdaterTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        git(self.dir, "init", "--quiet", "--bare", "-b", "main", "hub.git")
        git(self.dir, "clone", "--quiet", "hub.git", "dev")
        self.dev = self.dir / "dev"
        git(self.dev, "checkout", "--quiet", "-B", "main")
        self.push("one")
        git(self.dir, "clone", "--quiet", "hub.git", "friend")
        self.friend = self.dir / "friend"

    def push(self, text):
        (self.dev / "app.txt").write_text(text)
        git(self.dev, "add", "app.txt")
        git(self.dev, "commit", "--quiet", "-m", text)
        git(self.dev, "push", "--quiet", "-u", "origin", "main")

    def test_finds_and_applies_an_update(self):
        self.assertEqual(updater.check(self.friend)["state"], "current")
        self.push("two")
        self.assertEqual(updater.check(self.friend)["behind"], 1)
        updater.apply(self.friend)
        self.assertEqual((self.friend / "app.txt").read_text(), "two")
        self.assertEqual(updater.check(self.friend)["state"], "current")

    def test_keeps_hand_edits(self):
        self.push("two")
        (self.friend / "app.txt").write_text("mine")
        with self.assertRaises(ValueError):
            updater.apply(self.friend)
        self.assertEqual((self.friend / "app.txt").read_text(), "mine")

    def test_plain_folder(self):
        self.assertEqual(updater.check(self.dir)["state"], "unknown")


def make_zip(files):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as z:
        for name, text in files.items():
            z.writestr("repo-abc/" + name, text)
    return data.getvalue()


class ZipUpdateTests(unittest.TestCase):
    OLD, NEW = "a" * 40, "b" * 40

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "mstool").mkdir()
        (self.root / "mstool" / "source.json").write_text('{"repo": "someone/MStool"}')
        (self.root / "mstool" / "commit.txt").write_text(self.OLD)
        (self.root / "config.json").write_text("mine")

    def test_installs_and_keeps_personal_files(self):
        data = make_zip({"mstool/__init__.py": "new", "config.json": "theirs"})
        with mock.patch.object(updater, "latest_commit", return_value=self.NEW), \
             mock.patch.object(updater, "download", return_value=data):
            self.assertEqual(updater.check(self.root)["state"], "available")
            updater.apply(self.root)
            self.assertEqual(updater.check(self.root)["state"], "current")
        self.assertEqual((self.root / "mstool" / "__init__.py").read_text(), "new")
        self.assertEqual((self.root / "config.json").read_text(), "mine")

    def test_reads_the_newest_commit(self):
        body = f"001e# service=git-upload-pack\n0000015b{self.NEW} HEAD\0multi_ack\n".encode()
        answer = mock.Mock(status_code=200, content=body)
        with mock.patch.object(updater.requests, "get", return_value=answer):
            self.assertEqual(updater.latest_commit("someone/MStool"), self.NEW)

    def test_rejects_a_bad_download(self):
        for bad in ({"mstool/__init__.py": "x", "../../evil": "x"}, {"other.txt": "x"}):
            with self.assertRaises(ValueError):
                updater.unpack(make_zip(bad), self.root, self.NEW)
        self.assertFalse((self.root / "mstool" / "__init__.py").exists())


if __name__ == "__main__":
    unittest.main()
