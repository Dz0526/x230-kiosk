#!/usr/bin/python3 -I
"""Root helper for the X230. Only TLP presets and 'check' are in sudoers."""
import fcntl
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tarfile
import tempfile
import time

STATE = Path("/var/lib/x230-os")
ACTIVE = Path("/sys/class/tty/tty0/active")
SUPPLIES = Path("/sys/class/power_supply")
PRESETS = {
    "start": ["start"], "performance": ["performance"], "balanced": ["balanced"],
    "power-saver": ["power-saver"], "limit": ["setcharge", "75", "80", "BAT0"],
    "full": ["fullcharge", "BAT0"],
}
WORLD = ["--update", "--deep", "--newuse", "--getbinpkg", "--verbose",
         "--autounmask-write=n", "@world"]
BACKUP = [Path("/etc/portage"), Path("/var/lib/portage/world"), Path("/var/lib/portage/world_sets")]


def on_ac():
    for device in SUPPLIES.glob("*"):
        try:
            if ((device / "type").read_text().strip() == "Mains"
                    and (device / "online").read_text().strip() == "1"):
                return True
        except OSError:
            continue
    return False


def parse_plan(output):
    # Do not expose Portage logs, repository URLs, USE flags or paths to Chrome.
    summary = re.search(r"^Total: (\d+) packages?\b", output, re.M)
    entries = re.findall(r"^\[(binary|ebuild)\s+[^\]\n]*\]\s+(\S+)", output, re.M)
    if not summary or int(summary[1]) != len(entries) or re.search(r"^\[blocks\s+B", output, re.M):
        raise ValueError("Cannot verify the package list. See last.log.")
    packages = [item.split(":")[0] for _, item in entries]
    if not all(re.fullmatch(r"[\w+.-]+/[\w+.-]+", name, re.ASCII) for name in packages):
        raise ValueError("Unexpected package name.")
    binary = sum(kind == "binary" for kind, _ in entries)
    browsers = ("www-client/google-chrome-", "www-client/chromium-")
    return dict(total=len(entries), binary=binary, builds=len(entries) - binary,
                packages=packages, chrome=any(p.startswith(browsers) for p in packages),
                kernel=any(p.startswith("sys-kernel/") for p in packages))


def save(state, **fields):
    with tempfile.NamedTemporaryFile(mode="w", dir=STATE, delete=False) as tmp:
        json.dump(dict(fields, state=state, time=int(time.time())), tmp)
        os.fchmod(tmp.fileno(), 0o644)
    os.replace(tmp.name, STATE / "status.json")


def check():
    start = time.monotonic()
    save("checking")
    with tempfile.NamedTemporaryFile(dir=STATE, delete=False) as log:
        os.replace(log.name, STATE / "last.log")
        subprocess.run(["emerge", "--sync"], stdout=log, stderr=subprocess.STDOUT, check=True)
        result = subprocess.run(["emerge", "--pretend", "--ask=n", "--color=n", *WORLD],
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        log.write(result.stdout)
        result.check_returncode()
        plan = parse_plan(result.stdout.decode(errors="replace"))
    save("ready", **plan, seconds=round(time.monotonic() - start))
    print(f"{plan['total']} packages, {plan['binary']} binary, {plan['builds']} to build.")


def backup():
    with tempfile.NamedTemporaryFile(dir=STATE, delete=False) as tmp:
        with tarfile.open(fileobj=tmp, mode="w:gz") as archive:
            for path in BACKUP:
                if path.exists():
                    archive.add(path, arcname=str(path).lstrip("/"))
    os.replace(tmp.name, STATE / "before-apply.tgz")


def apply():
    if not os.isatty(0) or not on_ac():
        raise SystemExit("Run from an interactive root console on AC power.")
    status = STATE / "status.json"
    plan = json.loads(status.read_text()) if status.exists() else {}
    if plan.get("state") != "ready" or not plan.get("total"):
        raise SystemExit("No pending plan. Run x230-os check first.")
    subprocess.run(["eselect", "news", "list"], check=True)
    print("Review Gentoo news and the recalculated @world list. Keep AC connected and lid open.")
    backup()
    if not on_ac():
        raise SystemExit("Reconnect AC power first.")
    start = time.monotonic()
    save("applying")
    # Portage recalculates dependencies and asks on the controlling terminal.
    subprocess.run(["emerge", "--ask", "--ask-enter-invalid", *WORLD], check=True)
    save("done", seconds=round(time.monotonic() - start))
    print("Review config changes with dispatch-conf and check @preserved-rebuild. No automatic reboot.")


def run(action, delegated):
    if delegated and (action not in (*PRESETS, "check") or ACTIVE.read_text().strip() != "tty1"):
        raise SystemExit("Action not available.")
    if action in PRESETS:
        subprocess.run(["/usr/sbin/tlp", *PRESETS[action]], check=True)
        return
    if action == "status":
        path = STATE / "status.json"
        status = json.loads(path.read_text()) if path.exists() else {}
        if status.get("state") in ("checking", "applying"):
            with (STATE / "lock").open("a") as lock:
                try:
                    fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
                except BlockingIOError:
                    pass
                else:
                    status = json.loads(path.read_text())
                    if status.get("state") in ("checking", "applying"):
                        status["state"] = "interrupted"
        print(json.dumps(status) if status else "No check yet.")
        print("Check log: /var/lib/x230-os/last.log   Apply log: /var/log/emerge.log")
        return
    if action not in ("check", "apply"):
        raise SystemExit("Usage: x230-os check|status|apply")
    STATE.mkdir(mode=0o755, exist_ok=True)
    with (STATE / "lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit("Another operation is already running.")
        try:
            if action == "check":
                check()
            else:
                apply()
        except (OSError, ValueError, subprocess.CalledProcessError, KeyboardInterrupt, tarfile.TarError):
            save("error", operation=action)
            raise


if __name__ == "__main__":
    if os.getuid() != 0 or len(sys.argv) != 2:
        raise SystemExit("Expected root and one action.")
    delegated = "SUDO_USER" in os.environ
    os.chdir("/")
    os.umask(0o022)
    os.environ.clear()
    os.environ.update(PATH="/usr/sbin:/usr/bin:/sbin:/bin", HOME="/root", USER="root",
                      LOGNAME="root", LC_ALL="C.UTF-8", TERM="linux")
    try:
        run(sys.argv[1], delegated)
    except (OSError, ValueError, subprocess.CalledProcessError, tarfile.TarError) as exc:
        raise SystemExit(f"X230: {exc}")
