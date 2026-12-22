"""Read and adjust the internal X230 panel from the local dev session."""
import os
from pathlib import Path

from session import LocalServer

BACKLIGHT = Path("/sys/class/backlight")
PANELS = ("intel_backlight", "acpi_video0", "thinkpad_screen")
ACTIVE_TTY = Path("/sys/class/tty/tty0/active")
SUPPLIES = Path("/sys/class/power_supply")
SAVER = Path.home() / ".local/share/x230-kiosk/dim-on-battery"
MINIMUM = 5


def panel():
    for name in PANELS:
        device = BACKLIGHT / name
        if (device / "brightness").is_file() and (device / "max_brightness").is_file():
            return device
    raise FileNotFoundError("No supported internal backlight")


def on_battery():
    mains = [p.parent for p in SUPPLIES.glob("*/type") if p.read_text().strip() == "Mains"]
    if mains:
        return not any(int((p / "online").read_text()) for p in mains)
    for path in SUPPLIES.glob("BAT*/status"):
        status = path.read_text().strip()
        if status in ("Charging", "Discharging"):
            return status == "Discharging"
    return None


class BrightnessServer(LocalServer):
    # Only these literal paths pass the session handler. Never accept a device
    # name, a sysfs path or an arbitrary numeric string from the browser.
    routes = {"/status": None, "/saver/on": None, "/saver/off": None,
              **{f"/set/{n}": n for n in range(MINIMUM, 101)}}

    def __init__(self):
        self.restore = None
        super().__init__()
        self.enabled = SAVER.is_file()
        self.discharging = False
        self.on_idle()

    @property
    def idle_timeout(self):
        return 10 if self.enabled else None

    def adjust(self, battery):
        if battery is None or self.discharging == battery:
            return
        if battery:
            device = panel()
            maximum = int((device / "max_brightness").read_text())
            setting = device / "brightness"
            current = int(setting.read_text())
            limit = max(1, round(maximum * .35))
            if limit < current <= maximum:
                setting.write_text(f"{limit}\n")
                self.restore = (setting, current, limit)
        elif self.restore:
            setting, original, limit = self.restore
            # A brightness key or another app may have changed the panel.
            if int(setting.read_text()) == limit:
                setting.write_text(f"{original}\n")
            self.restore = None
        self.discharging = battery

    def on_idle(self):
        try:
            if self.enabled and ACTIVE_TTY.read_text().strip() == "tty1":
                self.adjust(on_battery())
        except (OSError, ValueError):
            pass  # Transient device loss must not take down the session.

    def server_close(self):
        try:
            if self.restore and ACTIVE_TTY.read_text().strip() == "tty1":
                self.adjust(False)
        except (OSError, ValueError):
            pass
        super().server_close()

    def dispatch(self, path):
        requested = self.routes[path]
        try:
            device = panel()
            setting = device / "brightness"
            maximum = int((device / "max_brightness").read_text())
            if maximum <= 0:
                raise ValueError
            # Prevent a rounded-down zero even on coarse ACPI controls.
            floor = (maximum * MINIMUM + 99) // 100
            if path != "/status" and ACTIVE_TTY.read_text().strip() != "tty1":
                return 403, {"error": "inactive"}
            if requested is not None:
                value = max(floor, (requested * maximum + 50) // 100)
                setting.write_text(f"{value}\n")
                self.restore = None
                # A manual adjustment can precede the next AC status check.
                if self.enabled:
                    try:
                        battery = on_battery()
                        if battery is not None:
                            self.discharging = battery
                    except (OSError, ValueError):
                        pass
            elif path == "/saver/on":
                SAVER.touch(mode=0o600)
                self.enabled = True
                self.on_idle()
            elif path == "/saver/off":
                self.adjust(False)
                SAVER.unlink(missing_ok=True)
                self.enabled = False
            current = int(setting.read_text())
            if not 0 <= current <= maximum:
                raise ValueError
            return 200, {
                "percent": round(current * 100 / maximum),
                "minimum": round(floor * 100 / maximum),
                "step": max(5, round(100 / maximum)),
                "writable": os.access(setting, os.W_OK),
                "saver": self.enabled,
            }
        except FileNotFoundError:
            return 404, {"error": "missing"}
        except PermissionError:
            return 403, {"error": "permission"}
        except (OSError, ValueError):
            return 503, {"error": "device"}
