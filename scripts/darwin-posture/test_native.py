import unittest

import native
import posture


ABSENT = native.CommandResult(
    113, 'Bad request.\nCould not find service "com.openssh.sshd" in domain for system'
)


def ssh_runner(override, job):
    def run(command):
        if command == ("/bin/launchctl", "print-disabled", "system"):
            return native.CommandResult(0, "disabled services = {\n" + override + "\n}")
        if command == ("/bin/launchctl", "print", "system/com.openssh.sshd"):
            return job
        return native.CommandResult(1, "unavailable")

    return run


class NativeTests(unittest.TestCase):
    def test_ssh_disabled_requires_both_evidence_sources(self):
        for value in ("true", "disabled"):
            run = ssh_runner(f'"com.openssh.sshd" => {value}', ABSENT)
            report = posture.collect_report("owner", "owner", run)
            check = next(
                item for item in report["checks"] if item["name"] == "remote_login"
            )
            self.assertEqual(check["status"], "pass")
        for run in (
            ssh_runner("", ABSENT),
            ssh_runner(
                '"com.openssh.sshd" => disabled',
                native.CommandResult(113, "permission denied"),
            ),
        ):
            check = next(
                item
                for item in posture.collect_report("owner", "owner", run)["checks"]
                if item["name"] == "remote_login"
            )
            self.assertEqual(check["status"], "unknown")

    def test_loaded_job_fails_even_with_disabled_override(self):
        run = ssh_runner(
            '"com.openssh.sshd" => disabled',
            native.CommandResult(0, "system/com.openssh.sshd = {\n}"),
        )
        check = next(
            item
            for item in posture.collect_report("owner", "owner", run)["checks"]
            if item["name"] == "remote_login"
        )
        self.assertEqual(check["status"], "fail")

    def test_disable_ssh_records_exact_operations_and_is_repeatable(self):
        calls = []
        state = {"job": "loaded"}

        def run(command):
            calls.append(command)
            if command[1] == "print-disabled":
                return native.CommandResult(0, "disabled services = {\n}")
            if command[1] == "print":
                return (
                    native.CommandResult(0, "system/com.openssh.sshd = {\n}")
                    if state["job"] == "loaded"
                    else ABSENT
                )
            if command[1] == "bootout":
                state["job"] = "absent"
            return native.CommandResult(0, "")

        native.disable_ssh(run)
        native.disable_ssh(run)
        self.assertEqual(
            calls.count(("/bin/launchctl", "bootout", "system/com.openssh.sshd")), 1
        )
        self.assertEqual(
            calls.count(("/bin/launchctl", "disable", "system/com.openssh.sshd")), 2
        )

    def test_disable_ssh_rejects_unknown_job_state(self):
        with self.assertRaises(RuntimeError):
            native.disable_ssh(lambda command: native.CommandResult(1, "denied"))

    def test_idle_timer_checks_both_power_sources(self):
        for minutes, expected in ((0, "fail"), (5, "pass"), (30, "fail")):

            def run(command):
                if command == ("/usr/bin/pmset", "-g", "custom"):
                    return native.CommandResult(
                        0,
                        f"Battery Power:\n displaysleep 5\nAC Power:\n displaysleep {minutes}\n",
                    )
                return native.CommandResult(1, "denied")

            check = next(
                item
                for item in posture.collect_report("owner", "owner", run)["checks"]
                if item["name"] == "display_idle_interval"
            )
            self.assertEqual(check["status"], expected)
        with self.assertRaises(ValueError):
            native.read_display_sleep("AC Power:\n displaysleep 5\n displaysleep 0")

    def test_summary_does_not_collect_process_or_exception_inventory(self):
        calls = []

        def run(command):
            calls.append(command)
            return native.CommandResult(1, "private evidence")

        report = posture.summary_report(posture.collect_report("owner", "owner", run))
        self.assertNotIn((posture.FIREWALL, "--listapps"), calls)
        self.assertNotIn(("/usr/sbin/lsof", "-nP", "-iTCP", "-sTCP:LISTEN"), calls)
        self.assertNotIn("private evidence", str(report))
        self.assertNotIn("expected_user", report)
        self.assertEqual(report["coverage"]["result_scope"], "evaluated_controls")

    def test_diagnostic_mode_explicitly_collects_exception_inventory(self):
        report = posture.collect_report(
            "owner",
            "owner",
            lambda command: native.CommandResult(0, "evidence"),
            "diagnostic",
        )
        self.assertIn(
            "firewall_exceptions", [item["name"] for item in report["observations"]]
        )

    def test_update_history_does_not_claim_update_availability(self):
        history = posture.update_history(
            lambda command: native.CommandResult(
                0, "macOS Example 1.0 01/01/2000, 12:00:00"
            )
        )
        self.assertEqual(history["status"], "review_due")
        self.assertIn("not update availability", history["scope"])
        for result in (
            native.CommandResult(1, "denied"),
            native.CommandResult(0, "macOS Example 1.0 99/99/2000, 12:00:00"),
        ):
            self.assertEqual(
                posture.update_history(lambda command: result)["status"], "unknown"
            )


if __name__ == "__main__":
    unittest.main()
