import contextlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from savior import Savior, main


class InstallationTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.repository = self.root / "upstream"
        self.repository.mkdir()
        self.git("init", "--initial-branch=main")
        self.git("config", "user.name", "Synthetic Fixture")
        self.git("config", "user.email", "fixture@example.invalid")
        self.git("config", "commit.gpgsign", "false")
        self.revision = self.commit("initial")
        self.settings = {"state_dir": str(self.root / "state"),
                         "repository": str(self.repository), "claude": "/fixture/claude",
                         "replacement_strategy": "omit", "replacement": None,
                         "build_id": "a" * 64}
        self.application = Savior(self.settings)
        self.calls = []
        self.failure = None
        self.original_run = self.application.run
        self.application.run = self.run_fixture

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.repository,
                                       stderr=subprocess.DEVNULL, text=True).strip()

    def commit(self, text):
        (self.repository / "fixture.txt").write_text(text)
        self.git("add", "fixture.txt")
        self.git("commit", "-m", "fixture")
        return self.git("rev-parse", "HEAD")

    def run_fixture(self, args, directory, env, output):
        self.calls.append(args)
        if args == ["npm", "run", "verify"]:
            self.assertEqual(env["SAVIOR_MODEL_DIR"], str(directory / ".cache/models/mudes-en-base"))
        if args[0] == "git":
            return self.original_run(args, directory, env, output)
        if args == self.failure:
            raise subprocess.CalledProcessError(1, args)
        if args == ["npm", "run", "build"]:
            (directory / "native").mkdir()
            (directory / "native/checkout").write_text(str(directory))
            release = directory / "target/release"
            release.mkdir(parents=True, exist_ok=True)
            for binary in ("savior", "savior-review", "savior-network"):
                executable = release / binary
                executable.write_text("#!/bin/sh\n")
                executable.chmod(0o755)

    def refresh(self):
        with contextlib.redirect_stdout(io.StringIO()):
            self.application.refresh()

    def test_install_exact_main_after_all_gates(self):
        self.refresh()
        checkout, receipt = self.application.current()
        self.assertEqual(receipt["revision"], self.revision)
        self.assertEqual((checkout / "native/checkout").read_text(), str(checkout))
        self.assertEqual(subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=checkout,
                                                text=True).strip(), self.revision)
        self.assertLess(self.calls.index(["npm", "run", "verify"]),
                        self.calls.index(["node", "bridge/cli.mjs", "doctor"]))

    def test_same_revision_requalifies_without_rebuild(self):
        self.refresh()
        first = self.application.current()[0]
        self.calls.clear()
        self.refresh()
        self.assertEqual(self.application.current()[0], first)
        self.assertEqual(self.calls, [["npm", "run", "check:claude"],
                                     ["node", "bridge/cli.mjs", "doctor"]])

    def test_build_cache_is_excluded_from_source_inventory(self):
        self.refresh()
        checkout = self.application.current()[0]
        files = subprocess.check_output(
            ["git", "ls-files", "--others", "--exclude-standard"], cwd=checkout,
            text=True).splitlines()
        self.assertNotIn("target", files)
        self.assertTrue((checkout / "target").is_dir())
        self.assertFalse((checkout / "target").is_symlink())

    def test_failed_initial_setup_never_publishes(self):
        self.failure = ["npm", "run", "verify"]
        with self.assertRaises(subprocess.CalledProcessError):
            self.refresh()
        self.assertFalse((self.application.state / "current").exists())
        self.assertEqual(list((self.application.state / "builds").iterdir()), [])

    def test_failure_at_each_gate_retains_old_build(self):
        self.refresh()
        first = self.application.current()[0]
        self.commit("next")
        for gate in (["npm", "run", "build"], ["npm", "run", "model:fetch"],
                     ["npm", "run", "verify"], ["npm", "run", "check:claude"],
                     ["node", "bridge/cli.mjs", "doctor"]):
            with self.subTest(gate=gate):
                self.failure = gate
                with self.assertRaises(subprocess.CalledProcessError):
                    self.refresh()
                self.assertEqual(self.application.current()[0], first)
                self.assertEqual(list((self.application.state / "builds").iterdir()), [first])

    def test_successful_refresh_keeps_running_sessions_checkout(self):
        self.refresh()
        first = self.application.current()[0]
        revision = self.commit("next")
        self.refresh()
        checkout, receipt = self.application.current()
        self.assertNotEqual(checkout, first)
        self.assertTrue(first.exists())
        self.assertEqual(receipt["revision"], revision)

    def test_toolchain_change_rebuilds_and_can_fall_back(self):
        self.refresh()
        first = self.application.current()[0]
        self.settings["build_id"] = "b" * 64
        self.failure = ["npm", "run", "build"]
        with self.assertRaises(subprocess.CalledProcessError):
            self.refresh()
        self.assertEqual(self.application.current()[0], first)
        self.failure = None
        self.refresh()
        self.assertNotEqual(self.application.current()[0], first)

    def test_offline_refresh_retains_build(self):
        self.refresh()
        first = self.application.current()[0]
        with patch("savior.subprocess.check_output", side_effect=subprocess.TimeoutExpired("git", 60)):
            with self.assertRaises(subprocess.TimeoutExpired):
                self.refresh()
        self.assertEqual(self.application.current()[0], first)

    def test_concurrent_refresh_refuses_second_writer(self):
        import fcntl
        self.application.state.mkdir()
        with (self.application.state / "refresh.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with self.assertRaisesRegex(ValueError, "another refresh"):
                self.refresh()

    def test_launch_preserves_profile_and_argument_boundaries(self):
        self.refresh()
        checkout = self.application.current()[0]
        with patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": "/fixture/secondary",
                                    "DEVELOPER_PROFILE": "work",
                                    "SAVIOR_REPLACEMENT": "synthetic replacement",
                                    "SAVIOR_RUNTIME_DIR": "/stale/runtime"}):
            with patch("savior.os.execve") as execute:
                self.application.launch(["-p", "synthetic text with spaces"])
        executable, args, env = execute.call_args.args
        self.assertEqual(executable, self.settings["claude"])
        self.assertEqual(args, [executable, "--plugin-dir", str(checkout),
                                "-p", "synthetic text with spaces"])
        self.assertEqual(env["CLAUDE_CONFIG_DIR"], "/fixture/secondary")
        self.assertEqual(env["DEVELOPER_PROFILE"], "work")
        self.assertEqual(env["SAVIOR_REPLACEMENT"], "synthetic replacement")
        self.assertNotIn("SAVIOR_REPLACEMENT_STRATEGY", env)
        self.assertNotIn("SAVIOR_RUNTIME_DIR", env)

    def test_launch_applies_configured_replacement_defaults(self):
        self.refresh()
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("SAVIOR_REPLACEMENT_STRATEGY", None)
            os.environ.pop("SAVIOR_REPLACEMENT", None)
            with patch("savior.os.execve") as execute:
                self.application.launch(["-p", "synthetic"])
        _, _, env = execute.call_args.args
        self.assertEqual(env["SAVIOR_REPLACEMENT_STRATEGY"], "omit")
        self.assertNotIn("SAVIOR_REPLACEMENT", env)

        self.settings["replacement_strategy"] = "fixed_phrase"
        self.settings["replacement"] = "please"
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("SAVIOR_REPLACEMENT_STRATEGY", None)
            os.environ.pop("SAVIOR_REPLACEMENT", None)
            with patch("savior.os.execve") as execute:
                self.application.launch(["-p", "synthetic"])
        _, _, env = execute.call_args.args
        self.assertEqual(env["SAVIOR_REPLACEMENT_STRATEGY"], "fixed_phrase")
        self.assertEqual(env["SAVIOR_REPLACEMENT"], "please")

    def test_missing_or_incompatible_build_never_launches(self):
        with patch("savior.os.execve") as execute:
            with self.assertRaises(OSError):
                self.application.launch(["-p", "synthetic"])
            execute.assert_not_called()
        self.refresh()
        self.failure = ["npm", "run", "check:claude"]
        with patch("savior.os.execve") as execute:
            with self.assertRaises(subprocess.CalledProcessError):
                self.application.launch([])
            execute.assert_not_called()

    def test_management_commands_work_before_first_install(self):
        for args in (["plugin", "list"], ["--settings", "{}", "--version"]):
            with patch("savior.os.execv", side_effect=SystemExit) as execute:
                with self.assertRaises(SystemExit):
                    self.application.launch(args)
                self.assertEqual(execute.call_args.args[1], [self.settings["claude"], *args])

    def test_published_checkout_survives_build_cache_eviction(self):
        self.refresh()
        checkout = self.application.current()[0]
        shutil.rmtree(self.application.state / "build-cache")
        report = self.application.doctor()
        self.assertEqual(report["status"], "ready")
        self.assertEqual(report["checkout"], str(checkout))
        self.assertEqual(report["replacement_strategy"], "omit")
        self.assertTrue((checkout / "target/release/savior-review").is_file())

    def test_missing_runtime_binaries_trigger_rebuild_on_same_revision(self):
        self.refresh()
        first = self.application.current()[0]
        (first / "target/release/savior-review").unlink()
        with self.assertRaises(ValueError):
            self.application.doctor()
        self.refresh()
        rebuilt = self.application.current()[0]
        self.assertNotEqual(rebuilt, first)
        self.assertEqual(self.application.doctor()["status"], "ready")

    def test_cli_doctor_reports_readiness(self):
        self.refresh()
        settings_path = self.root / "settings.json"
        settings_path.write_text(json.dumps(self.settings))
        stdout = io.StringIO()
        with patch("savior.Savior", return_value=self.application):
            with patch.object(sys, "argv", ["savior.py", str(settings_path), "doctor"]):
                with contextlib.redirect_stdout(stdout):
                    self.assertEqual(main(), 0)
        report = json.loads(stdout.getvalue())
        self.assertEqual(report["status"], "ready")
        self.assertEqual(report["revision"], self.revision)

    def test_refresh_seeds_existing_model_cache_before_fetch(self):
        self.refresh()
        first = self.application.current()[0]
        artifact = first / ".cache/models/mudes-en-base/pytorch_model.bin"
        artifact.parent.mkdir(parents=True, exist_ok=True)
        artifact.write_text("verified-weights")
        partial = first / ".cache/models/mudes-en-base/vocab.txt.partial"
        partial.write_text("incomplete")
        self.commit("next")
        observed_before_fetch = []
        original_fixture = self.application.run

        def check_seeded(args, directory, env, output):
            if args == ["npm", "run", "model:fetch"]:
                observed_before_fetch.append((
                    (directory / ".cache/models/mudes-en-base/pytorch_model.bin").read_text(),
                    (directory / ".cache/models/mudes-en-base/vocab.txt.partial").exists(),
                ))
            return original_fixture(args, directory, env, output)

        self.application.run = check_seeded
        self.refresh()
        self.assertEqual(observed_before_fetch, [("verified-weights", False)])


if __name__ == "__main__":
    unittest.main()
