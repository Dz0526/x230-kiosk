#!/usr/bin/env python3
"""Local X230 session. Only the first, offline package check runs as root."""
import fcntl
import hashlib
import http.client
import io
import os
from pathlib import Path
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

BASE = Path(__file__).resolve().parent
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


def update():
    conn, path = connection()
    try:
        conn.request("GET", path, headers={"If-None-Match": f'"{version("current")}"'})
        response = conn.getresponse()
        if response.status == 304:
            return
        if response.status != 200:
            raise ValueError(f"Update server returned {response.status}")
        payload = response.read(LIMIT + 1)
        if len(payload) > LIMIT or response.getheader("ETag") != f'"{hashlib.sha256(payload).hexdigest()}"':
            raise ValueError("Incomplete or corrupt download")
        activate(payload)
    finally:
        conn.close()


def manage(action):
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
                update()
        elif action != "status":
            raise SystemExit("Use status, update, rollback or resume")
        if action not in ("seed", "update"):
            print("Active:", version("current"), "Updates:", "paused" if paused.exists() else "enabled")


def poll():
    while True:
        try:
            manage("update")
        except Exception as exc:
            print("X230 update deferred:", exc, file=sys.stderr, flush=True)
            time.sleep(60)
        else:
            time.sleep(300)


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
        threading.Thread(target=poll, daemon=True).start()
        sys.exit(subprocess.call([DATA / "current/start-kiosk.sh"]))


if __name__ == "__main__":
    main()
