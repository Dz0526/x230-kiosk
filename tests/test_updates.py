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
import tarfile
import threading
import unittest
from unittest.mock import patch
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "deploy"))
import desktop
import device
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
        for name in (*desktop.PATHS, "deploy"):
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

    def test_launcher_leaves_startup_tabs_to_chrome(self):
        url = (self.data / "current/index.html").as_uri()
        args = self.launch().splitlines()
        self.assertIn("--homepage=" + url, args)
        self.assertNotIn(url, args)
        path = self.chrome / "Default/Preferences"
        prefs = json.loads(path.read_bytes())
        self.assertEqual(prefs["newtab_page_location_override"], url)
        prefs["session"] = {"restore_on_startup": 1}
        path.write_text(json.dumps(prefs))
        self.assertEqual(self.launch().splitlines(), args)
        self.assertEqual(json.loads(path.read_bytes()), prefs)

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

    def test_new_tab_repairs_stale_local_lock_without_removing_it(self):
        path = self.chrome / "Default/Preferences"
        path.parent.mkdir(parents=True)
        original = b'{"session":{"restore_on_startup":1}}'
        path.write_bytes(original)
        lock = self.chrome / "SingletonLock"
        owner = f"{os.uname().nodename}-99999999"  # Outside Linux's PID range.
        lock.symlink_to(owner)
        self.launch()
        self.assertEqual(os.readlink(lock), owner)
        self.assertEqual(json.loads(path.read_bytes()), {
            "session": {"restore_on_startup": 1},
            "newtab_page_location_override": (self.data / "current/index.html").as_uri(),
        })
        self.assertEqual(path.with_name("Preferences.before-x230-tabs").read_bytes(), original)

    def test_new_tab_repairs_chrome_defaults_after_profile_switch(self):
        key = "newtab_page_location_override"
        url = (self.data / "current/index.html").as_uri()
        profiles = {"Default": "", "Profile 1": "chrome://newtab/",
                    "Profile 2": "chrome://new-tab-page/", "Profile 3": None}
        for name, value in profiles.items():
            path = self.chrome / name / "Preferences"
            path.parent.mkdir(parents=True)
            path.write_text(json.dumps({key: value}))
        (self.chrome / "Local State").write_text('{"profile":{"last_used":"Profile 1"}}')
        (self.chrome / "Profile 4").mkdir()
        (self.data / "Preferences").write_bytes(b'{}')
        (self.chrome / "Profile 5").symlink_to(self.data)
        (self.chrome / "Profile 6").mkdir()
        (self.chrome / "Profile 6/Preferences").write_bytes(b'{')
        (self.chrome / "Guest Profile").mkdir()
        (self.chrome / "Guest Profile/Preferences").write_bytes(b'{}')
        self.launch()
        for name in profiles:
            self.assertEqual(json.loads((self.chrome / name / "Preferences").read_bytes()), {key: url})
        self.assertFalse((self.chrome / "Profile 4/Preferences").exists())
        self.assertEqual((self.data / "Preferences").read_bytes(), b'{}')
        self.assertEqual((self.chrome / "Profile 6/Preferences").read_bytes(), b'{')
        self.assertEqual((self.chrome / "Guest Profile/Preferences").read_bytes(), b'{}')
        path = self.chrome / "Default/Preferences"
        path.write_text(json.dumps({key: "chrome://newtab/"}))
        self.launch()
        self.assertEqual(json.loads(path.read_bytes()), {key: url})
        self.assertEqual(json.loads(path.with_name("Preferences.before-x230-tabs").read_bytes()), {key: ""})

    def test_new_tab_skips_in_use_or_unknown_locks(self):
        path = self.chrome / "Default/Preferences"
        path.parent.mkdir(parents=True)
        path.write_bytes(b'{}')
        lock = self.chrome / "SingletonLock"
        host = os.uname().nodename
        for owner in (f"{host}-{os.getpid()}", f"{host}-unknown", f"other-{host}-99999999"):
            lock.symlink_to(owner)
            self.launch()
            self.assertEqual(path.read_bytes(), b'{}')
            self.assertEqual(os.readlink(lock), owner)
            lock.unlink()
        lock.touch()
        self.launch()
        self.assertEqual(path.read_bytes(), b'{}')
        self.assertFalse(path.with_name("Preferences.before-x230-tabs").exists())

    def test_new_tab_skips_custom_or_invalid_preferences(self):
        path = self.chrome / "Default/Preferences"
        path.parent.mkdir(parents=True)
        for data in (b'{"newtab_page_location_override":"https://example.org/"}', b'{'):
            path.write_bytes(data)
            self.launch()
            self.assertEqual(path.read_bytes(), data)
        self.assertFalse(path.with_name("Preferences.before-x230-tabs").exists())

    def enroll(self):
        # Keep every destination in this fixture even when testing paired files.
        self.base = self.data / "lib"
        self.base.mkdir()
        self.device = self.data / "state"
        (self.device / "inbox").mkdir(parents=True)
        self.inbox = self.device / "inbox/update"
        self.enterContext(patch.multiple(device, BASE=self.base, STATE=self.device))
        self.enterContext(patch.dict(device.FILES, {
            name: tuple(str(self.base / item.lstrip("/")) for item in paths)
            for name, paths in device.FILES.items()
        }))
        self.enterContext(patch.object(kiosk, "BASE", self.base))
        for name in ("server.crt", "feed", "device.pub"):
            shutil.copy(self.state / name, self.base / name)
        (self.base / "device-enabled").touch()
        for name in (*device.CORE, "power.py", "maintenance.py"):
            for path in device.targets(name):
                path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(self.repo / "deploy" / name, path)
                path.chmod(0o755 if name == "maintenance.py" else 0o644)
        self.signed = self.state / "device.bin"
        self.original_blob = self.signed.read_bytes()
        with patch.object(sys, "stdin") as stdin:
            stdin.buffer = io.BytesIO(self.original_blob)
            device.run("enroll")
        self.monitor = kiosk.Updates()
        self.monitor.run_check()
        self.assertEqual(self.monitor.status()["device"]["state"], "current")
        self.assertFalse(self.inbox.exists())

    def test_device_stage_boot_and_rollback(self):
        self.enroll()
        with tarfile.open(self.state / "setup.tgz") as archive:
            self.assertNotIn("x230-setup/device.key", archive.getnames())
            self.assertEqual(archive.extractfile("x230-setup/device.pub").read(),
                             (self.base / "device.pub").read_bytes())
        for suffix in ("/device.key", "/device/other"):
            conn, feed = kiosk.connection()
            with closing(conn):
                conn.request("GET", feed + suffix)
                self.assertEqual(conn.getresponse().status, 404)
        page = self.repo / "index.html"
        page.write_text(page.read_text() + "\n")
        self.commit()
        desktop.publish()
        self.assertEqual(self.signed.read_bytes(), self.original_blob)
        program = self.repo / "deploy/maintenance.py"
        original = program.read_bytes()
        released = original + b"\n# New settings\n"
        program.write_bytes(released)
        self.commit()
        program.write_bytes(b"not committed")
        desktop.publish()
        self.monitor.run_check()
        info = self.monitor.status()["device"]
        self.assertEqual(info["state"], "ready")
        self.assertEqual(self.inbox.read_bytes(), self.signed.read_bytes())
        self.assertNotIn(b"not committed", self.inbox.read_bytes())
        self.assertEqual((self.base / "x230-os").read_bytes(), original)
        self.monitor.run_check()  # 304 still reports pending
        self.assertEqual(self.monitor.status()["device"], info)
        with patch.object(kiosk, "connection", side_effect=ConnectionRefusedError):
            self.monitor.run_check()
            self.assertEqual(self.monitor.status()["device"]["next"], info["next"])
            device.run("boot")  # no server is required
        self.assertEqual(device.status()["revision"][:8], info["next"])
        self.assertFalse((self.base / "terminal.py").exists())
        for path in device.targets("maintenance.py"):
            self.assertEqual(path.read_bytes(), released)
            self.assertEqual(path.stat().st_mode & 0o777, 0o755)
        device.run("boot")
        (self.device / "status.json").unlink()
        with patch.object(device, "write_targets") as write:
            device.run("boot")
            write.assert_not_called()
        self.assertEqual(device.status()["revision"][:8], info["next"])
        device.run("rollback")
        device.run("boot")
        self.assertTrue(device.status()["paused"])
        for path in device.targets("maintenance.py"):
            self.assertEqual(path.read_bytes(), original)
        device.run("resume")
        device.run("boot")
        self.assertEqual((self.base / "x230-os").read_bytes(), released)
        self.inbox.write_bytes(self.original_blob)
        with self.assertRaises(ValueError):
            device.run("boot")
        self.assertEqual((self.base / "x230-os").read_bytes(), released)

    def test_device_paired_settings_and_disabled_features(self):
        self.enroll()
        rule = "99-x230-kiosk-brightness.rules"
        source = self.repo / "deploy" / rule
        for path in device.targets(rule):
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(source, path)
            path.chmod(0o644)
        (self.base / "power.py").unlink()
        source.write_text(source.read_text() + "\n# new panel rule\n")
        self.commit()
        desktop.publish()
        self.monitor.run_check()
        with patch.object(device, "refresh_backlight") as refresh:
            device.run("boot")
            self.assertIn(rule, refresh.call_args.args[0])
        for path in device.targets(rule):
            self.assertEqual(path.read_bytes(), source.read_bytes())
        self.assertFalse((self.base / "power.py").exists())
        with patch.object(device.subprocess, "run") as udev:
            device.refresh_backlight([rule])
            self.assertEqual(udev.call_count, 2)
            self.assertIn("--subsystem-match=backlight", udev.call_args.args[0])

    def test_device_rejects_bad_inputs_without_breaking_home(self):
        self.enroll()
        bad = self.original_blob[:120] + b"!" + self.original_blob[121:]
        self.signed.write_bytes(bad)
        self.monitor.run_check()
        self.assertEqual(self.monitor.status()["device"]["state"], "error")
        self.assertEqual(self.monitor.status()["state"], "idle")
        self.assertFalse(self.inbox.exists())
        self.inbox.write_bytes(bad)
        with self.assertRaises(ValueError):
            device.run("boot")
        self.inbox.unlink()
        self.inbox.symlink_to(self.base / "kiosk.py")
        with self.assertRaises(OSError):
            device.run("boot")
        self.inbox.unlink()
        os.mkfifo(self.inbox)
        with self.assertRaises(ValueError):
            device.run("boot")
        self.inbox.unlink()
        self.inbox.write_bytes(b"x" * (device.LIMIT + 1))
        with self.assertRaises(ValueError):
            device.run("boot")
        self.assertEqual(device.status()["installed"], device.digest(self.original_blob))
        self.signed.write_bytes(self.original_blob)
        self.monitor.run_check()
        self.assertFalse(self.inbox.exists())
        device.run("boot")
        self.assertIsNone(device.status()["error"])
        (self.repo / "deploy/kiosk.py").write_text("invalid python !!!")
        self.commit()
        with self.assertRaises(SyntaxError):
            desktop.publish_device()
        self.assertEqual(self.signed.read_bytes(), self.original_blob)
        with self.assertRaises(ValueError):
            device.validate({**json.loads(self.original_blob[64:])["files"], "../unknown": "x"})

    def test_device_local_edits_and_interrupted_transaction(self):
        self.enroll()
        programs = ("kiosk.py", "power.py")
        before = {name: (self.base / name).read_bytes() for name in programs}
        for name in programs:
            (self.repo / "deploy" / name).write_bytes(before[name] + b"\n# upgrade\n")
        self.commit()
        desktop.publish()
        self.monitor.run_check()
        (self.base / "power.py").write_bytes(b"# local")
        with self.assertRaises(ValueError):
            device.run("boot")
        self.assertEqual((self.base / "kiosk.py").read_bytes(), before["kiosk.py"])
        self.assertEqual((self.base / "power.py").read_bytes(), b"# local")
        (self.base / "power.py").write_bytes(before["power.py"])
        write = device.write_targets

        def interrupt(name, data):
            write(name, data)
            raise KeyboardInterrupt

        with patch.object(device, "write_targets", side_effect=interrupt), self.assertRaises(KeyboardInterrupt):
            device.run("boot")
        self.assertNotEqual((self.base / "kiosk.py").read_bytes(), before["kiosk.py"])
        device.run("boot")
        self.assertEqual(device.status()["error"], "recovered")
        self.assertTrue(device.status()["paused"])
        for name in programs:
            self.assertEqual((self.base / name).read_bytes(), before[name])
        device.run("resume")
        with (patch.object(device, "write_targets", side_effect=[OSError("write failed"), None, None]),
              self.assertRaises(OSError)):
            device.run("boot")
        self.assertTrue(device.status()["paused"])
        device.run("resume")
        device.run("boot")
        self.assertFalse(device.status()["paused"])
        self.assertIsNone(device.status()["error"])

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
