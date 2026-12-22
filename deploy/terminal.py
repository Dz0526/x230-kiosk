"""On-demand ttyd for the local dev session. No ttyd TCP listener."""
from contextlib import contextmanager
import http.client
from http.cookies import CookieError, SimpleCookie
from pathlib import Path
import re
import secrets
import select
import shutil
import socket
from socketserver import ThreadingMixIn
import subprocess
import tempfile
import threading
import time

from session import Handler, LocalServer

ACTIVE_TTY = Path("/sys/class/tty/tty0/active")
HOSTS = ("local", "omarchy", "macbook")
SLOTS = {f"{host}-{n}": host for host in HOSTS for n in range(1, 5)}


def targets():
    # Only explicit aliases. Don't run ssh (or any Match exec hooks) to list them.
    names = {"local"}
    if shutil.which("ssh"):
        try:
            for line in (Path.home() / ".ssh/config").read_text().splitlines():
                words = line.partition("#")[0].lower().split()
                if words[:1] == ["host"]:
                    names.update(words[1:])
        except (OSError, UnicodeError):
            pass
    return [name for name in HOSTS if name in names]


def command(slot):
    host = SLOTS[slot]
    args = ["tmux", "-L", "x230", "new-session", "-A", "-s", slot]
    return args if host == "local" else args + ["ssh", host]


@contextmanager
def backend(slot):
    # A short, private path also keeps ttyd from truncating the .sock suffix.
    with tempfile.TemporaryDirectory(prefix="x230-", dir="/tmp") as folder:
        path = folder + "/tty.sock"
        args = ["ttyd", "-i", path, "-O", "-W", "-o", "-P", "60",
                "-t", "disableLeaveAlert=true", "-t", "disableReconnect=true",
                "-t", "titleFixed=X230 · " + slot, "-t", "fontSize=16",
                "-t", "rendererType=dom", "--", *command(slot)]
        with subprocess.Popen(args, cwd=Path.home(), stdin=subprocess.DEVNULL,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              start_new_session=True) as proc:
            try:
                with socket.socket(socket.AF_UNIX) as sock:
                    sock.settimeout(3)
                    for _ in range(100):
                        if proc.poll() is not None:
                            break
                        try:
                            sock.connect(path)
                        except (FileNotFoundError, ConnectionRefusedError):
                            time.sleep(.02)
                            continue
                        yield sock
                        return
                    raise OSError("ttyd could not open its private socket")
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    proc.kill()


def terminal_page():
    # ttyd embeds the offline terminal client. Fetch it once, without opening a PTY.
    with backend("local-1") as sock:
        sock.sendall(b"GET / HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n")
        with http.client.HTTPResponse(sock) as response:
            response.begin()
            if response.status != 200:
                raise OSError("Missing ttyd client")
            return response.read()


class TerminalHandler(Handler):
    def do_GET(self):
        host = f"127.0.0.1:{self.server.server_port}"
        match = re.fullmatch(r"/([a-f0-9]{48})/(|token|ws)", self.path)
        if not match or self.headers.get_all("Host") != [host]:
            return self.send_error(403)
        ticket, route = match.groups()
        if not route:
            secret = self.server.claim(ticket)
            if not secret:
                return self.send_error(403, "Reopen Terminal from X230 Home")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Security-Policy", "frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Set-Cookie", f"x230={secret}; Path=/{ticket}/ws; Max-Age=30; HttpOnly; SameSite=Strict")
            self.end_headers()
            self.wfile.write(self.server.page)
            return
        if route == "token":
            # ttyd asks for its Basic Auth token. Authentication happens here.
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"token":""}')
            return

        try:
            cookie = SimpleCookie(self.headers.get("Cookie", "")).get("x230")
        except CookieError:
            return self.send_error(403)
        origin = "http://" + host
        key = self.headers.get("Sec-WebSocket-Key", "")
        if (not cookie or self.headers.get_all("Origin") != [origin]
                or self.headers.get("Upgrade", "").lower() != "websocket"
                or self.headers.get("Sec-WebSocket-Protocol") != "tty"
                or not re.fullmatch(r"[A-Za-z0-9+/]{22}==", key)
                or ACTIVE_TTY.read_text().strip() != "tty1"):
            return self.send_error(403)
        slot = self.server.claim(ticket, cookie.value)
        if not slot:
            return self.send_error(403)
        try:
            self.relay(slot, host, origin, key)
        except OSError:
            # Closing a browser tab can reset either end of the connection.
            return

    def relay(self, slot, host, origin, key):
        # Forward only a fixed handshake. ttyd handles the WebSocket protocol.
        with backend(slot) as sock:
            sock.sendall((f"GET /ws HTTP/1.1\r\nHost: {host}\r\nOrigin: {origin}\r\n"
                          "Upgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Version: 13\r\n"
                          f"Sec-WebSocket-Protocol: tty\r\nSec-WebSocket-Key: {key}\r\n\r\n").encode())
            peers = {sock: self.connection, self.connection: sock}
            while True:
                for source in select.select(list(peers), [], [])[0]:
                    data = source.recv(65536)
                    if not data:
                        return
                    peers[source].sendall(data)


class TerminalServer(ThreadingMixIn, LocalServer):
    daemon_threads = True
    handler = TerminalHandler
    routes = {"/targets", *("/open/" + slot for slot in SLOTS)}

    def __init__(self):
        super().__init__()
        self.lock = threading.Lock()
        self.pending = {}
        self.page = None

    def claim(self, ticket, cookie=None):
        # The link can open exactly one document. Only that document's cookie
        # may authorize one WebSocket, even if the URL remains in history.
        with self.lock:
            entry = self.pending.get(ticket)
            if not entry or time.monotonic() >= entry[1]:
                return None
            slot, deadline, secret = entry
            if secret is None and cookie is None:
                secret = secrets.token_hex(32)
                self.pending[ticket] = (slot, deadline, secret)
                return secret
            if secret and cookie and secrets.compare_digest(secret.encode(), cookie.encode()):
                del self.pending[ticket]
                return slot
        return None

    def dispatch(self, path):
        if ACTIVE_TTY.read_text().strip() != "tty1":
            return 403, {"error": "inactive"}
        if not shutil.which("ttyd") or not shutil.which("tmux"):
            return 503, {"error": "missing"}
        available = targets()
        if path == "/targets":
            return 200, {"targets": available}
        slot = path.removeprefix("/open/")
        if SLOTS.get(slot) not in available:
            return 403, {"error": "unknown"}
        with self.lock:
            if self.page is None:
                try:
                    self.page = terminal_page()
                except (OSError, http.client.HTTPException):
                    return 503, {"error": "backend"}
            now = time.monotonic()
            self.pending = {k: v for k, v in self.pending.items() if v[1] > now}
            ticket = secrets.token_hex(24)
            self.pending[ticket] = (slot, now + 30, None)
            return 200, {"ticket": ticket}
