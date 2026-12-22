"""Read macOS posture without remediation, network access, or privilege changes."""

import argparse
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import os
import platform
import pwd
import re


from native import CommandResult, run_command, read_display_sleep, read_ssh_state


@dataclass(frozen=True)
class Probe:
    name: str
    command: tuple[str, ...]
    expected: str
    unexpected: str
    scope: str = "system"


FIREWALL = "/usr/libexec/ApplicationFirewall/socketfilterfw"
DEFAULTS = "/usr/bin/defaults"
PROBES = (
    Probe(
        "filevault",
        ("/usr/bin/fdesetup", "status"),
        r"FileVault is On\.",
        r"FileVault is Off\.",
    ),
    Probe(
        "sip",
        ("/usr/bin/csrutil", "status"),
        r"System Integrity Protection status: enabled\.",
        r"System Integrity Protection status: disabled\.",
    ),
    Probe(
        "authenticated_root",
        ("/usr/bin/csrutil", "authenticated-root", "status"),
        r"Authenticated Root status: enabled\.?",
        r"Authenticated Root status: disabled\.?",
    ),
    Probe(
        "gatekeeper",
        ("/usr/sbin/spctl", "--status"),
        r"assessments enabled",
        r"assessments disabled",
    ),
    Probe(
        "firewall",
        (FIREWALL, "--getglobalstate"),
        r"Firewall is enabled\. \(State = 1\)",
        r"Firewall is disabled\. \(State = 0\)",
    ),
    Probe(
        "firewall_stealth",
        (FIREWALL, "--getstealthmode"),
        r"Firewall stealth mode is on\.?",
        r"Firewall stealth mode is off\.?",
    ),
    Probe(
        "firewall_signed_allowances",
        (FIREWALL, "--getallowsigned"),
        r"Automatically allow built-in signed software ENABLED\.\n"
        r"Automatically allow downloaded signed software DISABLED\.",
        r"Automatically allow built-in signed software (?:ENABLED|DISABLED)\.\n"
        r"Automatically allow downloaded signed software (?:ENABLED|DISABLED)\.",
    ),
    Probe(
        "download_quarantine",
        (DEFAULTS, "read", "com.apple.LaunchServices", "LSQuarantine"),
        r"1",
        r"0",
        "primary_user",
    ),
    Probe(
        "lock_authentication",
        (DEFAULTS, "read", "com.apple.screensaver", "askForPassword"),
        r"1",
        r"0",
        "primary_user",
    ),
    Probe(
        "lock_grace_period",
        (DEFAULTS, "read", "com.apple.screensaver", "askForPasswordDelay"),
        r"0",
        r"[1-9][0-9]*",
        "primary_user",
    ),
    Probe(
        "local_document_saves",
        (DEFAULTS, "read", "NSGlobalDomain", "NSDocumentSaveNewDocumentsToCloud"),
        r"0",
        r"1",
        "primary_user",
    ),
    Probe(
        "guest_login",
        (
            DEFAULTS,
            "read",
            "/Library/Preferences/com.apple.loginwindow",
            "GuestEnabled",
        ),
        r"0",
        r"1",
    ),
    Probe(
        "macos_installation_preference",
        (
            DEFAULTS,
            "read",
            "/Library/Preferences/com.apple.SoftwareUpdate",
            "AutomaticallyInstallMacOSUpdates",
        ),
        r"1",
        r"0",
    ),
    *(
        Probe(
            name,
            (DEFAULTS, "read", "/Library/Preferences/com.apple.SoftwareUpdate", key),
            r"1",
            r"0",
        )
        for name, key in (
            ("update_checks_preference", "AutomaticCheckEnabled"),
            ("update_download_preference", "AutomaticDownload"),
            ("security_data_preference", "ConfigDataInstall"),
            ("security_updates_preference", "CriticalUpdateInstall"),
        )
    ),
)

OBSERVATIONS = (
    (
        "firewall_exceptions",
        (FIREWALL, "--listapps"),
        "existing exceptions require review",
    ),
    (
        "tcp_listeners",
        ("/usr/sbin/lsof", "-nP", "-iTCP", "-sTCP:LISTEN"),
        "visible to the invoking user; other users' listeners may be omitted",
    ),
    (
        "disabled_system_services",
        ("/bin/launchctl", "print-disabled", "system"),
        "disabled overrides only; absence does not establish service state",
    ),
)


def classify(probe, result):
    """Only recognised successful output establishes a policy match or mismatch."""
    if result.returncode != 0:
        return "unknown"
    if re.fullmatch(probe.expected, result.output):
        return "pass"
    if re.fullmatch(probe.unexpected, result.output):
        return "fail"
    return "unknown"


def collect_report(expected_user, invoking_user, runner=run_command, detail="summary"):
    checks = []
    for probe in PROBES:
        if probe.scope == "primary_user" and invoking_user != expected_user:
            result = CommandResult(
                -1, f"run as {expected_user}; invoking user is {invoking_user}"
            )
        else:
            result = runner(probe.command)
        checks.append(
            {
                "name": probe.name,
                "status": classify(probe, result),
                "command": list(probe.command),
                "returncode": result.returncode,
                "evidence": result.output,
            }
        )

    state = read_ssh_state(runner)
    ssh_status = "unknown"
    if state["job"] == "loaded" or state["override"] == "enabled":
        ssh_status = "fail"
    elif state == {"override": "disabled", "job": "absent"}:
        ssh_status = "pass"
    checks.append(
        {
            "name": "remote_login",
            "status": ssh_status,
            "evidence": f"override {state['override']}; job {state['job']}",
        }
    )

    power = runner(("/usr/bin/pmset", "-g", "custom"))
    power_status = "unknown"
    try:
        if power.returncode == 0:
            timers = read_display_sleep(power.output)
            if "Battery Power" in timers:
                power_status = (
                    "pass"
                    if all(0 < minutes <= 5 for minutes in timers.values())
                    else "fail"
                )
    except ValueError:
        pass
    checks.append(
        {
            "name": "display_idle_interval",
            "status": power_status,
            "evidence": power.output,
        }
    )

    observations = []
    for name, command, scope in OBSERVATIONS if detail == "diagnostic" else ():
        result = runner(command)
        observations.append(
            {
                "name": name,
                "status": "observed" if result.returncode == 0 else "unknown",
                "scope": scope,
                "command": list(command),
                "returncode": result.returncode,
                "evidence": result.output,
            }
        )

    statuses = {check["status"] for check in checks}
    overall = (
        "fail" if "fail" in statuses else "unknown" if "unknown" in statuses else "pass"
    )
    return {
        "schema_version": 2,
        "collected_at": datetime.now(timezone.utc).isoformat(),
        "macos_version": platform.mac_ver()[0],
        "invoking_user": invoking_user,
        "expected_user": expected_user,
        "status": overall,
        "coverage": {
            "result_scope": "evaluated_controls",
            "runtime_enforcement": "manual_verification_required",
            "network_exceptions": "not_evaluated",
            "update_availability": "not_checked",
        },
        "maintenance": update_history(runner),
        "limits": "preference readback does not verify lock, network, or update behaviour",
        "checks": checks,
        "observations": observations,
    }


def update_history(runner):
    result = runner(("/usr/sbin/softwareupdate", "--history", "--all"))
    dates = []
    if result.returncode == 0:
        for line in result.output.splitlines():
            match = re.fullmatch(
                r"macOS\s+.+?\s+(\d{2}/\d{2}/\d{4}),?\s+\d{2}:\d{2}:\d{2}\s*", line
            )
            if match:
                try:
                    dates.append(datetime.strptime(match[1], "%m/%d/%Y").date())
                except ValueError:
                    pass
    if not dates:
        return {
            "status": "unknown",
            "scope": "installation history, not update availability",
        }
    latest = max(dates)
    age = (datetime.now(timezone.utc).date() - latest).days
    if age < 0:
        return {
            "status": "unknown",
            "scope": "installation history, not update availability",
        }
    return {
        "status": "review_due" if age > 30 else "observed",
        "latest_macos_install": latest.isoformat(),
        "age_days": age,
        "scope": "installation history, not update availability",
    }


def summary_report(report):
    return {
        **{
            key: value
            for key, value in report.items()
            if key not in ("invoking_user", "expected_user", "checks", "observations")
        },
        "checks": [
            {"name": item["name"], "status": item["status"]}
            for item in report["checks"]
        ],
        "observations": [],
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--expected-user",
        required=True,
        help="primary macOS user whose preferences are managed",
    )
    parser.add_argument(
        "--detail", choices=("summary", "diagnostic"), default="summary"
    )
    parser.add_argument("--format", choices=("text", "json"), default="text")
    arguments = parser.parse_args(argv)
    if platform.system() != "Darwin":
        parser.error("darwin-posture requires macOS")

    invoking_user = pwd.getpwuid(os.geteuid()).pw_name
    report = collect_report(
        arguments.expected_user, invoking_user, detail=arguments.detail
    )
    if arguments.detail == "summary":
        report = summary_report(report)
    if arguments.format == "json":
        print(json.dumps(report, indent=2))
    else:
        print(
            f"macos evaluated controls: {report['status']} ({report['macos_version']})"
        )
        for check in report["checks"]:
            print(f"{check['status']:7} {check['name']}: {check.get('evidence', '')}")
        for observation in report["observations"]:
            print(
                f"\n{observation['name']} ({observation['status']}; {observation['scope']}):"
            )
            print(observation["evidence"] or "no output")
        print(f"\nmaintenance: {report['maintenance']}")
        print(f"\n{report['limits']}")
    return {"pass": 0, "fail": 1, "unknown": 2}[report["status"]]


if __name__ == "__main__":
    raise SystemExit(main())
