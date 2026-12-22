"""Read and adjust the internal X230 panel from the local dev session."""
import os
from pathlib import Path

from session import LocalServer

BACKLIGHT = Path("/sys/class/backlight")
PANELS = ("intel_backlight", "acpi_video0", "thinkpad_screen")
ACTIVE_TTY = Path("/sys/class/tty/tty0/active")
MINIMUM = 5


def panel():
    for name in PANELS:
        device = BACKLIGHT / name
        if (device / "brightness").is_file() and (device / "max_brightness").is_file():
            return device
    raise FileNotFoundError("No supported internal backlight")


class BrightnessServer(LocalServer):
    # Only these literal paths pass the session handler. Never accept a device
    # name, a sysfs path or an arbitrary numeric string from the browser.
    routes = {"/status": None, **{f"/set/{n}": n for n in range(MINIMUM, 101)}}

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
            if requested is not None:
                if ACTIVE_TTY.read_text().strip() != "tty1":
                    return 403, {"error": "inactive"}
                value = max(floor, (requested * maximum + 50) // 100)
                setting.write_text(f"{value}\n")
            current = int(setting.read_text())
            if not 0 <= current <= maximum:
                raise ValueError
            return 200, {
                "percent": round(current * 100 / maximum),
                "minimum": round(floor * 100 / maximum),
                "step": max(5, round(100 / maximum)),
                "writable": os.access(setting, os.W_OK),
            }
        except FileNotFoundError:
            return 404, {"error": "missing"}
        except PermissionError:
            return 403, {"error": "permission"}
        except (OSError, ValueError):
            return 503, {"error": "device"}
