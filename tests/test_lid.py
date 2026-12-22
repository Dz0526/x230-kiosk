"""Exercise lid transitions using disposable files, never host power controls."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "deploy"))
import lid


class LidTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.multiple(lid, POWER=self.root, INPUT=self.root / "input",
                                         DEVICES=self.root / "dev"))
        self.state = self.root / "state"
        self.state.write_text("freeze mem disk\n")
        self.mode = lid.sleep_mode()
        self.delay = self.enterContext(patch.object(lid.time, "sleep"))
        self.log = self.enterContext(patch.object(lid.syslog, "syslog"))

    def test_only_lid_switch(self):
        lid.DEVICES.mkdir()
        for name, label, mask in (("event0", "Power Button", "1"),
                                  ("event1", "Lid Switch", "2"),
                                  ("event2", "Lid Switch", "0 1")):
            device = lid.INPUT / name / "device"
            (device / "capabilities").mkdir(parents=True)
            (device / "name").write_text(label + "\n")
            (device / "capabilities/sw").write_text(mask + "\n")
            (lid.DEVICES / name).touch()
        with lid.open_lid() as sensor:
            self.assertEqual(sensor.name, str(lid.DEVICES / "event2"))
            def ioctl(fd, operation, bits):
                self.assertIs(fd, sensor)
                self.assertEqual(operation, lid.EVIOCGSW)
                bits[0] = 0b10
            with patch.object(lid.fcntl, "ioctl", side_effect=ioctl):
                self.assertFalse(lid.closed(sensor))
        (lid.DEVICES / "event2").unlink()
        with self.assertRaises(OSError):
            lid.open_lid()

    def test_never_hibernate(self):
        self.assertEqual(self.mode, "mem")
        self.state.write_text("freeze disk")
        self.assertEqual(lid.sleep_mode(), "freeze")
        self.state.write_text("standby disk")
        with self.assertRaises(OSError):
            lid.sleep_mode()

    def watch(self, initial, *events):
        class Switch:
            is_closed = initial
            changes = iter(events)

            def read(self, size):
                self.is_closed = next(self.changes, None)
                return b"" if self.is_closed is None else b"event"

        with patch.object(lid, "closed", side_effect=lambda sensor: sensor.is_closed):
            lid.watch(Switch(), self.mode)

    def test_initially_closed_and_open_do_not_suspend(self):
        self.watch(True, True, False, False)
        self.watch(False)
        self.delay.assert_not_called()
        self.assertEqual(self.state.read_text(), "freeze mem disk\n")

    def test_one_request_per_close_even_across_resume(self):
        (self.root / "wakeup_count").write_text("34\n")
        self.watch(False, True, True, True, False, True, True)
        self.assertEqual(self.delay.call_count, 2)
        self.assertEqual(self.state.read_text(), "mem\n")

    def test_reopened_before_suspend(self):
        with patch.object(lid, "closed", return_value=False):
            lid.suspend(object(), self.mode)
        self.delay.assert_called_once_with(0.5)
        self.assertEqual(self.state.read_text(), "freeze mem disk\n")

    def test_wakeup_race_does_not_retry_until_reopened(self):
        (self.root / "wakeup_count").write_text("34\n")
        with patch.object(Path, "write_text", autospec=True, side_effect=OSError("busy")) as write:
            self.watch(False, True, True, True)
            write.assert_called_once_with(self.root / "wakeup_count", "34\n")
        self.log.assert_called_once()
        self.assertEqual(self.state.read_text(), "freeze mem disk\n")
