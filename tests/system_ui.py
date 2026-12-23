"""Exercise the installed home and local services with synthetic devices, no sudo."""
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "deploy"))
import brightness
import desktop
import kiosk
import maintenance
import session
import system_info as system

with tempfile.TemporaryDirectory() as directory:
    root = Path(directory)
    kiosk.DATA = maintenance.STATE = root
    kiosk.activate(desktop.build())
    brightness.SAVER = root / "dim"
    brightness.BACKLIGHT = system.SUPPLIES = root
    brightness.ACTIVE_TTY = system.ACTIVE = root / "active"
    system.ACTIVE.write_text("tty1")
    system.OS_STATE = root / "status.json"
    for device, attrs in [
        ("intel_backlight", dict(max_brightness=100, brightness=80)),
        ("BAT0", dict(type="Battery", status="Discharging", capacity=60, energy_now=24000000,
                      energy_full=40000000, energy_full_design=50000000, power_now=8000000,
                      temp=326, cycle_count=164, charge_control_start_threshold=75,
                      charge_control_end_threshold=80)),
    ]:
        (root / device).mkdir()
        for name, value in attrs.items():
            (root / device / name).write_text(str(value))
    setting = {"name": "balanced", "manual": False}
    system.profile = lambda: setting.copy()

    def helper(action, timeout):
        if action == "check":
            plan = maintenance.parse_plan("[binary U g ] www-client/google-chrome-150\nTotal: 1 package")
            maintenance.save("ready", seconds=5, **plan)
        else:
            assert action == "power-saver"
            setting.update(name=action, manual=True)
        return True

    system.run_helper = helper
    boot = system.Boot(root, 4)
    system.uptime = lambda: 9.3
    updates = kiosk.Updates()
    updates.phase = "idle"
    updates.device = {"state": "ready", "revision": "aaaa1111", "next": "bbbb2222"}
    with (session.serve(root / "update-session.js", kiosk.UpdateServer, updates),
          session.serve(root / "power-session.js", session.LocalServer),
          session.serve(root / "system-session.js", system.SystemServer, boot),
          session.serve(root / "brightness-session.js", brightness.BrightnessServer)):
        subprocess.run(["node", Path(__file__).with_suffix(".cjs"),
                        (root / "current/index.html").as_uri()], check=True, timeout=35)
        assert boot.ready.is_set()
        assert (root / "intel_backlight/brightness").read_text().strip() == "25"
