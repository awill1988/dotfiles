from contextlib import redirect_stdout
import io
import json
import subprocess
import unittest
from unittest.mock import patch

import posture


class PostureTests(unittest.TestCase):
    def test_failed_command_never_establishes_posture(self):
        for probe in posture.PROBES:
            with self.subTest(probe=probe.name):
                self.assertEqual(
                    posture.classify(probe, posture.CommandResult(1, "0")), "unknown"
                )

    def test_recognised_states_and_ambiguous_outputs(self):
        samples = {
            "filevault": ("FileVault is On.", "FileVault is Off."),
            "sip": (
                "System Integrity Protection status: enabled.",
                "System Integrity Protection status: disabled.",
            ),
            "authenticated_root": (
                "Authenticated Root status: enabled.",
                "Authenticated Root status: disabled.",
            ),
            "gatekeeper": ("assessments enabled", "assessments disabled"),
            "firewall": (
                "Firewall is enabled. (State = 1)",
                "Firewall is disabled. (State = 0)",
            ),
            "firewall_stealth": (
                "Firewall stealth mode is on",
                "Firewall stealth mode is off",
            ),
            "firewall_signed_allowances": (
                "Automatically allow built-in signed software ENABLED.\n"
                "Automatically allow downloaded signed software DISABLED.",
                "Automatically allow built-in signed software ENABLED.\n"
                "Automatically allow downloaded signed software ENABLED.",
            ),
            "lock_grace_period": ("0", "300"),
            "remote_login": ("Remote Login: Off", "Remote Login: On"),
        }
        for probe in posture.PROBES:
            enabled, disabled = samples.get(probe.name, ("1", "0"))
            if probe.name in ("local_document_saves", "guest_login"):
                enabled, disabled = "0", "1"
            with self.subTest(probe=probe.name):
                self.assertEqual(
                    posture.classify(probe, posture.CommandResult(0, enabled)), "pass"
                )
                self.assertEqual(
                    posture.classify(probe, posture.CommandResult(0, disabled)), "fail"
                )
                for output in (
                    "",
                    "permission denied",
                    enabled + "\nunexpected warning",
                ):
                    self.assertEqual(
                        posture.classify(probe, posture.CommandResult(0, output)),
                        "unknown",
                    )

    def test_custom_sip_configuration_is_not_reported_as_enabled(self):
        probe = next(probe for probe in posture.PROBES if probe.name == "sip")
        result = posture.CommandResult(
            0, "System Integrity Protection status: unknown (Custom Configuration)."
        )
        self.assertEqual(posture.classify(probe, result), "unknown")

    def test_authenticated_root_output_without_punctuation(self):
        probe = next(
            probe for probe in posture.PROBES if probe.name == "authenticated_root"
        )
        self.assertEqual(
            posture.classify(
                probe, posture.CommandResult(0, "Authenticated Root status: enabled")
            ),
            "pass",
        )
        self.assertEqual(
            posture.classify(
                probe, posture.CommandResult(0, "Authenticated Root status: disabled")
            ),
            "fail",
        )

    def test_json_output_and_exit_status(self):
        for status, expected_code in (("pass", 0), ("fail", 1), ("unknown", 2)):
            output = io.StringIO()
            report = {"status": status, "checks": [], "observations": []}
            with self.subTest(status=status), redirect_stdout(output), patch(
                "platform.system", return_value="Darwin"
            ), patch("posture.collect_report", return_value=report):
                code = posture.main(["--expected-user", "owner", "--format", "json"])
            self.assertEqual(code, expected_code)
            self.assertEqual(json.loads(output.getvalue()), report)

    def test_wrong_user_skips_user_preferences(self):
        commands = []

        def runner(command):
            commands.append(command)
            return posture.CommandResult(0, "unrecognised")

        report = posture.collect_report("owner", "root", runner)
        for probe in posture.PROBES:
            if probe.scope == "primary_user":
                self.assertNotIn(probe.command, commands)
                check = next(
                    check for check in report["checks"] if check["name"] == probe.name
                )
                self.assertEqual(check["status"], "unknown")
                self.assertIn("run as owner", check["evidence"])

    def test_missing_tool_and_timeout_remain_unknown(self):
        for error in (
            FileNotFoundError("missing tool"),
            PermissionError("denied"),
            subprocess.TimeoutExpired(("tool",), 5),
        ):
            with self.subTest(error=type(error).__name__), patch(
                "subprocess.run", side_effect=error
            ):
                result = posture.run_command(("tool",))
                self.assertEqual(result.returncode, -1)
                self.assertTrue(result.output)

    def test_missing_listeners_output_is_not_a_clean_scan(self):
        report = posture.collect_report(
            "owner",
            "owner",
            lambda command: posture.CommandResult(1, ""),
            detail="diagnostic",
        )
        self.assertEqual(report["status"], "unknown")
        self.assertTrue(
            all(item["status"] == "unknown" for item in report["observations"])
        )

    def test_failure_takes_precedence_over_unknown(self):
        def runner(command):
            if command == ("/usr/bin/fdesetup", "status"):
                return posture.CommandResult(0, "FileVault is Off.")
            return posture.CommandResult(1, "permission denied")

        report = posture.collect_report("owner", "owner", runner)
        self.assertEqual(report["status"], "fail")


if __name__ == "__main__":
    unittest.main()
