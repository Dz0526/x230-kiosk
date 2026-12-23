#!/usr/bin/python3 -I
"""X230 device updates. The login downloads as dev. Only OpenRC installs on boot."""
import base64
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile

BASE = Path("/usr/local/lib/x230-kiosk")
STATE = Path("/var/lib/x230-device")
LIMIT = 512 * 1024
# The updater, signing key, login path, sudoers and package manager are outside
# this list. A release cannot choose destination paths or request commands.
FILES = {
    "kiosk.py": ("kiosk.py",),
    "session.py": ("session.py",),
    "install.sh": ("install.sh",),
    "power.py": ("power.py",),
    "brightness.py": ("brightness.py",),
    "terminal.py": ("terminal.py",),
    "system_info.py": ("system_info.py",),
    "lid.py": ("lid.py",),
    "x230-lid": ("x230-lid", "/etc/init.d/x230-lid"),
    "maintenance.py": ("x230-os", "/usr/local/sbin/x230-os"),
    "x230-kernel": ("x230-kernel", "/usr/local/bin/x230-kernel"),
    "50-x230-kiosk.conf": ("50-x230-kiosk.conf", "/etc/tlp.d/50-x230-kiosk.conf"),
    "99-x230-kiosk-brightness.rules": ("99-x230-kiosk-brightness.rules",
                                      "/etc/udev/rules.d/99-x230-kiosk-brightness.rules"),
}
CORE = {"kiosk.py", "session.py", "install.sh"}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def validate(files):
    if not isinstance(files, dict) or files.keys() != FILES.keys():
        raise ValueError("Unexpected file set")
    for name, text in files.items():
        if not isinstance(text, str) or not text.strip() or "\0" in text:
            raise ValueError("Invalid content: " + name)
        if name.endswith(".py"):
            compile(text, name, "exec")
        elif name in ("install.sh", "x230-lid", "x230-kernel"):
            subprocess.run(["/bin/sh", "-n"], input=text.encode(), check=True, timeout=5)


def verify(blob, public):
    # The fixed-size Ed25519 signature precedes the exact signed JSON bytes.
    if not 64 < len(blob) <= LIMIT:
        raise ValueError("Invalid release size")
    with tempfile.TemporaryDirectory() as tmp:
        signature, data = Path(tmp) / "sig", Path(tmp) / "payload"
        signature.write_bytes(blob[:64])
        data.write_bytes(blob[64:])
        check = subprocess.run(["/usr/bin/openssl", "pkeyutl", "-verify", "-pubin",
                                "-inkey", public, "-rawin", "-in", data, "-sigfile", signature],
                               stdout=subprocess.DEVNULL, timeout=5)
        if check.returncode:
            raise ValueError("Invalid device signature")
    release = json.loads(blob[64:])
    if (not isinstance(release, dict) or release.get("format") != 1
            or type(release.get("sequence")) is not int or release["sequence"] < 1
            or not re.fullmatch("[0-9a-f]{40,64}", str(release.get("revision", "")))):
        raise ValueError("Invalid release header")
    validate(release.get("files"))
    return release


def atomic(path, data, mode):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        try:
            tmp.write(data)
            tmp.flush()
            os.fchmod(tmp.fileno(), mode)
            os.fsync(tmp.fileno())
            os.replace(tmp.name, path)
        finally:
            Path(tmp.name).unlink(missing_ok=True)
    fd = os.open(path.parent, os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def candidate():
    # The parent of inbox is root-owned. Never follow dev's links, open a FIFO
    # for blocking I/O or parse unverified data as a release.
    path = STATE / "inbox/update"
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW | os.O_NOCTTY)
    except FileNotFoundError:
        return None
    try:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_size > LIMIT
                or info.st_uid != path.parent.stat().st_uid):
            raise ValueError("Invalid update file")
        return os.read(fd, LIMIT + 1)
    finally:
        os.close(fd)


def newer(blob, status):
    release = verify(blob, BASE / "device.pub")
    if (release["sequence"] < status["highest"] or
            (release["sequence"] == status["highest"] and digest(blob) != status["accepted"])):
        raise ValueError("Old or conflicting device release")
    return release


def status():
    return json.loads((STATE / "status.json").read_text())


def pending(info):
    blob = candidate()
    if not blob or digest(blob) == info["installed"]:
        return None
    return newer(blob, info)


def download(connect, info):
    # Runs as dev, using the same pinned connection as the home updater.
    try:
        existing = candidate()
    except (OSError, ValueError):
        existing = None
    tag = digest(existing) if existing else info["installed"]
    conn, feed = connect()
    try:
        conn.request("GET", feed + "/device", headers={"If-None-Match": f'"{tag}"'})
        response = conn.getresponse()
        if response.status == 304:
            if existing is None:
                # Repair an invalid inbox entry even if main has not changed.
                (STATE / "inbox/update").unlink(missing_ok=True)
            return pending(info)
        if response.status != 200 or response.length is None or not 64 < response.length <= LIMIT:
            raise ValueError("Device update unavailable")
        size = response.length
        blob = response.read(LIMIT + 1)
        if len(blob) != size or response.getheader("ETag") != f'"{digest(blob)}"':
            raise ValueError("Incomplete device update")
        release = newer(blob, info)
        atomic(STATE / "inbox/update", blob, 0o600)
        return release if digest(blob) != info["installed"] else None
    finally:
        conn.close()


def check(connect):
    info = status()
    result = {"revision": info["revision"][:8], "state": "current"}
    if info["paused"]:
        return dict(result, state=info["error"] or "paused")
    try:
        update = download(connect, info)
    except OSError:
        result["offline"] = True
        update = pending(info)
    if update and update["revision"] != info.get("rejected"):
        result.update(state="ready", next=update["revision"][:8])
    elif info["error"] and update:
        result["state"] = info["error"]
    return result


# Everything below runs locally as root. Never import code from the inbox.
def targets(name):
    return [BASE / dest for dest in FILES[name]]


def read_targets(name):
    paths = targets(name)
    if any(p.is_symlink() for p in paths):
        raise ValueError("Refusing symlink: " + name)
    if name not in CORE and not paths[0].exists():
        return None
    for path in paths:
        info = path.stat()
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o7022:
            raise ValueError("Unsafe installation: " + name)
    data = paths[0].read_bytes()
    if any(p.read_bytes() != data for p in paths[1:]):
        raise ValueError("Local changes: " + name)
    return data


def write_targets(name, data):
    for path in targets(name):
        atomic(path, data, stat.S_IMODE(path.stat().st_mode))


def report(record):
    visible = {k: record[k] for k in ("installed", "revision", "highest", "accepted", "paused", "error")}
    visible["rejected"] = record.get("rejected")
    data = json.dumps(visible).encode()
    path = STATE / "status.json"
    if not path.exists() or path.read_bytes() != data:
        atomic(path, data, 0o644)


def save(record):
    # Recovery data is private. The login receives only version and state.
    atomic(STATE / "record", json.dumps(record).encode(), 0o600)
    report(record)


def snapshot(changes):
    return {name: base64.b64encode(read_targets(name)).decode() for name in changes}


def refresh_backlight(changes):
    if "99-x230-kiosk-brightness.rules" not in changes:
        return
    # udev may have enumerated the panel before the default runlevel.
    try:
        subprocess.run(["udevadm", "control", "--reload"], timeout=5, check=True)
        subprocess.run(["udevadm", "trigger", "--subsystem-match=backlight", "--action=add"],
                       timeout=5, check=True)
    except (OSError, subprocess.SubprocessError):
        print("Backlight rules saved. Reboot again if needed.", file=sys.stderr)


def restore(record):
    journal = record["journal"]
    for name, content in journal.items():
        write_targets(name, base64.b64decode(content))
    record.pop("journal")
    record.update(paused=True, error="recovered")
    save(record)
    refresh_backlight(journal)


def replace(record, changes, destination):
    # Persist the complete undo set before the first replacement. A power loss
    # anywhere in the group leaves either this journal or the final record.
    record["journal"] = snapshot(changes)
    if "previous" in destination:
        destination["previous"]["files"] = record["journal"]
    save(record)
    try:
        for name, data in changes.items():
            write_targets(name, data)
        save(destination)
    except Exception:
        restore(record)
        raise
    refresh_backlight(changes)


def install(record, blob, release):
    changes, hashes = {}, {}
    for name, text in release["files"].items():
        old = read_targets(name)
        if old is None:
            continue  # Never enable a feature through an update.
        data = text.encode()
        hashes[name] = digest(data)
        if old != data:
            if name in record["hashes"] and record["hashes"][name] != digest(old):
                raise ValueError("Locally edited file: " + name)
            changes[name] = data
    dest = dict(installed=digest(blob), revision=release["revision"], hashes=hashes,
                highest=release["sequence"], accepted=digest(blob), paused=False, error=None)
    if changes:
        dest["previous"] = dict(installed=record["installed"], revision=record["revision"],
                                hashes=record["hashes"])
        replace(record, changes, dest)
    else:
        if "previous" in record:
            dest["previous"] = record["previous"]
        save(dest)


def rollback(record):
    prev = record.get("previous")
    if not prev:
        raise ValueError("No previous device files")
    changes = {}
    for name, content in prev["files"].items():
        old = read_targets(name)
        if old is None or digest(old) != record["hashes"][name]:
            raise ValueError("Local changes since update: " + name)
        changes[name] = base64.b64decode(content)
    dest = dict(record, installed=prev["installed"], revision=prev["revision"],
                hashes=prev["hashes"], paused=True, error=None)
    dest.pop("previous")
    replace(record, changes, dest)


def run(action):
    with (STATE / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        path = STATE / "record"
        if path.exists():
            record = json.loads(path.read_text())
        elif action == "enroll":
            record = dict(installed="", revision="", hashes={}, highest=0,
                          accepted="", paused=False, error=None)
        else:
            raise ValueError("Device updates are not installed")
        if "journal" in record:
            restore(record)
            print("Interrupted update restored. Updates paused.")
            return
        if action == "enroll":
            blob = sys.stdin.buffer.read(LIMIT + 1)
            install(record, blob, newer(blob, record))
        elif action == "boot":
            # A power loss after the private commit may leave an old status.
            report(record)
            if record["paused"]:
                return
            release = None
            try:
                blob = candidate()
                if blob is not None and digest(blob) != record["installed"]:
                    release = newer(blob, record)
                    install(record, blob, release)
                elif record["error"]:
                    record["error"] = None
                    record.pop("rejected", None)
                    save(record)
            except Exception:
                if "journal" not in record and not record["paused"]:
                    record["error"] = "rejected"
                    record["rejected"] = release["revision"] if release else None
                    save(record)
                raise
        elif action == "rollback":
            rollback(record)
        elif action in ("pause", "resume"):
            record.update(paused=action == "pause", error=None)
            record.pop("rejected", None)
            save(record)
        elif action != "status":
            raise ValueError("Use status, pause, resume or rollback")
        if action != "boot":
            info = status()
            print("Device:", info["revision"][:8] or "original",
                  "paused" if info["paused"] else "enabled", info["error"] or "")


if __name__ == "__main__":
    if os.getuid() != 0 or len(sys.argv) != 2:
        raise SystemExit("Run x230-device as root with one action.")
    os.chdir("/")
    os.umask(0o077)
    os.environ.clear()
    os.environ.update(PATH="/usr/sbin:/usr/bin:/sbin:/bin", HOME="/root", LC_ALL="C.UTF-8")
    try:
        run(sys.argv[1])
    except (OSError, ValueError, SyntaxError, subprocess.SubprocessError) as exc:
        raise SystemExit(f"X230 device update: {exc}")
