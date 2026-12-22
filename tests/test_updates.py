"""End-to-end update checks on loopback with a disposable main branch."""
import http.client
import io
import os
from pathlib import Path
import shutil
import ssl
import subprocess
from contextlib import closing
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "deploy"))
import desktop
import kiosk


class Updates(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        self.repo = root / "repo"
        self.state = root / "server"
        self.data = root / "client"
        self.repo.mkdir()
        self.data.mkdir()
        for name in desktop.PATHS:
            source = desktop.REPO / name
            if source.is_dir():
                shutil.copytree(source, self.repo / name)
            else:
                shutil.copyfile(source, self.repo / name)
        self.enterContext(patch.multiple(desktop, STATE=self.state, PORT=0, REPO=self.repo))
        self.enterContext(patch.multiple(kiosk, DATA=self.data, BASE=self.state))
        desktop.git("init", "-q", "-b", "main")
        self.commit()
        desktop.initialize("127.0.0.1/8")
        self.bundle = self.state / "home.zip"
        kiosk.manage("seed")
        self.original = kiosk.version("current")
        self.server = desktop.Server()
        self.addCleanup(self.server.server_close)
        feed = self.state / "feed"
        feed.write_text(feed.read_text().replace(":0/", f":{self.server.server_port}/"))
        worker = threading.Thread(target=self.server.serve_forever, daemon=True)
        worker.start()
        self.addCleanup(worker.join)
        self.addCleanup(self.server.shutdown)

    def commit(self):
        desktop.git("add", ".")
        desktop.git("-c", "user.email=test@example.com", "-c", "user.name=test",
                    "-c", "commit.gpgsign=false", "commit", "-qm", "Release")

    @unittest.skipIf(os.getuid() == 0, "The kiosk intentionally refuses root")
    def test_launcher_preserves_current_url(self):
        # Chrome canonicalizes symlinks when given a plain filesystem path.
        for name in ("cage", "google-chrome-stable", "dbus-run-session"):
            exe = self.data / name
            exe.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\n')
            exe.chmod(0o700)
        env = {"PATH": f"{self.data}:{os.environ['PATH']}", "HOME": str(self.data)}
        output = subprocess.check_output([self.data / "current/start-kiosk.sh"], env=env, text=True)
        url = (self.data / "current/index.html").as_uri()
        self.assertEqual(output.splitlines()[-2:], ["--homepage=" + url, url])

    def test_main_only_and_rollback(self):
        page = self.repo / "index.html"
        page.write_text(page.read_text().replace("X230 ホーム", "New home"))
        desktop.publish()
        kiosk.manage("update")
        self.assertEqual(kiosk.version("current"), self.original)
        self.commit()
        page.write_text("unsaved edit")
        desktop.publish()
        kiosk.manage("update")
        self.assertIn("New home", (self.data / "current/index.html").read_text())
        new = kiosk.version("current")
        self.assertNotEqual(new, self.original)
        kiosk.manage("rollback")
        kiosk.manage("update")
        self.assertEqual(kiosk.version("current"), self.original)
        kiosk.manage("resume")
        self.assertEqual(kiosk.version("current"), new)
        self.commit()
        with self.assertRaises(ValueError):
            desktop.publish()
        kiosk.manage("update")
        self.assertEqual(kiosk.version("current"), new)

    def test_reject_invalid_downloads_and_unknown_hosts(self):
        buf = io.BytesIO(self.bundle.read_bytes())
        with zipfile.ZipFile(buf, "a") as archive:
            archive.writestr("../outside", "no")
        self.bundle.write_bytes(buf.getvalue())
        with self.assertRaises(ValueError):
            kiosk.manage("update")
        self.assertFalse((self.data / "outside").exists())
        self.bundle.write_bytes(b"incomplete")
        with self.assertRaises(zipfile.BadZipFile):
            kiosk.manage("update")
        conn, path = kiosk.connection()
        with closing(conn):
            conn.request("GET", "/server.key")
            self.assertEqual(conn.getresponse().status, 404)
        with self.assertRaises(ssl.SSLCertVerificationError):
            http.client.HTTPSConnection("127.0.0.1", self.server.server_port, timeout=3).request("GET", path)
        self.server.shutdown()
        self.server.server_close()
        with self.assertRaises(OSError):
            kiosk.manage("update")
        kiosk.manage("seed")
        self.assertEqual(kiosk.version("current"), self.original)
        self.assertTrue((self.data / "current/assets/home.js").is_file())


if __name__ == "__main__":
    unittest.main()
