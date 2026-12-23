"""Real Chrome and authenticated quick controls with simulated devices."""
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
from test_quick import APPS, WIFI

with tempfile.TemporaryDirectory() as directory:
    root = Path(directory)
    kiosk.DATA = root
    downloads = root / "Downloads"
    downloads.mkdir()
    (downloads / "Books.apk").write_bytes(b"fixture")
    os.environ["HOME"] = directory
    kiosk.activate(desktop.build())
    brightness.SAVER = root / "dim"
    brightness.BACKLIGHT = root
    panel = root / "intel_backlight"
    panel.mkdir()
    (panel / "brightness").write_text("65")
    (panel / "max_brightness").write_text("100")
    session.ACTIVE_TTY = brightness.ACTIVE_TTY = root / "tty"
    session.ACTIVE_TTY.write_text("tty1")
    session.ANDROID = str(root / "waydroid")
    Path(session.ANDROID).touch(mode=0o700)
    radio = True
    calls = []

    def output(tool, *args, **kwargs):
        global radio
        if tool == session.NMCLI:
            if args == ("radio", "wifi", "off"):
                radio = False
            if args == ("radio", "wifi", "on"):
                radio = True
            return WIFI if "list" in args else ("enabled" if radio else "disabled")
        if tool == session.ANDROID:
            if args == ("session", "stop"):
                calls.append("stop")
            return APPS if "list" in args else "Session: RUNNING"
        raise AssertionError(tool)

    class Quick(session.QuickServer):
        def spawn(self, kind, *args, **kwargs):
            calls.append(kind)
            return 202, {"started": True}

    session.output = output
    session.audio = lambda action: dict(percent=40, muted=action == "mute")
    with (session.serve(root / "quick-session.js", Quick, lambda: not calls.append("lock")),
          session.serve(root / "brightness-session.js", brightness.BrightnessServer)):
        subprocess.run(["node", Path(__file__).with_suffix(".cjs"),
                        (root / "current/index.html").as_uri()], check=True, timeout=40)
        assert (panel / "brightness").read_text().strip() == "70"
        assert calls == ["join", "install", "app", "stop", "lock"], calls
