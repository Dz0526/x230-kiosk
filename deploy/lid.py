"""Suspend the X230 on an open-to-closed transition of its ACPI lid switch."""
import fcntl
import os
from pathlib import Path
import pwd
import socket
import struct
import sys
import syslog
import time

INPUT = Path("/sys/class/input")
DEVICES = Path("/dev/input")
POWER = Path("/sys/power")
DESKTOP = Path("/usr/local/lib/x230-kiosk/desktop-enabled")
# Linux amd64 EVIOCGSW(1) from linux/input.h. SW_LID is bit zero.
EVIOCGSW = 0x8001451B


def open_lid():
    for event in sorted(INPUT.glob("event[0-9]*")):
        device = event / "device"
        try:
            if (device / "name").read_text().strip() != "Lid Switch":
                continue
            switches = (device / "capabilities/sw").read_text().split()
            if switches and int(switches[-1], 16) & 1:
                return (DEVICES / event.name).open("rb", buffering=0)
        except FileNotFoundError:
            continue
    raise OSError("No ACPI Lid Switch found. Check CONFIG_ACPI_BUTTON and CONFIG_INPUT_EVDEV.")


def closed(lid):
    state = bytearray(1)
    fcntl.ioctl(lid, EVIOCGSW, state)
    return bool(state[0] & 1)


def sleep_mode():
    modes = (POWER / "state").read_text().split()
    for mode in ("mem", "freeze"):
        if mode in modes:
            return mode
    raise OSError("No suspend mode in /sys/power/state. Check CONFIG_SUSPEND.")


def lock_session():
    # Only dev's live compositor session may acknowledge a lid lock. No
    # user-controlled command, PID file or environment is run as root.
    try:
        uid = pwd.getpwnam("dev").pw_uid
    except KeyError:
        raise OSError("Missing dev account")
    with socket.socket(socket.AF_UNIX) as client:
        client.settimeout(7)
        client.connect(f"\0x230-kiosk-lock-{uid}")
        _, peer, _ = struct.unpack("3i", client.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
        if peer != uid or client.recv(1) != b"1":
            raise OSError("Screen lock not confirmed")


def suspend(lid, mode):
    # Give a briefly closed lid time to reopen. A wakeup between the final
    # switch check and entering sleep cancels the request in the kernel.
    time.sleep(0.5)
    if DESKTOP.is_file():
        if not closed(lid):
            return
        lock_session()
    wakeups = POWER / "wakeup_count"
    count = wakeups.read_text() if wakeups.exists() else None
    if not closed(lid):
        return
    if count is not None:
        wakeups.write_text(count)
    (POWER / "state").write_text(mode + "\n")


def watch(lid, mode):
    # A machine that boots or resumes with the lid down must stay awake
    # until the lid has been opened and closed again.
    was_closed = closed(lid)
    while lid.read(4096):
        # Use events as wakeups only. Queued events may predate a resume.
        now_closed = closed(lid)
        if now_closed and not was_closed:
            try:
                suspend(lid, mode)
            except OSError as exc:
                syslog.syslog(syslog.LOG_WARNING, f"Suspension skipped: {exc}")
        was_closed = now_closed


def main():
    if os.getuid() != 0 or sys.argv[1:] not in (["--check"], ["--watch"]):
        raise SystemExit("Run as root with --check or --watch.")
    syslog.openlog("x230-lid")
    try:
        mode = sleep_mode()
        with open_lid() as lid:
            if sys.argv[1] == "--check":
                state = "closed" if closed(lid) else "open"
                print(f"X230 lid: {lid.name} ({state}), suspend: {mode}")
            else:
                watch(lid, mode)
    except OSError as exc:
        raise SystemExit(f"X230 lid: {exc}") from exc


if __name__ == "__main__":
    main()
