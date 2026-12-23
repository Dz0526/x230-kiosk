#!/usr/bin/env python3
"""Serve home releases and signed device updates on the desktop LAN."""
import argparse
import fcntl
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import ipaddress
import json
import os
from pathlib import Path
import secrets
import ssl
import subprocess
import sys
import tarfile
import tempfile
import time
import zipfile

import device
from kiosk import FILES, unpack

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
STATE = Path.home() / ".local/share/x230-publisher"
PORT = 53317
PATHS = ("index.html", "start-kiosk.sh", "assets")


def git(*args):
    return subprocess.check_output(["git", "-C", REPO, *args])


def build(revision=None):
    if revision:
        data = git("archive", "--format=tar", revision, "--", *PATHS)
        with tarfile.open(fileobj=io.BytesIO(data)) as archive:
            files = {item.name: archive.extractfile(item).read() for item in archive
                     if item.isfile() and FILES.fullmatch(item.name)}
    else:
        paths = [REPO / name for name in PATHS[:2]] + list((REPO / "assets").iterdir())
        files = {p.relative_to(REPO).as_posix(): p.read_bytes() for p in paths
                 if FILES.fullmatch(p.relative_to(REPO).as_posix()) and not p.is_symlink()}

    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        for name in sorted(files):
            archive.writestr(zipfile.ZipInfo(name), files[name])
    payload = stream.getvalue()
    unpack(payload)
    for name, content in files.items():
        if name.endswith(".js"):
            subprocess.run(["node", "--check"], input=content, check=True)
    return payload


def publish_device(main="refs/heads/main"):
    # Never sign working-tree content, even on a manual home preview.
    paths = ["deploy/" + name for name in device.FILES]
    revision = git("rev-list", "-1", main, "--", *paths).decode().strip()
    bundle = STATE / "device.bin"
    key, public = STATE / "device.key", STATE / "device.pub"
    if not revision:
        raise ValueError("No committed device files on main")
    sequence = 0
    if bundle.exists():
        old = json.loads(bundle.read_bytes()[64:])
        if old["revision"] == revision:
            return
        sequence = old["sequence"]
    data = git("archive", "--format=tar", revision, "--", *paths)
    with tarfile.open(fileobj=io.BytesIO(data)) as archive:
        files = {item.name.removeprefix("deploy/"): archive.extractfile(item).read().decode()
                 for item in archive if item.isfile()}
    device.validate(files)
    release = dict(format=1, revision=revision, sequence=max(sequence + 1, time.time_ns() // 1000000),
                   files=files)
    content = json.dumps(release, sort_keys=True, ensure_ascii=False).encode()
    if len(content) + 64 > device.LIMIT:
        raise ValueError("Device release too large")
    if not key.exists():
        if public.exists() or bundle.exists():
            raise ValueError("Restore the missing device signing key")
        subprocess.run(["openssl", "genpkey", "-algorithm", "ED25519", "-out", key], check=True)
        key.chmod(0o600)
    if not public.exists():
        subprocess.run(["openssl", "pkey", "-in", key, "-pubout", "-out", public], check=True)
    with tempfile.NamedTemporaryFile(dir=STATE) as tmp:
        tmp.write(content)
        tmp.flush()
        signature = subprocess.check_output(["openssl", "pkeyutl", "-sign", "-inkey", key,
                                             "-rawin", "-in", tmp.name])
    blob = signature + content
    device.verify(blob, public)
    device.atomic(bundle, blob, 0o600)
    print("Published device", revision, flush=True)


def publish(working_tree=False):
    with (STATE / "lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if not working_tree:
            try:
                publish_device()
            except Exception as exc:
                print("Keeping previous device release:", exc, file=sys.stderr, flush=True)
        marker = STATE / "last-main"
        revision = git("rev-list", "-1", "refs/heads/main", "--", *PATHS).decode().strip()
        if not working_tree and marker.exists() and marker.read_text() == revision:
            return
        payload = build(None if working_tree else revision)
        temp = STATE / "home.tmp"
        temp.write_bytes(payload)
        temp.replace(STATE / "home.zip")
        marker.write_text(revision)
        print("Published", hashlib.sha256(payload).hexdigest(), flush=True)


def initialize(address):
    interface = ipaddress.IPv4Interface(address)
    if (not interface.network.is_private or
            interface.ip in (interface.network.network_address, interface.network.broadcast_address)):
        raise SystemExit("Specify a private LAN address with prefix, e.g. 192.168.11.11/24")
    STATE.mkdir(parents=True, exist_ok=False)
    subprocess.run([
        "openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256",
        "-noenc", "-days", "3650", "-subj", "/CN=X230 LAN",
        "-addext", f"subjectAltName=IP:{interface.ip}",
        "-keyout", STATE / "server.key", "-out", STATE / "server.crt"
    ], check=True)
    (STATE / "interface").write_text(str(interface))
    (STATE / "feed").write_text(f"https://{interface.ip}:{PORT}/{secrets.token_urlsafe(24)}")
    publish(working_tree=True)
    setup()


def setup():
    # Privileged bootstrap files and the signed release come from the same
    # commit, even if a checkout or commit occurs during packaging.
    code = secrets.token_hex(8)
    names = (*device.FILES, "profile.sh", "tty1", "device.py", "x230-device")
    with (STATE / "lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        main = git("rev-parse", "refs/heads/main").decode().strip()
        publish_device(main)
        device.verify((STATE / "device.bin").read_bytes(), STATE / "device.pub")
        data = git("archive", "--format=tar", main, "--", *("deploy/" + n for n in names))
        with (tarfile.open(fileobj=io.BytesIO(data)) as source,
              tarfile.open(STATE / "setup.tmp", "w:gz") as archive):
            for name in names:
                item = source.getmember("deploy/" + name)
                if not item.isfile():
                    raise ValueError("Invalid setup file: " + name)
                item.name = "x230-setup/" + name
                archive.addfile(item, source.extractfile(item))
            for name in ("device.pub", "device.bin", "home.zip", "server.crt", "feed"):
                archive.add(STATE / name, "x230-setup/" + name, recursive=False)
        bundle = STATE / "setup.tgz"
        (STATE / "setup.tmp").replace(bundle)
        (STATE / "setup-code").write_text(code)
    host = ipaddress.ip_interface((STATE / "interface").read_text()).ip
    print(f"Setup (24h): https://{host}:{PORT}/{code}")
    print("SHA256:", hashlib.sha256(bundle.read_bytes()).hexdigest())


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass  # Keep URLs out of logs.

    def do_GET(self):
        if self.path == self.server.feed:
            package = STATE / "home.zip"
        elif self.path == self.server.feed + "/device" and (STATE / "device.bin").is_file():
            package = STATE / "device.bin"
        elif self.path == "/" + (STATE / "setup-code").read_text() and \
                time.time() < (STATE / "setup.tgz").stat().st_mtime + 86400:
            package = STATE / "setup.tgz"
        else:
            self.send_error(404)
            return
        content = package.read_bytes()
        etag = '"' + hashlib.sha256(content).hexdigest() + '"'
        if self.headers.get("If-None-Match") == etag:
            self.send_response(304)
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Cache-Control", "no-store")
        self.send_header("ETag", etag)
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)


class Server(ThreadingHTTPServer):
    def __init__(self):
        interface = ipaddress.ip_interface((STATE / "interface").read_text())
        self.network = interface.network
        self.feed = "/" + (STATE / "feed").read_text().rsplit("/", 1)[1]
        self.tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.tls.load_cert_chain(STATE / "server.crt", STATE / "server.key")
        self.next_check = 0
        super().__init__((str(interface.ip), PORT), Handler)

    def verify_request(self, request, client_address):
        request.settimeout(5)
        return ipaddress.ip_address(client_address[0]) in self.network

    def finish_request(self, request, address):
        try:
            with self.tls.wrap_socket(request, server_side=True) as sock:
                super().finish_request(sock, address)
        except OSError:
            pass

    def service_actions(self):
        if time.monotonic() >= self.next_check:
            self.next_check = time.monotonic() + 30
            try:
                publish()
            except Exception as exc:
                print("Keeping previous release:", exc, file=sys.stderr, flush=True)


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("init", "publish", "serve", "setup"))
    parser.add_argument("interface", nargs="?")
    args = parser.parse_args()
    if args.action == "init":
        if not args.interface:
            parser.error("init needs an IPv4 address and prefix")
        initialize(args.interface)
    elif args.action == "publish":
        publish(working_tree=True)
    elif args.action == "setup":
        setup()
    else:
        with Server() as server:
            server.serve_forever(poll_interval=2)
