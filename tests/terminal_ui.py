"""Optional end-to-end test using real ttyd, tmux and Chrome with a disposable home."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "deploy"))
import brightness
import desktop
import kiosk
import session
import terminal

if os.getuid() == 0:
    raise SystemExit("Run as a regular user")

with tempfile.TemporaryDirectory() as folder:
    root = Path(folder)
    os.environ.update(HOME=folder, TMUX_TMPDIR=folder, SHELL="/bin/bash", HISTFILE=os.devnull,
                      XDG_CONFIG_HOME=folder, XDG_DATA_HOME=folder)
    os.environ.pop("TMUX", None)
    os.environ.pop("SSH_AUTH_SOCK", None)
    # Stub the SSH client before starting tmux. No real host or SSH key is used.
    (root / "ssh").write_text('#!/bin/sh\ntest "$1" = omarchy || exit 1\nprintf ok > ssh-test\nexec /bin/bash\n')
    (root / "ssh").chmod(0o700)
    os.environ["PATH"] = folder + ":" + os.environ["PATH"]
    kiosk.DATA = root
    kiosk.activate(desktop.build())
    terminal.ACTIVE_TTY = root / "active"
    terminal.ACTIVE_TTY.write_text("tty1")
    brightness.ACTIVE_TTY = terminal.ACTIVE_TTY
    brightness.SAVER = root / "dim"
    brightness.BACKLIGHT = brightness.SUPPLIES = root / "devices"
    panel = brightness.BACKLIGHT / "intel_backlight"
    panel.mkdir(parents=True)
    (panel / "max_brightness").write_text("100")
    (panel / "brightness").write_text("84")
    (panel / "type").write_text("raw")
    battery = brightness.SUPPLIES / "BAT0"
    battery.mkdir()
    (battery / "type").write_text("Battery")
    (battery / "status").write_text("Discharging")
    try:
        with (session.serve(root / "terminal-session.js", terminal.TerminalServer),
              session.serve(root / "brightness-session.js", brightness.BrightnessServer)):
            subprocess.run(["node", Path(__file__).with_suffix(".cjs"),
                            (root / "current/index.html").as_uri()], check=True, timeout=50)
    finally:
        subprocess.run(["tmux", "-L", "x230", "kill-server"], stderr=subprocess.DEVNULL)
