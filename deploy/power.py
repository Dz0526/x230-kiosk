#!/usr/bin/env python3
"""Run the X230 power controls for the lifetime of a local dev session."""
import os
from pathlib import Path
import pwd
import subprocess
import sys

if sys.flags.isolated:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
from session import LocalServer, serve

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


class PowerServer(LocalServer):
    # Serialize power requests, including requests from different tabs.
    routes = ACTIONS
    requested = False

    def dispatch(self, path):
        if not self.requested:
            try:
                self.requested = request_shutdown(ACTIONS[path])
            except (OSError, subprocess.TimeoutExpired) as exc:
                print("X230 power:", exc, file=sys.stderr, flush=True)
        return (204 if self.requested else 503), None


def main(command):
    if (pwd.getpwuid(os.getuid()).pw_name != "dev" or not os.isatty(0) or
            os.ttyname(0) != "/dev/tty1" or not Path("/etc/gentoo-release").exists()):
        return subprocess.call(command)
    os.umask(0o077)
    config = Path.home() / ".local/share/x230-kiosk/power-session.js"
    with serve(config, PowerServer):
        return subprocess.call(command)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
