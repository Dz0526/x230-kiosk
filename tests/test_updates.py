"""End-to-end update checks on loopback with a disposable main branch."""
import http.client
import io
import json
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
        self.chrome = self.data / ".local/share/x230-kiosk/chrome"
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

    def launch(self):
        if os.getuid() == 0:
            self.skipTest("The kiosk intentionally refuses root")
        for name in ("cage", "google-chrome-stable", "dbus-run-session"):
            exe = self.data / name
            exe.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\n')
            exe.chmod(0o700)
        env = {"PATH": f"{self.data}:{os.environ['PATH']}", "HOME": str(self.data)}
        return subprocess.check_output([self.data / "current/start-kiosk.sh"], env=env, text=True)

    def test_launcher_preserves_current_url(self):
        # Chrome canonicalizes symlinks when given a plain filesystem path.
        output = self.launch()
        url = (self.data / "current/index.html").as_uri()
        self.assertEqual(output.splitlines()[-2:], ["--homepage=" + url, url])
        prefs = json.loads((self.chrome / "Default/Preferences").read_bytes())
        self.assertEqual(prefs["newtab_page_location_override"], url)

    def test_new_tab_preserves_existing_profile(self):
        path = self.chrome / "Profile 1/Preferences"
        path.parent.mkdir(parents=True)
        (self.chrome / "Local State").write_text('{"profile":{"last_used":"Profile 1"}}')
        original = b'{"browser": {"show_home_button": true}}'
        path.write_bytes(original)
        self.launch()
        prefs = json.loads(path.read_bytes())
        self.assertEqual(prefs.pop("newtab_page_location_override"),
                         (self.data / "current/index.html").as_uri())
        self.assertEqual(prefs, json.loads(original))
        self.assertEqual(path.with_name("Preferences.before-x230-tabs").read_bytes(), original)
        self.assertFalse((self.chrome / "Default").exists())
        unchanged = path.stat().st_mtime_ns
        self.launch()
        self.assertEqual(path.stat().st_mtime_ns, unchanged)

    def test_new_tab_skips_in_use_custom_or_invalid_preferences(self):
        path = self.chrome / "Default/Preferences"
        path.parent.mkdir(parents=True)
        lock = self.chrome / "SingletonLock"
        lock.symlink_to("host-123")
        for data in (b'{}', b'{"newtab_page_location_override":"https://example.org/"}', b'{'):
            path.write_bytes(data)
            self.launch()
            self.assertEqual(path.read_bytes(), data)
            lock.unlink(missing_ok=True)
        self.assertFalse(path.with_name("Preferences.before-x230-tabs").exists())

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
