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

    def test_menu_tracks_launcher_across_downloads_and_rollback(self):
        monitor = kiosk.Updates()
        monitor.run_check()  # HTTP 304
        self.assertEqual(monitor.status()["state"], "idle")
        self.assertTrue(monitor.status()["checked"])
        self.assertFalse(monitor.status()["restart"])

        def release(name):
            with (self.repo / name).open("a") as f:
                f.write("\n")
            self.commit()
            desktop.publish()
            self.assertEqual(monitor.status(check=True)["state"], "checking")
            with patch.object(monitor, "report", wraps=monitor.report) as report:
                monitor.run_check()
                self.assertIn((("downloading", 100), {}), report.call_args_list)
                self.assertEqual(report.call_args.args, ("verifying",))
            self.assertEqual(monitor.status()["state"], "idle")

        release("index.html")
        self.assertNotEqual(monitor.status()["version"], self.original)
        self.assertFalse(monitor.status()["restart"])
        release("start-kiosk.sh")
        self.assertTrue(monitor.status()["restart"])
        kiosk.manage("rollback")
        with patch.object(kiosk, "connection") as connect:
            self.assertEqual(monitor.status(check=True)["state"], "paused")
            monitor.run_check()
            connect.assert_not_called()
        self.assertFalse(monitor.status()["restart"])
        kiosk.manage("resume")
        release("assets/home.css")
        monitor.run_check()  # HTTP 304 must not clear restart
        self.assertTrue(monitor.status()["restart"])
        self.assertFalse(kiosk.Updates().status()["restart"])

        last = monitor.status()
        self.bundle.write_bytes(b"bad")
        monitor.run_check()
        failed = monitor.status()
        self.assertEqual((failed["state"], failed["error"]), ("error", "invalid"))
        self.assertTrue(failed["restart"])
        self.assertEqual(failed["checked"], last["checked"])
        self.assertEqual(failed["version"], last["version"])

    def test_local_menu_check_is_authenticated_and_coalesced(self):
        updates = kiosk.Updates()
        server = self.enterContext(kiosk.UpdateServer(updates))
        thread = threading.Thread(target=server.serve_forever, args=(0.02,))
        thread.start()
        self.addCleanup(thread.join, 2)
        self.addCleanup(server.shutdown)

        def post(path, key=server.key, origin="null"):
            with closing(http.client.HTTPConnection(*server.server_address, timeout=2)) as conn:
                conn.request("POST", path, key, {"Content-Type": "text/plain", "Origin": origin})
                response = conn.getresponse()
                body = response.read()
                if response.status == 403:
                    return None
                self.assertEqual(response.status, 200)
                self.assertEqual(response.getheader("Access-Control-Allow-Origin"), "null")
                self.assertNotIn(server.key, body)
                self.assertNotIn((self.state / "feed").read_bytes(), body)
                return json.loads(body)

        with patch.object(kiosk, "connection", side_effect=ConnectionRefusedError):
            updates.run_check()
        self.assertIsNone(post("/status", key=b"f" * 64))
        self.assertIsNone(post("/check", origin="https://example.com"))
        self.assertIsNone(post("/reboot"))
        self.assertEqual(post("/status")["error"], "connection")
        self.assertEqual(post("/check")["state"], "checking")

        started, resume = threading.Event(), threading.Event()
        def download(report):
            report("downloading", 37)
            started.set()
            resume.wait(3)

        with patch.object(kiosk, "update", side_effect=download) as download_mock:
            worker = threading.Thread(target=updates.poll, daemon=True)
            worker.start()
            try:
                self.assertTrue(started.wait(2))
                state = post("/check")
                self.assertEqual((state["state"], state["progress"]), ("downloading", 37))
                self.assertIsNone(state["error"])
                resume.set()
                for _ in range(100):
                    if post("/status")["state"] == "idle":
                        break
                self.assertEqual(post("/status")["state"], "idle")
                download_mock.assert_called_once()
                started.clear()
                self.assertEqual(post("/check")["state"], "checking")
                self.assertTrue(started.wait(2))
                self.assertEqual(download_mock.call_count, 2)
            finally:
                updates.stop()
                resume.set()
                worker.join(2)
        self.assertFalse(worker.is_alive())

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
