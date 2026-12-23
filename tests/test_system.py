"""Test hardware, Portage and capability handling without invoking sudo or TLP."""
import fcntl
import http.client
import json
from pathlib import Path
import re
import subprocess
import sys
import tarfile
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "deploy"))
import maintenance as admin
import kiosk
import system_info as system

PLAN = """[binary  U  g  ] www-client/google-chrome-123:0::gentoo [122] USE="X"
[ebuild  N     ] sys-kernel/gentoo-sources-6.18.1:6.18.1::gentoo
Total: 2 packages (1 upgrade, 1 new, 1 binary), Size of downloads: 9 KiB
"""


class Fixture(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.pack = self.root / "BAT0"
        self.pack.mkdir()
        self.attrs(type="Battery", capacity=60, status="Discharging")
        self.tty = self.root / "tty"
        self.tty.write_text("tty1")
        self.boot = self.root / "boot-id"
        self.boot.write_text("one")
        self.state = self.root / "state"
        self.enterContext(patch.multiple(system, ACTIVE=self.tty, SUPPLIES=self.root,
                                         BOOT_ID=self.boot, OS_STATE=self.state / "status.json"))
        self.enterContext(patch.multiple(admin, ACTIVE=self.tty, SUPPLIES=self.root,
                                         STATE=self.state, BACKUP=[self.tty]))

    def attrs(self, **attrs):
        for name, value in attrs.items():
            (self.pack / name).write_text(str(value))


class Hardware(Fixture):
    def test_login_releases_update_worker_after_first_frame(self):
        release = self.root / "current"
        release.mkdir()
        (release / "start-kiosk.sh").write_text("# X230_POWER_MANAGED")
        (self.root / "system_info.py").touch()
        (self.root / "power.py").touch()
        self.enterContext(patch.multiple(kiosk, DATA=self.root, BASE=self.root))
        self.enterContext(patch.object(kiosk.pwd, "getpwuid")).return_value.pw_name = "dev"
        self.enterContext(patch.object(kiosk.os, "isatty", return_value=True))
        self.enterContext(patch.object(kiosk.os, "ttyname", return_value="/dev/tty1"))
        file_exists = Path.is_file
        self.enterContext(patch.object(Path, "is_file", lambda p: str(p) == "/etc/gentoo-release" or file_exists(p)))
        polled = threading.Event()
        self.enterContext(patch.object(kiosk.Updates, "poll", side_effect=polled.set))

        def browser_wait():
            self.assertFalse(polled.is_set())
            self.assertTrue((self.root / "power-session.js").exists())
            config = (self.root / "system-session.js").read_text()
            port = int(re.search(r'port = "(\d+)"', config)[1])
            key = re.search(r'key = "(\w+)"', config)[1]
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
            try:
                conn.request("POST", "/ready", key, {"Origin": "null", "Content-Type": "text/plain"})
                self.assertEqual(conn.getresponse().status, 204)
            finally:
                conn.close()
            self.assertTrue(polled.wait(2))
            return 0

        with patch.object(subprocess, "Popen") as browser:
            browser.return_value.__enter__.return_value.wait.side_effect = browser_wait
            self.assertEqual(kiosk.run_session(), 0)
            self.assertEqual(browser.call_args.kwargs["env"]["X230_POWER_MANAGED"], "1")
        self.assertFalse(list(self.root.glob("*-session.js")))

    def test_discharge_and_charge(self):
        self.attrs(energy_now=24_000_000, energy_full=40_000_000, energy_full_design=50_000_000,
                   power_now=8_000_000, temp=315, cycle_count=103,
                   charge_control_start_threshold=75, charge_control_end_threshold=80)
        pack = system.battery()
        self.assertEqual((pack["watts"], pack["minutes"], pack["health"]), (8, 180, 80))
        self.assertEqual((pack["temp"], pack["limit"], pack["cycles"]), (31.5, 80, 103))
        self.attrs(status="Charging")
        self.assertIsNone(system.battery()["watts"])
        self.assertIsNone(system.battery()["minutes"])
        self.attrs(present=0)
        self.assertEqual(system.battery(), {})

    def test_charge_units_and_missing_values(self):
        self.attrs(charge_now=3_000_000, charge_full=5_000_000, charge_full_design=6_000_000,
                   current_now=-1_000_000, voltage_now=11_500_000, voltage_min_design=11_000_000)
        pack = system.battery()
        self.assertTrue(pack["estimated"])
        self.assertEqual((pack["watts"], pack["minutes"], pack["full"], pack["health"]),
                         (11.5, 180, 55, 83.3))
        self.attrs(charge_full_design=0, energy_full_design=51_000_000, current_now="unreadable")
        self.assertIsNone(system.battery()["health"])
        self.assertIsNone(system.battery()["watts"])
        self.assertIsNone(system.battery()["limit"])

    def test_meter(self):
        meter = system.Meter()
        self.attrs(power_now=5_000_000)
        with patch.object(meter.stop, "wait", return_value=False) as wait:
            meter.current = "kindle"
            meter.sample(system.battery())
            self.assertEqual(wait.call_count, 6)
            self.assertEqual(meter.history, [{"label": "kindle", "watts": 5}])
            with patch.object(system, "uptime", side_effect=[1, 80]):
                meter.current = "home"
                meter.sample(system.battery())
            self.assertEqual(meter.error, "interrupted")
            self.assertIsNone(meter.current)
            self.assertEqual(len(meter.history), 1)

    def test_first_frame_once_per_boot(self):
        with patch.object(system, "uptime", side_effect=[9.1, 7]):
            first = system.Boot(self.root, 4)
            first.painted()
            first.painted()
            self.assertTrue(first.ready.is_set())
            second = system.Boot(self.root, 40)
            second.painted()
            self.assertEqual(second.details()["chrome"], 5.1)
            self.boot.write_text("two")
            third = system.Boot(self.root, 3)
            third.painted()
            self.assertEqual(third.details()["previous"], 9.1)
            self.assertEqual(third.details()["home"], 7)
            third.file.write_text('{"kernel":"fake","id":"two","home":"bad"}')
            self.assertNotIn("home", system.Boot(self.root, 5).details())

    def test_profiles(self):
        with patch.object(subprocess, "run") as run:
            run.return_value.stdout = "balanced/BAT (manual)\n"
            self.assertEqual(system.profile(), {"manual": True, "name": "balanced"})
            run.return_value.stdout = "power-saver/SAV\n"
            self.assertEqual(system.profile(), {"manual": False, "name": "power-saver"})
            run.return_value.stdout = "unknown"
            self.assertIsNone(system.profile())
            admin.run("limit", True)
            run.assert_called_with(["/usr/sbin/tlp", "setcharge", "75", "80", "BAT0"], check=True)
            self.tty.write_text("tty2")
            with self.assertRaises(SystemExit):
                admin.run("start", True)

    def test_http_scope_and_only_one_check(self):
        server = self.enterContext(system.SystemServer(system.Boot(self.root, 2)))
        worker = threading.Thread(target=server.serve_forever, args=(.02,))
        worker.start()
        self.addCleanup(worker.join)
        self.addCleanup(server.shutdown)

        def post(path, key=server.key):
            conn = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=2)
            try:
                conn.request("POST", path, key, {"Origin": "null", "Content-Type": "text/plain"})
                response = conn.getresponse()
                response.read()
                return response.status
            finally:
                conn.close()

        barrier = threading.Event()
        with patch.object(system, "run_helper", side_effect=lambda *_: barrier.wait(1)) as helper:
            self.assertEqual(post("/check", b"x" * 64), 403)
            self.assertEqual(post("/apply"), 403)
            self.assertEqual(post("/mode/apply"), 403)
            self.assertEqual(post("/mode/limit"), 403)
            self.tty.write_text("tty2")
            self.assertEqual(post("/mode/start"), 403)
            self.assertEqual(post("/check"), 403)
            helper.assert_not_called()
            self.tty.write_text("tty1")
            self.assertEqual(post("/check"), 200)
            self.assertEqual(post("/check"), 200)
            barrier.set()
            helper.assert_called_once_with("check", 3600)


class Maintenance(Fixture):
    def test_parse(self):
        plan = admin.parse_plan(PLAN)
        self.assertEqual((plan["binary"], plan["builds"]), (1, 1))
        self.assertTrue(plan["chrome"] and plan["kernel"])
        self.assertNotIn("USE", json.dumps(plan))
        self.assertEqual(admin.parse_plan("Total: 0 packages")["total"], 0)
        for invalid in ["", "Total: 1 package", "[blocks B ] fail\n" + PLAN,
                        PLAN.replace("www-client", "/tmp")]:
            with self.assertRaises(ValueError):
                admin.parse_plan(invalid)

    def test_check_then_apply(self):
        self.ac = self.root / "AC"
        self.ac.mkdir()
        (self.ac / "type").write_text("Mains")
        (self.ac / "online").write_text("0")
        with patch.object(subprocess, "run") as run, patch.object(admin.os, "isatty", return_value=True):
            run.return_value.stdout = PLAN.encode()
            admin.run("check", True)
            self.assertEqual(run.call_args_list[0].args[0], ["emerge", "--sync"])
            self.assertIn("--pretend", run.call_args_list[1].args[0])
            self.assertEqual(system.os_plan()["state"], "ready")
            self.assertEqual((self.state / "last.log").stat().st_mode & 0o777, 0o600)
            with self.assertRaises(SystemExit):
                admin.run("apply", False)
            (self.ac / "online").write_text("1")
            with self.assertRaises(SystemExit):
                admin.run("apply", True)
            with patch.object(admin.os, "isatty", return_value=False), self.assertRaises(SystemExit):
                admin.run("apply", False)
            self.assertEqual(run.call_count, 2)
            admin.run("apply", False)
            self.assertIn("--ask", run.call_args.args[0])
            self.assertIn("--ask-enter-invalid", run.call_args.args[0])
            self.assertEqual(system.os_plan()["state"], "done")
            saved = self.state / "before-apply.tgz"
            self.assertEqual(saved.stat().st_mode & 0o777, 0o600)
            with tarfile.open(saved) as archive:
                self.assertEqual(archive.extractfile(str(self.tty).lstrip("/")).read(), b"tty1")
            with self.assertRaises(SystemExit):
                admin.run("apply", False)

    def test_lock_and_interruption(self):
        self.state.mkdir()
        for state in ("checking", "applying"):
            with (self.state / "lock").open("w") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                admin.save(state)
                self.assertEqual(system.os_plan()["state"], state)
                with self.assertRaises(SystemExit):
                    admin.run("check", True)
            self.assertEqual(system.os_plan()["state"], "interrupted")
        with patch.object(subprocess, "run", side_effect=subprocess.CalledProcessError(1, "sync")):
            with self.assertRaises(subprocess.CalledProcessError):
                admin.run("check", True)
        self.assertEqual(system.os_plan()["state"], "error")
