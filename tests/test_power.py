"""Loopback power control tests. The shutdown command is always mocked."""
from contextlib import closing
from http.client import HTTPConnection
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "deploy"))
import power


class PowerTests(unittest.TestCase):
    def setUp(self):
        self.run = self.enterContext(patch.object(power.subprocess, "run"))
        self.run.return_value.returncode = 0
        active = self.enterContext(patch.object(Path, "read_text", return_value="tty1\n"))
        self.active = active
        self.server = self.enterContext(power.PowerServer())
        thread = threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.server.shutdown)

    def send(self, route, *, method="POST", data=None, headers=None):
        with closing(HTTPConnection(*self.server.server_address, timeout=3)) as conn:
            fields = {"Content-Type": "text/plain;charset=UTF-8", "Origin": "null"}
            fields.update(headers or {})
            conn.request(method, route, self.server.key if data is None else data, fields)
            response = conn.getresponse()
            response.read()
            return response.status

    def test_only_authenticated_local_post(self):
        self.assertEqual(self.server.server_address[0], "127.0.0.1")
        for headers in ({"Origin": "https://example.com"}, {"Host": "localhost"},
                        {"Content-Type": "application/json"}, {"Origin": ""}):
            self.assertEqual(self.send("/reboot", headers=headers), 403)
        self.assertEqual(self.send("/poweroff", method="GET"), 501)
        for path in ("/shutdown", "/reboot?args=-f", "/reboot/"):
            self.assertEqual(self.send(path), 403)
        self.assertEqual(self.send("/poweroff", data=b""), 403)
        with power.PowerServer() as other:
            self.assertEqual(self.send("/reboot", data=other.key), 403)
        self.active.return_value = "tty2\n"
        self.assertEqual(self.send("/poweroff"), 503)
        self.run.assert_not_called()

    def test_poweroff_only_once(self):
        self.assertEqual(self.send("/poweroff"), 204)
        self.send("/reboot")
        self.run.assert_called_once_with(
            ["/usr/bin/sudo", "-kn", "--", "/sbin/shutdown", "-h", "-P", "now"],
            stdin=power.subprocess.DEVNULL, timeout=10,
        )

    def test_denied_request_can_be_retried(self):
        self.run.return_value.returncode = 1
        self.assertEqual(self.send("/reboot"), 503)
        self.run.return_value.returncode = 0
        self.assertEqual(self.send("/reboot"), 204)
        self.assertEqual(self.run.call_args.args[0],
                         ["/usr/bin/sudo", "-kn", "--", "/sbin/shutdown", "-r", "now"])

    def test_private_config(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "power-session.js"
            self.server.write_config(path)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertIn(self.server.key, path.read_bytes())


if __name__ == "__main__":
    unittest.main()
