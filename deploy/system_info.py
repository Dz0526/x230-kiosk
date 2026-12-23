"""Read X230 hardware as dev. Only fixed actions can cross the sudo boundary."""
import fcntl
import json
import os
from pathlib import Path
import re
import subprocess
import threading
import time

from session import LocalServer

SUPPLIES = Path("/sys/class/power_supply")
ACTIVE = Path("/sys/class/tty/tty0/active")
BOOT_ID = Path("/proc/sys/kernel/random/boot_id")
OS_STATE = Path("/var/lib/x230-os/status.json")
HELPER = "/usr/local/sbin/x230-os"
MODES = ("performance", "balanced", "power-saver")
ACTIONS = ("start", *MODES, "limit", "full")
WORKLOADS = ("home", "kindle", "video", "code")


def read(path):
    try:
        return path.read_text().strip()
    except OSError:
        return ""


def number(path):
    value = read(path)
    return int(value) if re.fullmatch(r"-?\d{1,12}", value) else None


def battery():
    for pack in sorted(SUPPLIES.glob("BAT*")):
        if (read(pack / "type") != "Battery" or read(pack / "present") == "0"
                or number(pack / "capacity") not in range(101)):
            continue
        def positive(key):
            n = number(pack / key)
            return n if n and n > 0 else None

        # Never compare µAh with µWh. For charge-only packs estimate Wh at
        # design voltage, and compute remaining time directly in Ah/A.
        now, full, design = [positive("energy_" + k) for k in ("now", "full", "full_design")]
        charge, maximum, rated = [positive("charge_" + k) for k in ("now", "full", "full_design")]
        voltage = positive("voltage_now")
        nominal = positive("voltage_min_design") or voltage
        health = full / design if full and design else maximum / rated if maximum and rated else None
        estimated = not (full and design) and bool(nominal and maximum and rated)
        if estimated:
            full, design = maximum * nominal / 1e6, rated * nominal / 1e6
        status = read(pack / "status")
        watts = minutes = None
        if status == "Discharging":
            current = abs(number(pack / "current_now") or 0)
            power = abs(number(pack / "power_now") or 0) or current * (voltage or 0) / 1e6
            if 0 < power < 300e6:
                watts = round(power / 1e6, 2)
                if now:
                    minutes = round(60 * now / power)
                elif charge and current:
                    minutes = round(60 * charge / current)
        start = number(pack / "charge_control_start_threshold")
        end = number(pack / "charge_control_end_threshold")
        temp = number(pack / "temp")
        return dict(name=pack.name, status=status, percent=number(pack / "capacity"),
                    watts=watts, minutes=minutes, health=round(health * 100, 1) if health else None,
                    full=round(full / 1e6, 1) if full else None, estimated=estimated,
                    design=round(design / 1e6, 1) if design else None,
                    cycles=number(pack / "cycle_count"), temp=temp / 10 if temp is not None else None,
                    limit=end if pack.name == "BAT0" and start is not None else None)
    return {}


def profile():
    try:
        result = subprocess.run(["tlp-stat", "-m"], capture_output=True, timeout=3,
                                text=True, env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL": "C"})
        for line in result.stdout.splitlines():
            name = re.split(r"[/ ]", line.strip())[0]
            if name in MODES:
                return {"name": name, "manual": "(manual)" in line}
    except (OSError, subprocess.TimeoutExpired):
        pass
    return None


def uptime():
    return time.clock_gettime(time.CLOCK_BOOTTIME)


def load(path):
    try:
        value = json.loads(read(path))
        return value if isinstance(value, dict) else {}
    except ValueError:
        return {}


def os_plan():
    plan = load(OS_STATE)
    if plan.get("state") in ("checking", "applying"):
        try:
            with OS_STATE.with_name("lock").open() as lock:
                fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
                plan = load(OS_STATE)
                if plan.get("state") in ("checking", "applying"):
                    plan["state"] = "interrupted"
        except BlockingIOError:
            pass  # The root helper still owns the lock.
        except OSError:
            plan["state"] = "interrupted"
    return plan


class Boot:
    def __init__(self, data, started):
        self.file = data / "boot.json"
        self.started = started
        self.ready = threading.Event()
        saved = load(self.file)
        self.record = {k: saved[k] for k in ("login", "home", "chrome", "previous")
                       if type(saved.get(k)) in (float, int) and 0 <= saved[k] < 1e9}
        if "home" in self.record:
            self.record["id"] = saved.get("id")

    def painted(self):
        if self.ready.is_set():
            return
        self.ready.set()
        boot = read(BOOT_ID)
        if not boot or self.record.get("id") == boot:
            return
        now = uptime()
        self.record = dict(id=boot, login=round(self.started, 2), home=round(now, 2),
                           chrome=round(now - self.started, 2), previous=self.record.get("home"))
        try:
            tmp = self.file.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.record))
            tmp.replace(self.file)
        except OSError:
            pass

    def details(self):
        cpu = Path("/sys/devices/system/cpu/cpu0/cpufreq")
        sleep = re.search(r"\[(\w+)\]", read(Path("/sys/power/mem_sleep")))
        current = self.record.copy() if self.record.get("id") == read(BOOT_ID) else {}
        current.pop("id", None)
        return dict(**current, kernel=os.uname().release, sleep=sleep[1] if sleep else None,
                    driver=read(cpu / "scaling_driver"), governor=read(cpu / "scaling_governor"),
                    idle=read(Path("/sys/devices/system/cpu/cpuidle/current_driver")),
                    gpu=Path("/sys/module/i915").is_dir(),
                    thinkpad=Path("/sys/module/thinkpad_acpi").is_dir())


class Meter:
    """A bounded test runs even while Chrome has another tab in front."""
    def __init__(self):
        self.stop = threading.Event()
        self.current = None
        self.history = []
        self.error = None

    def start(self, label):
        if self.current:
            return
        pack = battery()
        if not pack.get("watts"):
            self.error = "power"
            return
        self.error = None
        self.current = label
        threading.Thread(target=self.sample, args=(pack,), daemon=True).start()

    def sample(self, pack):
        values = []
        start = uptime()
        try:
            for _ in range(6):
                if self.stop.wait(10):
                    return
                data = battery()
                if data.get("name") != pack["name"] or not data.get("watts") or uptime() - start > 70:
                    self.error = "interrupted"
                    return
                values.append(data["watts"])
            self.history.insert(0, {"label": self.current, "watts": round(sum(values) / len(values), 2)})
            del self.history[6:]
        finally:
            self.current = None


def run_helper(action, timeout):
    return subprocess.run(["/usr/bin/sudo", "-kn", "--", HELPER, action],
                          stdin=subprocess.DEVNULL, timeout=timeout).returncode == 0


class SystemServer(LocalServer):
    routes = {"/ready", "/status", "/boot", "/os", "/check",
              *("/mode/" + a for a in ACTIONS), *("/measure/" + a for a in WORKLOADS)}

    def __init__(self, boot):
        self.boot = boot
        self.meter = Meter()
        self.checking = False
        self.failure = None
        super().__init__()

    def server_close(self):
        self.meter.stop.set()
        super().server_close()

    def check(self):
        try:
            if not run_helper("check", 3600):
                self.failure = os_plan()
        except (OSError, subprocess.TimeoutExpired):
            self.failure = os_plan()
        finally:
            self.checking = False

    def dispatch(self, path):
        if path == "/ready":
            self.boot.painted()
            return 204, None
        if path == "/boot":
            return 200, self.boot.details()
        if path not in ("/status", "/os") and read(ACTIVE) != "tty1":
            return 403, {"error": "inactive"}
        if path in ("/check", "/os"):
            plan = os_plan()
            if path == "/check" and not self.checking and plan.get("state") not in ("checking", "applying"):
                self.failure = None
                self.checking = True
                threading.Thread(target=self.check, daemon=True).start()
                return 200, dict(plan=plan, checking=True, failed=False)
            failed = self.failure == plan and plan.get("state") not in ("checking", "applying")
            return 200, dict(plan=plan, checking=self.checking, failed=failed)
        if path.startswith("/measure/"):
            self.meter.start(path.split("/")[-1])
        if path.startswith("/mode/"):
            action = path.split("/")[-1]
            if action not in ACTIONS or (action in ("limit", "full") and battery().get("limit") is None):
                return 403, {"error": "mode"}
            try:
                if not run_helper(action, 8):
                    return 503, {"error": "mode"}
            except (OSError, subprocess.TimeoutExpired):
                return 503, {"error": "mode"}
        return 200, dict(battery=battery(), profile=profile(), measuring=self.meter.current,
                         history=self.meter.history.copy(), error=self.meter.error)
