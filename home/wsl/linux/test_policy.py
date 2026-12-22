import base64
from contextlib import contextmanager
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from ini_policy import patch_ini, read_ini
import system


@contextmanager
def root_owned_metadata():
    original = Path.lstat

    def metadata(path):
        values = list(original(path))
        values[4] = 0
        return os.stat_result(values)

    with patch.object(Path, "lstat", metadata):
        yield


class IniPolicyTests(unittest.TestCase):
    def test_merge_preserves_comments_and_unrelated_sections(self):
        text = "# personal\r\n[boot]\r\nsystemd =false ; reason\r\n[automount]\r\nroot=/drives\r\n"
        result = system.desired_config(text, "alice")
        self.assertIn("systemd =true ; reason\r\n", result)
        self.assertIn("[automount]\r\nroot=/drives\r\n", result)
        self.assertEqual(read_ini(result)["boot", "systemd"], "true")
        self.assertEqual(system.desired_config(result, "alice"), result)

    def test_rejects_ambiguous_inputs_before_editing(self):
        for value in (
            "[boot]\nsystemd=true\nsystemd=false",
            "[boot]\n[BOOT]",
            "systemd=true",
            "[broken",
        ):
            with self.subTest(value=value), self.assertRaises(ValueError):
                patch_ini(value, {"boot": {"systemd": "true"}})


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.config = self.root / "wsl.conf"
        self.unit = self.root / "pcscd-wsl.service"
        self.source = self.root / "new-unit"
        self.source.write_text("new unit")
        self.manifest = {"username": "alice", "unit_source": str(self.source)}
        for name, value in (("CONFIG", self.config), ("UNIT", self.unit)):
            mock = patch.object(system, name, value)
            mock.start()
            self.addCleanup(mock.stop)
        for name, value in (
            ("machine_identity", "distro-identity"),
            ("secure_parent", None),
        ):
            mock = patch.object(system, name, return_value=value)
            mock.start()
            self.addCleanup(mock.stop)
        mock = patch.object(system.os, "geteuid", return_value=0)
        mock.start()
        self.addCleanup(mock.stop)

    def test_bootstrap_captures_absence_and_does_not_write_service(self):
        with patch.object(system, "require"):
            system.apply(self.manifest, self.root / "snapshot", "bootstrap")
        saved = json.loads((self.root / "snapshot/snapshot.json").read_text())
        self.assertEqual(saved["files"], {str(self.config): {"state": "absent"}})
        self.assertFalse(self.unit.exists())
        self.assertEqual(read_ini(self.config.read_text())["user", "default"], "alice")

    def test_gc_failure_prevents_mutation(self):
        self.config.write_bytes(b"[boot]\nsystemd=false\n")
        with patch.object(system, "require", side_effect=RuntimeError("root failed")):
            with self.assertRaises(RuntimeError):
                system.apply(self.manifest, self.root / "snapshot", "bootstrap")
        self.assertEqual(self.config.read_bytes(), b"[boot]\nsystemd=false\n")

    def test_existing_snapshot_prevents_mutation(self):
        snapshot = self.root / "snapshot"
        snapshot.mkdir()
        with self.assertRaises(ValueError):
            system.apply(self.manifest, snapshot, "bootstrap")
        self.assertFalse(self.config.exists())

    def test_symlinks_are_not_followed(self):
        self.config.symlink_to(self.source)
        with self.assertRaises(ValueError):
            system.capture_file(self.config)
        with self.assertRaises(ValueError):
            system.atomic_write(self.config, b"bad")
        self.assertEqual(self.source.read_text(), "new unit")

    def test_restore_checks_identity_before_writing(self):
        with patch.object(system, "require"):
            system.apply(self.manifest, self.root / "snapshot", "bootstrap")
        before = self.config.read_bytes()
        with root_owned_metadata(), patch.object(
            system, "machine_identity", return_value="other-distro"
        ):
            with self.assertRaisesRegex(ValueError, "manifest mismatch"):
                system.restore(self.manifest, self.root / "snapshot")
        self.assertEqual(self.config.read_bytes(), before)

    def test_bootstrap_restore_reinstates_absence(self):
        with patch.object(system, "require"):
            system.apply(self.manifest, self.root / "snapshot", "bootstrap")
        with root_owned_metadata():
            system.restore(self.manifest, self.root / "snapshot")
        self.assertFalse(self.config.exists())

    def test_apply_restore_preserves_original_files_and_disabled_state(self):
        self.config.write_text("[user]\ndefault=before\n")
        self.config.chmod(0o640)
        self.unit.write_text("previous unit")
        with patch.object(system.Path, "is_dir", return_value=True), patch.object(
            system, "command", return_value=(3, "inactive", "")
        ), patch.object(
            system,
            "unit_state",
            return_value={"startup": "disabled", "runtime": "inactive"},
        ), patch.object(
            system, "require"
        ):
            system.apply(self.manifest, self.root / "snapshot", "apply")
        with root_owned_metadata(), patch.object(
            system,
            "unit_state",
            return_value={"startup": "enabled", "runtime": "active"},
        ), patch.object(system, "require") as run:
            system.restore(self.manifest, self.root / "snapshot")
        self.assertEqual(self.config.read_text(), "[user]\ndefault=before\n")
        self.assertEqual(self.config.stat().st_mode & 0o777, 0o640)
        self.assertEqual(self.unit.read_text(), "previous unit")
        self.assertEqual(
            run.call_args_list,
            [
                unittest.mock.call(
                    ("systemctl", "disable", "--now", "pcscd-wsl.service")
                ),
                unittest.mock.call(("systemctl", "daemon-reload")),
            ],
        )

    def test_corrupt_snapshot_is_validated_before_any_restore_write(self):
        with patch.object(system, "require"):
            system.apply(self.manifest, self.root / "snapshot", "bootstrap")
        path = self.root / "snapshot/snapshot.json"
        saved = json.loads(path.read_text())
        saved["files"][str(self.config)] = {
            "state": "present",
            "content": "not base64!",
            "mode": 0o644,
        }
        path.write_text(json.dumps(saved))
        before = self.config.read_bytes()
        with root_owned_metadata(), self.assertRaises(ValueError):
            system.restore(self.manifest, self.root / "snapshot")
        self.assertEqual(self.config.read_bytes(), before)

    def test_capture_preserves_bytes_and_permissions(self):
        self.config.write_bytes(b"\xff\x00\n")
        self.config.chmod(0o640)
        saved = system.capture_file(self.config)
        self.assertEqual(base64.b64decode(saved["content"]), b"\xff\x00\n")
        self.assertEqual(saved["mode"], 0o640)

    def test_stale_disabled_service_is_enabled_and_updated(self):
        self.unit.write_text("old unit")
        with patch.object(system.Path, "is_dir", return_value=True), patch.object(
            system, "command", return_value=(3, "inactive", "")
        ), patch.object(
            system,
            "unit_state",
            return_value={"startup": "disabled", "runtime": "inactive"},
        ), patch.object(
            system, "require"
        ) as run:
            system.apply(self.manifest, self.root / "snapshot", "apply")
        self.assertEqual(self.unit.read_text(), "new unit")
        self.assertIn(
            unittest.mock.call(("systemctl", "enable", "--now", "pcscd-wsl.service")),
            run.call_args_list,
        )
        self.assertIn(
            unittest.mock.call(("systemctl", "restart", "pcscd-wsl.service")),
            run.call_args_list,
        )

    def test_unknown_observations_are_not_passes(self):
        with patch.object(system, "command", return_value=(1, "", "denied")):
            report = system.inspect(self.manifest, "summary")
        self.assertEqual(report["status"], "unknown")
        self.assertNotIn("listeners", report)


if __name__ == "__main__":
    unittest.main()
