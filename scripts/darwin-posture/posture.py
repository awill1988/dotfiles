"""Read macOS posture without remediation, network access, or privilege changes."""

import argparse
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import os
import platform
import pwd
import re
import subprocess


@dataclass(frozen=True)
class CommandResult:
    returncode: int
    output: str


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
        "automatic_macos_updates",
        (
            DEFAULTS,
            "read",
            "/Library/Preferences/com.apple.SoftwareUpdate",
            "AutomaticallyInstallMacOSUpdates",
        ),
        r"1",
        r"0",
    ),
    Probe(
        "remote_login",
        ("/usr/sbin/systemsetup", "-getremotelogin"),
        r"Remote Login: Off",
        r"Remote Login: On",
    ),
)

OBSERVATIONS = (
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


def run_command(command):
    environment = dict(os.environ, LC_ALL="C", LANG="C")
    try:
        result = subprocess.run(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=5,
            env=environment,
            check=False,
        )
        return CommandResult(result.returncode, result.stdout.strip())
    except (OSError, subprocess.TimeoutExpired) as error:
        return CommandResult(-1, str(error))


def classify(probe, result):
    """Only recognised successful output establishes a policy match or mismatch."""
    if result.returncode != 0:
        return "unknown"
    if re.fullmatch(probe.expected, result.output):
        return "pass"
    if re.fullmatch(probe.unexpected, result.output):
        return "fail"
    return "unknown"


def collect_report(expected_user, invoking_user, runner=run_command):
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

    observations = []
    for name, command, scope in OBSERVATIONS:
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
        "schema_version": 1,
        "collected_at": datetime.now(timezone.utc).isoformat(),
        "macos_version": platform.mac_ver()[0],
        "invoking_user": invoking_user,
        "expected_user": expected_user,
        "status": overall,
        "limits": "preference readback does not verify lock, network, or update behaviour",
        "checks": checks,
        "observations": observations,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--expected-user",
        required=True,
        help="primary macOS user whose preferences are managed",
    )
    parser.add_argument("--format", choices=("text", "json"), default="text")
    arguments = parser.parse_args(argv)
    if platform.system() != "Darwin":
        parser.error("darwin-posture requires macOS")

    invoking_user = pwd.getpwuid(os.geteuid()).pw_name
    report = collect_report(arguments.expected_user, invoking_user)
    if arguments.format == "json":
        print(json.dumps(report, indent=2))
    else:
        print(f"macos posture: {report['status']} ({report['macos_version']})")
        for check in report["checks"]:
            print(f"{check['status']:7} {check['name']}: {check['evidence']}")
        for observation in report["observations"]:
            print(
                f"\n{observation['name']} ({observation['status']}; {observation['scope']}):"
            )
            print(observation["evidence"] or "no output")
        print(f"\n{report['limits']}")
    return {"pass": 0, "fail": 1, "unknown": 2}[report["status"]]


if __name__ == "__main__":
    raise SystemExit(main())
