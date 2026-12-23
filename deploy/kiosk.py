#!/usr/bin/env python3
"""Local X230 session. Only the first, offline package check runs as root."""
from contextlib import ExitStack
import fcntl
import hashlib
import http.client
import io
import os
from pathlib import Path
import pwd
import re
import shutil
import ssl
import subprocess
import sys
import tempfile
import threading
import time
from urllib.parse import urlsplit
import zipfile

SESSION_START = time.clock_gettime(time.CLOCK_BOOTTIME)
BASE = Path(__file__).resolve().parent
if sys.flags.isolated:
    sys.path.insert(0, str(BASE))
from session import LocalServer, serve

DATA = Path.home() / ".local/share/x230-kiosk"
LIMIT = 16 * 1024 * 1024
FILES = re.compile(r"index\.html|start-kiosk\.sh|assets/[\w-]+\.(?:css|js|png|webp|svg|txt)")
REQUIRED = {"index.html", "start-kiosk.sh", "assets/home.css", "assets/home.js"}


def unpack(payload):
    """Never extract archive paths, links or permissions directly."""
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        entries = archive.infolist()
        names = set(archive.namelist())
        if (len(names) != len(entries) or not REQUIRED <= names or
                any(not FILES.fullmatch(name) for name in names) or
                sum(entry.file_size for entry in entries) > LIMIT):
            raise ValueError("Invalid home package")
        files = {name: archive.read(name) for name in names}
    html = files["index.html"].decode()
    css = files["assets/home.css"].decode()
    refs = set(re.findall(r'(?:src|href)="(assets/[^"]+)"', html))
    refs.update("assets/" + name for name in re.findall(r'url\("([^"]+)"\)', css))
    if "</head>" not in html or not all(files.get(name) for name in refs | REQUIRED):
        raise ValueError("Incomplete home page or missing assets")
    subprocess.run(["/bin/sh", "-n"], input=files["start-kiosk.sh"], check=True)
    return files


def point(link, target):
    tmp = DATA / ".next"
    tmp.unlink(missing_ok=True)
    tmp.symlink_to(target)
    tmp.replace(DATA / link)


def version(link):
    path = DATA / link
    return path.readlink().name if path.is_symlink() else ""


def activate(payload):
    digest = hashlib.sha256(payload).hexdigest()
    files = unpack(payload)
    dest = DATA / "releases" / digest
    if not (dest / "start-kiosk.sh").is_file():
        if dest.is_dir():
            shutil.rmtree(dest)
        dest.parent.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
            root = Path(tmp)
            (root / "assets").mkdir()
            # Keep the file:/// URL stable for Chrome settings and Alt+Home.
            tag = f'<meta name="x230-release" content="{digest}">'
            files["index.html"] = files["index.html"].replace(b"</head>", tag.encode() + b"</head>", 1)
            for name, content in files.items():
                (root / name).write_bytes(content)
            (root / "version.js").write_text(f'document.currentScript.dataset.release = "{digest}";\n')
            (root / "start-kiosk.sh").chmod(0o700)
            root.rename(dest)
    current = version("current")
    if current and current != digest:
        point("previous", f"releases/{current}")
    point("current", f"releases/{digest}")
    for path in dest.parent.iterdir():
        if re.fullmatch("[a-f0-9]{64}", path.name) and path.name not in (digest, version("previous")):
            shutil.rmtree(path)
    print("Active release:", digest, flush=True)


def connection():
    url = urlsplit((BASE / "feed").read_text().strip())
    if url.scheme != "https" or not url.hostname or not url.path:
        raise ValueError("Invalid update URL")
    # Trust only the LAN server certificate provisioned with the installer.
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.load_verify_locations(cafile=str(BASE / "server.crt"))
    return http.client.HTTPSConnection(url.hostname, url.port, context=ctx, timeout=5), url.path


def update(report=None):
    conn, path = connection()
    try:
        conn.request("GET", path, headers={"If-None-Match": f'"{version("current")}"'})
        response = conn.getresponse()
        if response.status == 304:
            return
        if response.status != 200:
            raise ValueError(f"Update server returned {response.status}")
        total = response.length
        if total is not None and total > LIMIT:
            raise ValueError("Download too large")
        payload = bytearray()
        if report:
            report("downloading")
        while len(payload) <= LIMIT:
            chunk = response.read(min(65536, LIMIT + 1 - len(payload)))
            if not chunk:
                break
            payload.extend(chunk)
            if report and total:
                report("downloading", len(payload) * 100 // total)
        if report:
            report("verifying")
        if (len(payload) > LIMIT or (total is not None and total != len(payload)) or
                response.getheader("ETag") != f'"{hashlib.sha256(payload).hexdigest()}"'):
            raise ValueError("Incomplete or corrupt download")
        activate(payload)
    finally:
        conn.close()


def manage(action, report=None):
    paused = DATA / "paused"
    with (DATA / "lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if action == "seed":
            if not (DATA / "current/start-kiosk.sh").is_file():
                activate((BASE / "home.zip").read_bytes())
        elif action == "rollback":
            previous = version("previous")
            if not previous or not (DATA / "previous/start-kiosk.sh").is_file():
                raise SystemExit("No previous release")
            paused.touch()
            point("current", f"releases/{previous}")
        elif action in ("update", "resume"):
            if action == "resume":
                paused.unlink(missing_ok=True)
            if not paused.exists():
                update(report)
                if action == "update":
                    return True
        elif action != "status":
            raise SystemExit("Use status, update, rollback or resume")
        if action not in ("seed", "update"):
            print("Active:", version("current"), "Updates:", "paused" if paused.exists() else "enabled")


def launcher_id():
    return hashlib.sha256((DATA / "current/start-kiosk.sh").read_bytes()).digest()


class Updates:
    """One worker handles both scheduled checks and requests from all tabs."""
    def __init__(self):
        self.launcher = launcher_id()
        self.condition = threading.Condition()
        self.phase = "checking"
        self.progress = None
        self.checked = None
        self.error = None
        self.stopped = False
        self.device = {"state": "checking"} if (BASE / "device-enabled").is_file() else None

    def status(self, check=False):
        with self.condition:
            paused = (DATA / "paused").exists()
            if check and not paused and self.phase in ("idle", "error"):
                self.phase = "checking"
                self.condition.notify()
            return {
                "state": "paused" if paused else self.phase,
                "progress": self.progress,
                "checked": self.checked,
                "error": self.error if self.phase == "error" else None,
                "version": version("current"),
                "device": self.device,
                # A subsequent wallpaper update must not clear a pending restart.
                "restart": launcher_id() != self.launcher,
                "power": (DATA / "power-session.js").is_file(),
            }

    def report(self, phase, progress=None):
        with self.condition:
            self.phase, self.progress = phase, progress

    def run_check(self):
        error = None
        checked = False
        try:
            checked = manage("update", self.report)
        except Exception as exc:
            print("X230 update deferred:", exc, file=sys.stderr, flush=True)
            if isinstance(exc, ssl.SSLError):
                error = "certificate"
            elif isinstance(exc, OSError) and exc.filename:
                error = "storage"
            elif isinstance(exc, (OSError, http.client.HTTPException)):
                error = "connection"
            else:
                error = "invalid"
        # A missing/old device endpoint must not break home updates or the
        # browser. Only the login worker fetches packages, never the web page.
        device_state = None
        if (BASE / "device-enabled").is_file():
            try:
                import device
                device_state = device.check(connection)
            except Exception as exc:
                print("X230 device update deferred:", exc, file=sys.stderr, flush=True)
                device_state = {"state": "error"}
        with self.condition:
            self.device = device_state
            if checked:
                self.checked = int(time.time() * 1000)
            self.error = error
            self.phase = "error" if error else "idle"
            self.progress = None

    def stop(self):
        with self.condition:
            self.stopped = True
            self.condition.notify()

    def poll(self):
        while True:
            self.run_check()
            with self.condition:
                self.condition.wait_for(lambda: self.stopped or self.phase == "checking",
                                        60 if self.error else 300)
                if self.stopped:
                    return
                self.phase = "checking"


class UpdateServer(LocalServer):
    routes = ("/status", "/check")

    def __init__(self, updates):
        super().__init__()
        self.updates = updates

    def dispatch(self, path):
        return 200, self.updates.status(check=path == "/check")


def run_session():
    updates = Updates()
    config = DATA / "update-session.js"
    launcher = DATA / "current/start-kiosk.sh"
    env = os.environ.copy()
    boot = None
    with ExitStack() as services:
        services.enter_context(serve(config, UpdateServer, updates))
        local = (pwd.getpwuid(os.getuid()).pw_name == "dev" and
                 os.isatty(0) and os.ttyname(0) == "/dev/tty1")
        if local and (BASE / "system_info.py").is_file():
            from system_info import Boot, SystemServer
            boot = Boot(DATA, SESSION_START)
            services.enter_context(serve(DATA / "system-session.js", SystemServer, boot))
        # Share this interpreter with the power service on compatible releases.
        if (local and (BASE / "power.py").is_file() and Path("/etc/gentoo-release").is_file()
                and b"X230_POWER_MANAGED" in launcher.read_bytes()):
            from power import PowerServer
            if issubclass(PowerServer, LocalServer):
                services.enter_context(serve(DATA / "power-session.js", PowerServer))
                env["X230_POWER_MANAGED"] = "1"
        if local and (BASE / "terminal.py").is_file():
            from terminal import TerminalServer
            services.enter_context(serve(DATA / "terminal-session.js", TerminalServer))
        if local and (BASE / "brightness.py").is_file():
            from brightness import BrightnessServer
            services.enter_context(serve(DATA / "brightness-session.js", BrightnessServer))
        def after_launch():
            # Avoid network, verification and installation work during first paint.
            # An older home or a failed page must not block recovery updates.
            if boot:
                boot.ready.wait(6)
            if not updates.stopped:
                updates.poll()

        with subprocess.Popen([launcher], env=env) as browser:
            threading.Thread(target=after_launch, daemon=True).start()
            try:
                return browser.wait()
            finally:
                updates.stop()
                if boot:
                    boot.ready.set()


def main():
    if sys.argv[1:] == ["check"]:
        unpack((BASE / "home.zip").read_bytes())
        connection()
        return
    if os.getuid() == 0:
        raise SystemExit("Run the session as dev")
    os.umask(0o077)
    DATA.mkdir(parents=True, exist_ok=True)
    if len(sys.argv) > 1:
        manage(sys.argv[1])
        return
    with (DATA / "session.log").open("w") as log:
        os.dup2(log.fileno(), 1)
        os.dup2(log.fileno(), 2)
        manage("seed")
        sys.exit(run_session())


if __name__ == "__main__":
    main()
