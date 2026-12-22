#!/usr/bin/env python3
"""Run the X230 power controls for the lifetime of a local dev session."""
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import pwd
import secrets
import subprocess
import sys
import threading

ACTIONS = {
    "/poweroff": ("-h", "-P", "now"),
    "/reboot": ("-r", "now"),
}


def request_shutdown(args):
    # Never prompt, use a cached password, or pass browser text to the shell.
    if Path("/sys/class/tty/tty0/active").read_text().strip() != "tty1":
        return False
    result = subprocess.run(
        ["/usr/bin/sudo", "-kn", "--", "/sbin/shutdown", *args],
        stdin=subprocess.DEVNULL, timeout=10,
    )
    return result.returncode == 0


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        # file: pages have an opaque Origin. The private session key, never
        # served over HTTP, distinguishes our home from other opaque origins.
        key = self.server.key
        if (self.path not in ACTIONS or
                self.headers.get_all("Host") != [f"127.0.0.1:{self.server.server_port}"] or
                self.headers.get_all("Origin") != ["null"] or
                self.headers.get_all("Content-Length") != [str(len(key))] or
                "Transfer-Encoding" in self.headers or
                self.headers.get_content_type() != "text/plain" or
                not secrets.compare_digest(self.rfile.read(len(key)), key)):
            self.send_error(403)
            return
        if not self.server.requested:
            try:
                self.server.requested = request_shutdown(ACTIONS[self.path])
            except (OSError, subprocess.TimeoutExpired) as exc:
                print("X230 power:", exc, file=sys.stderr, flush=True)
        self.send_response(204 if self.server.requested else 503)
        self.send_header("Access-Control-Allow-Origin", "null")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()


class PowerServer(HTTPServer):
    # Serialize power requests, including requests from different tabs.
    def __init__(self):
        super().__init__(("127.0.0.1", 0), Handler)
        self.key = secrets.token_hex(32).encode("ascii")
        self.requested = False

    def get_request(self):
        sock, address = super().get_request()
        sock.settimeout(2)
        return sock, address

    def write_config(self, path):
        tmp = path.with_suffix(".tmp")
        tmp.unlink(missing_ok=True)
        home = (path.parent / "current/index.html").as_uri()
        with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as config:
            config.write(f'if (window === top && location.href === {json.dumps(home)}) {{\n')
            config.write(f'  document.currentScript.dataset.port = "{self.server_port}";\n')
            config.write(f'  document.currentScript.dataset.key = "{self.key.decode()}";\n')
            config.write('}\n')
        tmp.replace(path)


def main(command):
    if (pwd.getpwuid(os.getuid()).pw_name != "dev" or not os.isatty(0) or
            os.ttyname(0) != "/dev/tty1" or not Path("/etc/gentoo-release").exists()):
        return subprocess.call(command)
    os.umask(0o077)
    config = Path.home() / ".local/share/x230-kiosk/power-session.js"
    try:
        server = PowerServer()
        server.write_config(config)
    except OSError as exc:
        print("X230 power unavailable:", exc, file=sys.stderr)
        return subprocess.call(command)
    with server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            return subprocess.call(command)
        finally:
            config.unlink(missing_ok=True)
            server.shutdown()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
