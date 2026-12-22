"""Exercise the loopback interface with a fake internal panel only."""
from contextlib import closing
from http.client import HTTPConnection
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "deploy"))
import brightness


class BrightnessTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(folder)
        self.active = self.root / "active"
        self.active.write_text("tty1\n")
        self.enterContext(patch.multiple(brightness, BACKLIGHT=self.root, ACTIVE_TTY=self.active))
        self.server = self.enterContext(brightness.BrightnessServer())
        thread = threading.Thread(target=self.server.serve_forever, args=(0.02,))
        thread.start()
        self.addCleanup(thread.join, 2)
        self.addCleanup(self.server.shutdown)

    def panel(self, name="intel_backlight", maximum=200, level=72):
        panel = self.root / name
        panel.mkdir()
        (panel / "max_brightness").write_text(str(maximum))
        setting = panel / "brightness"
        setting.write_text(str(level))
        return setting

    def post(self, path, *, key=None, origin="null"):
        with closing(HTTPConnection(*self.server.server_address, timeout=2)) as conn:
            headers = {"Content-Type": "text/plain", "Origin": origin}
            conn.request("POST", path, key or self.server.key, headers)
            response = conn.getresponse()
            data = response.read()
            return response.status, json.loads(data) if response.getheader("Content-Type") == "application/json" else None

    def test_only_internal_panel_and_read_without_change(self):
        other = self.panel("ddcci0")
        self.assertEqual(self.post("/status"), (404, {"error": "missing"}))
        fallback = self.panel("acpi_video0", 7, 3)
        self.assertEqual(self.post("/set/5")[1]["percent"], 14)
        self.assertEqual(int(fallback.read_text()), 1)
        target = self.panel()
        self.assertEqual(self.post("/status")[1]["percent"], 36)
        self.assertEqual(target.read_text(), "72")
        for percent in (5, 49, 100):
            code, data = self.post(f"/set/{percent}")
            self.assertEqual((code, data["percent"]), (200, percent))
            self.assertEqual(int(target.read_text()), percent * 2)
        self.assertEqual(int(fallback.read_text()), 1)
        self.assertEqual(other.read_text(), "72")

    def test_require_local_session_active_tty_and_valid_percent(self):
        setting = self.panel()
        for suffix in ["0", "-1", "4", "101", "05", "50.0", "30?arg=x", "../brightness", ""]:
            self.assertEqual(self.post("/set/" + suffix)[0], 403)
        for path in ["/reboot", "/check", "/poweroff"]:
            self.assertEqual(self.post(path)[0], 403)
        self.assertEqual(self.post("/set/30", key=b"x" * 64)[0], 403)
        self.assertEqual(self.post("/set/30", origin="https://example.org")[0], 403)
        self.active.write_text("tty2")
        self.assertEqual(self.post("/set/30"), (403, {"error": "inactive"}))
        self.assertEqual(setting.read_text(), "72")

    def test_permissions_and_invalid_driver_values(self):
        setting = self.panel()
        with patch.object(Path, "write_text", side_effect=PermissionError):
            self.assertEqual(self.post("/set/30"), (403, {"error": "permission"}))
        for maximum in ["0", "-1", "not-a-level"]:
            (setting.parent / "max_brightness").write_text(maximum)
            self.assertEqual(self.post("/set/50"), (503, {"error": "device"}))
        self.assertEqual(setting.read_text(), "72")
