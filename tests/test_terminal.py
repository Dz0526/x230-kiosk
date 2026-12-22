"""Check the local terminal boundaries without spawning a shell or connecting to SSH."""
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
import terminal


class TerminalTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.tty = root / "active"
        self.tty.write_text("tty1")
        self.config = root / ".ssh/config"
        self.config.parent.mkdir()
        self.enterContext(patch.object(terminal, "ACTIVE_TTY", self.tty))
        self.enterContext(patch.object(terminal.shutil, "which", return_value="/bin/test"))
        self.enterContext(patch.object(Path, "home", return_value=root))
        self.page = self.enterContext(patch.object(terminal, "terminal_page", return_value=b"client"))
        self.relay = self.enterContext(patch.object(terminal.TerminalHandler, "relay", autospec=True))
        self.relay.side_effect = lambda handler, *_: handler.send_error(418)
        self.server = self.enterContext(terminal.TerminalServer())
        self.host = "127.0.0.1:" + str(self.server.server_port)
        thread = threading.Thread(target=self.server.serve_forever, args=(.02,))
        thread.start()
        self.addCleanup(thread.join, 2)
        self.addCleanup(self.server.shutdown)

    def request(self, method, path, body=None, **headers):
        with closing(HTTPConnection(*self.server.server_address, timeout=2)) as conn:
            conn.request(method, path, body, headers)
            response = conn.getresponse()
            return response.status, response.headers, response.read()

    def post(self, path, key=None, origin="null"):
        status, _, data = self.request("POST", path, key or self.server.key,
                                       **{"Content-Type": "text/plain", "Origin": origin})
        return status, json.loads(data) if status == 200 else None

    def test_explicit_targets_only(self):
        self.assertEqual(self.post("/targets"), (200, {"targets": ["local"]}))
        self.assertEqual(self.post("/open/macbook-1")[0], 403)
        self.config.write_text("Host *\n  HostName macbook\nHost other omarchy # macbook\n")
        self.assertEqual(self.post("/targets")[1]["targets"], ["local", "omarchy"])
        self.assertEqual(terminal.command("omarchy-2")[-2:], ["ssh", "omarchy"])
        for path in ["/open/other-1", "/open/local-5", "/open/local-1?arg=sh", "/poweroff"]:
            self.assertEqual(self.post(path)[0], 403)
        self.assertEqual(self.post("/open/local-1", key=b"x" * 64)[0], 403)
        self.assertEqual(self.post("/open/local-1", origin="https://example.org")[0], 403)
        self.tty.write_text("tty2")
        self.assertEqual(self.post("/open/local-1")[0], 403)
        self.page.assert_not_called()

    def test_expired_ticket(self):
        with patch.object(terminal.time, "monotonic", return_value=1):
            path = "/" + self.post("/open/local-1")[1]["ticket"] + "/"
        with patch.object(terminal.time, "monotonic", return_value=32):
            self.assertEqual(self.request("GET", path)[0], 403)

    def test_ticket_and_socket_are_each_single_use(self):
        path = "/" + self.post("/open/local-3")[1]["ticket"] + "/"
        self.assertEqual(self.request("GET", path, Host="example.org")[0], 403)
        code, headers, body = self.request("GET", path)
        self.assertEqual((code, body), (200, b"client"))
        self.assertIn("HttpOnly", headers["Set-Cookie"])
        self.assertNotIn(self.server.key.decode(), headers["Set-Cookie"])
        self.assertEqual(self.request("GET", path)[0], 403)
        ws = {"Origin": "http://" + self.host, "Upgrade": "websocket",
              "Sec-WebSocket-Key": "a" * 22 + "==", "Sec-WebSocket-Protocol": "tty",
              "Cookie": headers["Set-Cookie"].split(";")[0]}
        def connect(**changes):
            return self.request("GET", path + "ws", **(ws | changes))[0]
        self.assertEqual(connect(Origin="null"), 403)
        self.assertEqual(connect(Origin="https://example.org"), 403)
        self.assertEqual(connect(Cookie="x230=bad"), 403)
        self.assertEqual(connect(Host="malicious.test"), 403)
        self.tty.write_text("tty2")
        self.assertEqual(connect(), 403)
        self.relay.assert_not_called()
        self.tty.write_text("tty1")
        self.assertEqual(connect(), 418)
        self.assertEqual(connect(), 403)
        self.relay.assert_called_once()
        self.assertEqual(self.relay.call_args.args[1], "local-3")
