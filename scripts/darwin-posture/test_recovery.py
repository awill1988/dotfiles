import copy
import os
from pathlib import Path
import plistlib
import tempfile
import unittest

from native import CommandResult
import recovery
from test_native import ABSENT


MANIFEST = {
    "primary_user": "owner",
    "preferences": [
        {
            "scope": "user",
            "domain": "com.apple.screensaver",
            "keys": ["askForPassword", "askForPasswordDelay"],
        },
        {
            "scope": "system",
            "domain": "/Library/Preferences/com.apple.loginwindow",
            "keys": ["GuestEnabled"],
        },
    ],
}


class SimulatedMac:
    def __init__(self):
        self.preferences = {
            "com.apple.screensaver": {"askForPassword": False},
            "/Library/Preferences/com.apple.loginwindow": {"GuestEnabled": True},
        }
        self.original = copy.deepcopy(self.preferences)
        self.power = {"AC Power": 30, "Battery Power": 10}
        self.firewall = {
            "--getglobalstate": "Firewall is disabled. (State = 0)",
            "--getblockall": "Firewall has block all state set to disabled.",
            "--getallowsigned": "Automatically allow built-in signed software ENABLED.\nAutomatically allow downloaded signed software ENABLED.",
            "--getstealthmode": "Firewall stealth mode is off",
        }
        self.calls = []
        self.failure = None

    def run(self, command):
        self.calls.append(command)
        if self.failure and self.failure in command:
            return CommandResult(1, "injected failure")
        if command[0] == "/usr/sbin/ioreg":
            return CommandResult(0, '"IOPlatformUUID" = "1234-ABCD"')
        if command[0] == "nix-store":
            target = command[command.index("--realise") + 1]
            root = Path(command[command.index("--add-root") + 1])
            root.symlink_to(target)
            return CommandResult(0, target)
        if command[:2] == ("/usr/bin/defaults", "export"):
            return CommandResult(
                0, plistlib.dumps(self.preferences[command[2]]).decode()
            )
        if "/usr/bin/defaults" in command:
            index = command.index("/usr/bin/defaults")
            operation, domain, key = command[index + 1 : index + 4]
            if operation == "write":
                self.preferences[domain][key] = plistlib.loads(
                    command[index + 4].encode()
                )
            else:
                self.preferences[domain].pop(key, None)
            return CommandResult(0, "")
        if command[0] == recovery.FIREWALL:
            return CommandResult(
                0, self.firewall.get(command[1], "Total number of apps = 0")
            )
        if command[:3] == ("/usr/bin/pmset", "-g", "custom"):
            return CommandResult(
                0,
                "\n".join(
                    f"{key}:\n displaysleep {value}"
                    for key, value in self.power.items()
                ),
            )
        if command[0] == "/usr/bin/pmset":
            key = {"-c": "AC Power", "-b": "Battery Power"}[command[1]]
            self.power[key] = int(command[3])
            return CommandResult(0, "")
        if command[:2] == ("/bin/launchctl", "print-disabled"):
            return CommandResult(0, "disabled services = {\n}")
        if command[:2] == ("/bin/launchctl", "print"):
            return ABSENT
        return CommandResult(0, "")


class RecoveryTests(unittest.TestCase):
    def prepare(self, directory, machine):
        return recovery.prepare_snapshot(
            MANIFEST,
            directory,
            "/nix/store/previous-system",
            "/nix/store/recovery-package",
            machine.run,
        )

    def test_partial_activation_restores_typed_and_absent_preferences(self):
        machine = SimulatedMac()
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary) / "snapshot"
            snapshot = self.prepare(folder, machine)
            self.assertEqual(folder.stat().st_mode & 0o777, 0o700)
            self.assertEqual((folder / "snapshot.json").stat().st_mode & 0o777, 0o600)
            self.assertEqual(
                os.readlink(folder / "generation"), "/nix/store/previous-system"
            )
            self.assertEqual(
                os.readlink(folder / "recovery"), "/nix/store/recovery-package"
            )
            # Simulate a failure after defaults and power changed.
            machine.preferences["com.apple.screensaver"] = {
                "askForPassword": True,
                "askForPasswordDelay": 0,
            }
            machine.power = {"AC Power": 5, "Battery Power": 5}
            recovery.restore_snapshot(snapshot, MANIFEST, 501, machine.run)
            recovery.restore_snapshot(snapshot, MANIFEST, 501, machine.run)
            self.assertEqual(machine.preferences, machine.original)
            self.assertEqual(machine.power, {"AC Power": 30, "Battery Power": 10})
            user_calls = [
                command
                for command in machine.calls
                if "write" in command and "com.apple.screensaver" in command
            ]
            self.assertTrue(
                all(
                    command[:5]
                    == (
                        "/bin/launchctl",
                        "asuser",
                        "501",
                        "/usr/bin/sudo",
                        "--user=owner",
                    )
                    for command in user_calls
                )
            )

    def test_repeated_prepare_preserves_original_snapshot(self):
        machine = SimulatedMac()
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary) / "snapshot"
            first = self.prepare(folder, machine)
            machine.preferences["com.apple.screensaver"]["askForPassword"] = True
            self.assertEqual(self.prepare(folder, machine), first)

    def test_failed_capture_never_publishes_complete_snapshot(self):
        machine = SimulatedMac()
        machine.failure = "export"
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary) / "snapshot"
            with self.assertRaises(RuntimeError):
                self.prepare(folder, machine)
            self.assertFalse((folder / "snapshot.json").exists())

    def test_unrecognised_firewall_or_unexpected_keys_fail_before_writes(self):
        machine = SimulatedMac()
        with tempfile.TemporaryDirectory() as temporary:
            snapshot = self.prepare(Path(temporary) / "snapshot", machine)
            for change in ("firewall", "preference"):
                mutated = copy.deepcopy(snapshot)
                if change == "firewall":
                    mutated["firewall"]["--getglobalstate"] = "permission denied"
                else:
                    mutated["preferences"][0]["key"] = "unexpected-key"
                before = len(machine.calls)
                with self.assertRaises(ValueError):
                    recovery.restore_snapshot(mutated, MANIFEST, 501, machine.run)
                self.assertEqual(len(machine.calls), before)

    def test_restore_failure_keeps_snapshot_for_retry(self):
        machine = SimulatedMac()
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary) / "snapshot"
            snapshot = self.prepare(folder, machine)
            machine.failure = "write"
            with self.assertRaises(RuntimeError):
                recovery.restore_snapshot(snapshot, MANIFEST, 501, machine.run)
            self.assertTrue((folder / "snapshot.json").exists())
            machine.failure = None
            recovery.restore_snapshot(snapshot, MANIFEST, 501, machine.run)

    def test_snapshot_permissions_and_symlinks_are_rejected(self):
        machine = SimulatedMac()
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary) / "snapshot"
            self.prepare(folder, machine)
            (folder / "snapshot.json").chmod(0o644)
            with self.assertRaises(ValueError):
                recovery.load_snapshot(folder, MANIFEST, os.geteuid())
            (folder / "snapshot.json").chmod(0o600)
            alias = Path(temporary) / "alias"
            alias.symlink_to(folder)
            with self.assertRaises(ValueError):
                recovery.load_snapshot(alias, MANIFEST, os.geteuid())


if __name__ == "__main__":
    unittest.main()
