"""Authenticated loopback requests from the top-level X230 home page."""
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
import secrets
import select
import socket
import sys
import threading


@contextmanager
def serve(path, server_type, *args):
    """Missing loopback or a read-only directory must not stop Chrome."""
    server = None
    try:
        server = server_type(*args)
        server.write_config(path)
    except OSError as exc:
        if server:
            server.server_close()
        print(f"X230 {path.stem} unavailable:", exc, file=sys.stderr, flush=True)
        yield
        return
    # Wait for a real request or shutdown instead of waking each service twice
    # a second to poll the HTTPServer shutdown flag.
    with server:
        reader, writer = socket.socketpair()

        def listen():
            while True:
                ready, _, _ = select.select([server, reader], [], [], server.idle_timeout)
                if reader in ready:
                    break
                if server in ready:
                    server.handle_request()
                else:
                    server.on_idle()

        worker = threading.Thread(target=listen, daemon=True)
        worker.start()
        try:
            yield
        finally:
            writer.close()
            worker.join()
            reader.close()
            path.unlink(missing_ok=True)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        # file: pages have an opaque Origin. The private session key, never
        # served over HTTP, distinguishes our home from other opaque origins.
        key = self.server.key
        if (self.path not in self.server.routes or
                self.headers.get_all("Host") != [f"127.0.0.1:{self.server.server_port}"] or
                self.headers.get_all("Origin") != ["null"] or
                self.headers.get_all("Content-Length") != [str(len(key))] or
                "Transfer-Encoding" in self.headers or
                self.headers.get_content_type() != "text/plain" or
                not secrets.compare_digest(self.rfile.read(len(key)), key)):
            self.send_error(403)
            return
        status, data = self.server.dispatch(self.path)
        self.send_response(status)
        self.send_header("Access-Control-Allow-Origin", "null")
        self.send_header("Cache-Control", "no-store")
        if data is not None:
            self.send_header("Content-Type", "application/json")
        self.end_headers()
        if data is not None:
            self.wfile.write(json.dumps(data).encode())


class LocalServer(HTTPServer):
    """Each service gets its own port and capability for this login."""
    handler = Handler
    idle_timeout = None

    def __init__(self):
        super().__init__(("127.0.0.1", 0), self.handler)
        self.key = secrets.token_hex(32).encode("ascii")

    def on_idle(self):
        """Called by serve() only for services with an idle timeout."""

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
