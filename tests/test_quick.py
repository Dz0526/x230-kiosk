"""Hardware-free checks of the dev-session controls and native lock handshake."""
import http.client
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "deploy"))
import kiosk
import lid
import session

WIFI = """*:01:23:45:67:89:ab:43:WPA2:Home:5G
:01:23:45:67:89:ff:98:WPA2:Home:5G
:02:23:45:67:89:ff:66:WPA3:<b>Office</b>
:03:23:45:67:89:ff:55::
:bad:123:WPA3:Invalid
"""
APPS = """Name: Books
packageName: com.example.books
categories:
    android.intent.category.LAUNCHER
Name: System
packageName: com.example.service
categories:
    android.intent.category.DEFAULT
Name: Invalid
packageName: --foo
categories:
    android.intent.category.LAUNCHER
"""


class Quick(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.tty = root / "tty"
        self.tty.write_text("tty1")
        self.enterContext(patch.object(session, "ACTIVE_TTY", self.tty))
        self.output = self.enterContext(patch.object(session, "output"))
        self.locker = Mock(return_value=True)
        self.server = self.enterContext(session.QuickServer(self.locker))

    def test_session_key_origin_and_tty(self):
        def post(key, origin="null"):
            thread = threading.Thread(target=self.server.handle_request)
            thread.start()
            conn = http.client.HTTPConnection(*self.server.server_address, timeout=3)
            try:
                conn.request("POST", "/lock", key, {"Origin": origin, "Content-Type": "text/plain"})
                response = conn.getresponse()
                response.read()
                return response.status
            finally:
                conn.close()
                thread.join(3)
        key = self.server.key
        self.assertEqual(post(key, "https://example.org"), 403)
        self.assertEqual(post(b"x" * len(key)), 403)
        self.tty.write_text("tty2")
        self.assertEqual(post(key), 403)
        self.locker.assert_not_called()
        self.tty.write_text("tty1")
        self.assertEqual(post(key), 200)
        self.locker.return_value = False
        self.assertEqual(post(key), 503)
        self.server.locker = None
        self.assertEqual(post(key), 409)

    def test_scan_and_native_join(self):
        self.output.side_effect = ["enabled", WIFI]
        status, data = self.server.dispatch("/wifi/scan")
        self.assertEqual(status, 200)
        self.assertEqual(self.output.call_args.args[-1], "yes")
        self.assertNotIn("01:23", json.dumps(data))
        first, second = data["networks"]
        self.assertTrue(first["active"])
        self.assertEqual((first["signal"], first["name"]), (43, "Home:5G"))
        self.assertEqual(second["name"], "<b>Office</b>")
        action = "/" + second["action"]
        with patch.object(subprocess, "Popen") as spawn:
            self.assertEqual(self.server.dispatch("/join/not-a-network")[0], 403)
            self.assertEqual(self.server.dispatch(action)[0], 202)
            args = spawn.call_args.args[0]
            self.assertEqual(args[-6:], (session.NMCLI, "--ask", "device", "wifi", "connect", "02:23:45:67:89:ff"))
            self.assertEqual(self.server.dispatch(action)[0], 403)
            spawn.assert_called_once()
        with patch.object(session.time, "monotonic", return_value=10**12):
            self.assertEqual(self.server.dispatch("/" + first["action"])[0], 409)

    def test_wifi_power_and_permissions(self):
        self.output.side_effect = ["", "disabled", subprocess.CalledProcessError(1, ["nmcli"])]
        self.assertEqual(self.server.dispatch("/wifi/off")[1]["networks"], [])
        self.assertEqual(self.output.call_args_list[0].args, (session.NMCLI, "radio", "wifi", "off"))
        self.assertEqual(self.server.dispatch("/wifi/on")[0], 503)

    def test_volume_and_missing_mixer(self):
        self.output.side_effect = ["Volume: 0.52", "", "Volume: 0.35 [MUTED]"]
        self.assertEqual(self.server.dispatch("/volume/101")[0], 403)
        self.assertEqual(self.server.dispatch("/volume/35")[1], dict(percent=35, muted=True))
        self.assertEqual(self.output.call_args_list[1].args[-1], "35%")
        self.output.side_effect = [FileNotFoundError(), "", "Mono: Playback 20 [55%] [on]"]
        self.assertEqual(self.server.dispatch("/mute")[1], dict(percent=55, muted=False))
        self.output.side_effect = FileNotFoundError()
        self.assertEqual(self.server.dispatch("/audio")[0], 503)

    def test_android_only_launch_listed_apps(self):
        with patch.object(session.os, "access", return_value=False):
            self.assertFalse(self.server.dispatch("/android")[1]["installed"])
        self.output.assert_not_called()
        self.output.side_effect = ["Session:\tRUNNING", APPS, ""]
        with patch.object(session.os, "access", return_value=True):
            data = self.server.dispatch("/android")[1]
        self.assertTrue(data["running"])
        app, = data["apps"]
        self.assertEqual(app["name"], "Books")
        self.assertNotIn("com.example", json.dumps(data))
        with patch.object(self.server, "spawn", return_value=(202, {})) as spawn:
            self.assertEqual(self.server.dispatch("/app/com.example.service")[0], 403)
            self.assertEqual(self.server.dispatch("/" + app["action"])[0], 202)
            spawn.assert_called_once_with("app", session.ANDROID, "app", "launch", "com.example.books")
            self.assertEqual(self.server.dispatch("/android/open")[0], 202)
            self.assertEqual(spawn.call_args.args[-1], "show-full-ui")
        self.assertEqual(self.server.dispatch("/android/stop")[0], 200)
        self.assertEqual(self.output.call_args.args, (session.ANDROID, "session", "stop"))

    def test_only_selected_unchanged_apk_is_opened(self):
        root = self.tty.parent
        folder = root / "Downloads"
        folder.mkdir()
        apk = folder / "Books.apk"
        apk.write_bytes(b"test")
        (folder / "link.apk").symlink_to(self.tty)
        (folder / "hidden.apk.crdownload").touch()
        with patch.object(Path, "home", return_value=root):
            file, = self.server.dispatch("/android/files")[1]["files"]
            self.assertEqual(file["name"], "Books.apk")
            self.assertNotIn(str(root), json.dumps(file))
            apk.rename(root / "old")
            apk.write_bytes(b"other")
            action = "/" + file["action"]
            self.assertEqual(self.server.dispatch(action)[0], 409)
            self.assertEqual(self.server.dispatch(action)[0], 403)
            file, = self.server.dispatch("/android/files")[1]["files"]
            def spawn(kind, *args, pass_fds):
                self.assertEqual(kind, "install")
                fd, = pass_fds
                self.assertEqual(args, (session.ANDROID, "app", "install", f"/proc/self/fd/{fd}"))
                self.assertEqual(Path(args[-1]).read_bytes(), b"other")
                return 202, {}
            with patch.object(self.server, "spawn", side_effect=spawn):
                self.assertEqual(self.server.dispatch("/" + file["action"])[0], 202)

    def test_lock_requires_readiness_then_reuses_locker(self):
        locker = kiosk.Locker()
        children = []
        def start(args, pass_fds, **kwargs):
            self.assertIn("--ready-fd", args)
            self.assertEqual(args[-1], str(pass_fds[0]))
            if children:
                os.write(pass_fds[0], b"\n")
            child = Mock()
            child.poll.return_value = None
            children.append(child)
            return child
        with patch.object(subprocess, "Popen", side_effect=start):
            self.assertFalse(locker.lock())
            self.assertTrue(locker.lock())
            self.assertTrue(locker.lock())
            self.assertEqual(len(children), 2)
            children[-1].poll.return_value = 0
            self.assertTrue(locker.lock())
            self.assertEqual(len(children), 3)

    def test_lid_skips_suspend_on_wrong_peer_or_no_ack(self):
        with patch.object(lid.pwd, "getpwnam", return_value=Mock(pw_uid=1001)), \
             patch.object(socket, "socket") as sock:
            client = sock.return_value.__enter__.return_value
            client.getsockopt.return_value = kiosk.struct.pack("3i", 42, 1002, 100)
            self.assertRaises(OSError, lid.lock_session)
            client.recv.assert_not_called()
            client.getsockopt.return_value = kiosk.struct.pack("3i", 42, 1001, 100)
            client.recv.return_value = b""
            self.assertRaises(OSError, lid.lock_session)
            client.recv.return_value = b"1"
            lid.lock_session()
            client.connect.assert_called_with("\0x230-kiosk-lock-1001")

    def test_lid_rechecks_after_lock(self):
        root = self.tty.parent
        with patch.multiple(lid, DESKTOP=self.tty, POWER=root), patch.object(lid.time, "sleep"), \
             patch.object(lid, "lock_session") as lock, patch.object(lid, "closed") as closed:
            closed.return_value = True
            lock.side_effect = OSError("failed")
            self.assertRaises(OSError, lid.suspend, None, "mem")
            self.assertFalse((root / "state").exists())
            lock.side_effect = None
            closed.side_effect = [True, False, True, True]
            lid.suspend(None, "mem")
            self.assertFalse((root / "state").exists())
            lid.suspend(None, "mem")
            self.assertEqual((root / "state").read_text(), "mem\n")
