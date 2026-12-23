"""Authenticated loopback requests from the top-level X230 home page."""
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import select
import socket
import stat
import subprocess
import sys
import threading
import time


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


# Quick settings run without sudo. Secrets for new networks stay in nmcli's
# native prompt and never enter a browser request, URL or command argument.
ACTIVE_TTY = Path("/sys/class/tty/tty0/active")
NMCLI = "/usr/bin/nmcli"
ANDROID = "/usr/bin/waydroid"


def output(*args, timeout=3):
    return subprocess.run(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, env=dict(os.environ, LC_ALL="C.UTF-8"),
                          check=True, timeout=timeout).stdout.decode("utf-8", "replace").strip()


def audio(action=None):
    # Prefer the session mixer, with ALSA Master for a minimal Gentoo install.
    try:
        wp = "/usr/bin/wpctl"
        sink = "@DEFAULT_AUDIO_SINK@"
        value = output(wp, "get-volume", sink, timeout=1)
    except (OSError, subprocess.SubprocessError):
        mixer = ("/usr/bin/amixer", "-M", "sset", "Master")
        if action:
            output(*mixer, "toggle" if action == "mute" else action + "%")
        value = output("/usr/bin/amixer", "-M", "sget", "Master")
        level = re.search(r"\[(\d+)%\]", value)
        if not level:
            raise ValueError("ALSA")
        return dict(percent=int(level[1]), muted="[off]" in value and "[on]" not in value)
    if action:
        if action == "mute":
            output(wp, "set-mute", sink, "toggle")
        else:
            output(wp, "set-volume", "-l", "1", sink, action + "%")
        value = output(wp, "get-volume", sink)
    level = re.search(r"Volume:\s*([0-9.]+)", value)
    if not level:
        raise ValueError("PipeWire")
    return dict(percent=min(100, round(float(level[1]) * 100)), muted="[MUTED]" in value)


def networks(scan):
    # Put SSID last. Delimiters and backslashes in that field are literal.
    rows = output(NMCLI, "-t", "-e", "no", "-f", "IN-USE,BSSID,SIGNAL,SECURITY,SSID",
                  "device", "wifi", "list", "--rescan", "yes" if scan else "no", timeout=8)
    found = {}
    for line in rows.splitlines():
        match = re.fullmatch(r"(\*?):((?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}):(\d{1,3}):([^:]*):(.+)", line)
        if not match:
            continue
        active, mac, signal, security, name = match.groups()
        if int(signal) > 100 or not name.strip():
            continue
        row = dict(name=name, active=bool(active), signal=int(signal), security=security, mac=mac)
        # Keep the connected AP ahead of stronger repeaters for the same SSID.
        previous = found.get((name, security))
        if not previous or (row["active"], row["signal"]) > (previous["active"], previous["signal"]):
            found[name, security] = row
    return sorted(found.values(), key=lambda item: (not item["active"], -item["signal"]))[:64]


def android_apps():
    # Waydroid's app list includes services without launcher activities.
    rows = output(ANDROID, "app", "list", timeout=5)
    apps = []
    for line in re.split(r"(?m)^Name: ", rows)[1:]:
        parts = line.splitlines()
        if len(parts) < 3 or "android.intent.category.LAUNCHER" not in line:
            continue
        package = re.fullmatch(r"packageName: ([a-zA-Z][a-zA-Z0-9_]*(?:\.[a-zA-Z0-9_]+)+)", parts[1])
        if package:
            apps.append(dict(name=parts[0][:100], package=package[1]))
    return sorted(apps, key=lambda app: app["name"].casefold())[:128]


def apk_files():
    entries = []
    for name in ("Downloads", "ダウンロード"):
        folder = Path.home() / name
        if folder.is_symlink() or not folder.is_dir():
            continue
        for path in folder.glob("*.apk"):
            try:
                info = path.lstat()
            except OSError:
                continue
            if (stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
                    and path.name.isprintable() and info.st_size):
                entries.append(dict(name=path.name, size=info.st_size,
                                    file=(path, info.st_dev, info.st_ino, info.st_mtime_ns)))
    return sorted(entries, key=lambda item: item["name"].casefold())[:64]


class QuickServer(LocalServer):
    fixed = {"/audio", "/mute", "/wifi", "/wifi/scan", "/wifi/on", "/wifi/off",
             "/wifi/manage", "/android", "/android/open", "/android/stop", "/android/files", "/lock",
             *(f"/volume/{n}" for n in range(101))}

    def __init__(self, locker=None):
        super().__init__()
        self.locker = locker
        self.choices = {}
        self.children = {}
        self.failed = set()

    @property
    def routes(self):
        return self.fixed | self.choices.keys()

    def choices_for(self, prefix, rows, field):
        # Give the page opaque IDs, never a way to supply a command argument.
        # Keep other open tabs working through a rescan, expire old selections.
        now = time.monotonic()
        self.choices = {key: val for key, val in self.choices.items() if val[1] > now}
        if len(self.choices) > 1024:
            self.choices.clear()
        for row in rows:
            key = prefix + secrets.token_hex(10)
            self.choices[key] = (row.pop(field), now + 120)
            row["action"] = key[1:]
        return rows

    def spawn(self, kind, *args, pass_fds=()):
        if kind in self.children:
            return 409, {"error": "busy"}
        self.failed.discard(kind)
        self.children[kind] = subprocess.Popen(args, stdin=subprocess.DEVNULL, pass_fds=pass_fds,
                                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return 202, {"started": True}

    @property
    def idle_timeout(self):
        return 3 if self.children else None

    def on_idle(self):
        for name, child in list(self.children.items()):
            status = child.poll()
            if status is not None:
                del self.children[name]
                if status:
                    self.failed.add(name)

    def wifi(self, path):
        if path in ("/wifi/on", "/wifi/off"):
            output(NMCLI, "radio", "wifi", path.split("/")[-1])
        enabled = output(NMCLI, "-t", "radio", "wifi") == "enabled"
        rows = networks(path in ("/wifi/on", "/wifi/scan")) if enabled else []
        return dict(enabled=enabled, networks=self.choices_for("/join/", rows, "mac"),
                    desktop=bool(self.locker), failed="join" in self.failed)

    def install_apk(self, selection):
        # Reopen the exact file selected in Downloads, rejecting replacements.
        path, dev, inode, modified = selection
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_NOCTTY)
        try:
            info = os.fstat(fd)
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                    or (info.st_dev, info.st_ino, info.st_mtime_ns) != (dev, inode, modified)):
                return 409, {"error": "expired"}
            return self.spawn("install", ANDROID, "app", "install", f"/proc/self/fd/{fd}", pass_fds=(fd,))
        finally:
            os.close(fd)

    def android(self):
        present = os.access(ANDROID, os.X_OK)
        binder = (Path("/sys/module/binder_linux").is_dir() or Path("/dev/binder").exists()
                  or Path("/dev/binderfs").is_dir() or "binder" in Path("/proc/filesystems").read_text())
        result = dict(installed=present, binder=binder, desktop=bool(self.locker),
                      running=False, apps=[], failed=bool(self.failed & {"android", "show", "app"}),
                      installing="install" in self.children, installFailed="install" in self.failed)
        if present and self.locker:
            status = output(ANDROID, "status")
            result["running"] = bool(re.search(r"(?m)^Session:\s*RUNNING", status))
            result["initialized"] = "Session:" in status
            if result["running"]:
                try:
                    result["apps"] = self.choices_for("/app/", android_apps(), "package")
                except (OSError, subprocess.SubprocessError):
                    result["listFailed"] = True
        return result

    def dispatch(self, path):
        if path not in self.routes:
            return 403, {"error": "invalid"}
        try:
            if ACTIVE_TTY.read_text().strip() != "tty1":
                return 403, {"error": "inactive"}
            self.on_idle()
            if path == "/audio" or path == "/mute" or path.startswith("/volume/"):
                return 200, audio(None if path == "/audio" else path.split("/")[-1])
            if path == "/android":
                return 200, self.android()
            if path.startswith("/wifi") and path != "/wifi/manage":
                return 200, self.wifi(path)
            if not self.locker:
                return 409, {"error": "desktop"}
            if path == "/lock":
                return (200, {"locked": True}) if self.locker() else (503, {"error": "lock"})
            if path == "/wifi/manage":
                return self.spawn("join", "/usr/bin/foot", "-a", "x230-wifi", "--", "/usr/bin/nmtui")
            if path == "/android/files":
                return 200, {"files": self.choices_for("/install/", apk_files(), "file")}
            if path == "/android/stop":
                if "install" in self.children:
                    return 409, {"error": "busy"}
                output(ANDROID, "session", "stop", timeout=8)
                return 200, {"stopped": True}
            if path == "/android/open":
                # A cold show-full-ui owns the session until it is stopped.
                return self.spawn("android" if "android" not in self.children else "show",
                                  ANDROID, "show-full-ui")
            target, expiry = self.choices.pop(path)
            if time.monotonic() >= expiry:
                return 409, {"error": "expired"}
            if path.startswith("/install/"):
                return self.install_apk(target)
            if path.startswith("/join/"):
                return self.spawn("join", "/usr/bin/foot", "-a", "x230-wifi", "--",
                                  NMCLI, "--ask", "device", "wifi", "connect", target)
            if path.startswith("/app/"):
                return self.spawn("app", ANDROID, "app", "launch", target)
            return 403, {"error": "invalid"}
        except (OSError, ValueError, subprocess.SubprocessError):
            return 503, {"error": "unavailable"}
