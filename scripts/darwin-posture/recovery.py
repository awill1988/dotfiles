"""Capture selected mutable settings and retain the closures needed for recovery."""

import argparse
import base64
import json
import os
from pathlib import Path
import plistlib
import platform
import pwd
import re
import stat

from native import (
    disable_ssh,
    read_display_sleep,
    read_ssh_state,
    require_success,
    run_command,
)

FIREWALL = "/usr/libexec/ApplicationFirewall/socketfilterfw"
READ_FIREWALL = (
    "--getglobalstate",
    "--getblockall",
    "--getallowsigned",
    "--getstealthmode",
)


def firewall_restore_commands(evidence):
    patterns = (
        (
            "--getglobalstate",
            r"Firewall is (enabled|disabled)\. \(State = [012]\)",
            "--setglobalstate",
            "enabled",
        ),
        (
            "--getblockall",
            r"Firewall has block all state set to (enabled|disabled)\.",
            "--setblockall",
            "enabled",
        ),
        (
            "--getstealthmode",
            r"Firewall stealth mode is (on|off)\.?",
            "--setstealthmode",
            "on",
        ),
    )
    commands = []
    for key, expression, operation, enabled in patterns:
        match = re.fullmatch(expression, evidence[key])
        if not match:
            raise ValueError(f"unrecognised firewall evidence: {key}")
        commands.append((FIREWALL, operation, "on" if match[1] == enabled else "off"))
    match = re.fullmatch(
        r"Automatically allow built-in signed software (ENABLED|DISABLED)\.\nAutomatically allow downloaded signed software (ENABLED|DISABLED)\.",
        evidence["--getallowsigned"],
    )
    if not match:
        raise ValueError("unrecognised signed-app firewall evidence")
    commands.extend(
        (FIREWALL, key, "on" if match[index] == "ENABLED" else "off")
        for index, key in ((1, "--setallowsigned"), (2, "--setallowsignedapp"))
    )
    return commands


def host_id(runner):
    output = require_success(
        ("/usr/sbin/ioreg", "-rd1", "-c", "IOPlatformExpertDevice"), runner
    )
    match = re.search(r'"IOPlatformUUID"\s*=\s*"([A-Fa-f0-9-]+)"', output)
    if not match:
        raise ValueError("cannot establish host identity")
    return match[1]


def read_preferences(manifest, runner):
    preferences = []
    for item in manifest["preferences"]:
        result = runner(("/usr/bin/defaults", "export", item["domain"], "-"))
        if result.returncode == 0:
            values = plistlib.loads(result.output.encode())
            if not isinstance(values, dict):
                raise ValueError("preference domain is not a dictionary")
        elif re.fullmatch(
            r"Domain .+ does not exist", result.output.strip().rstrip(".")
        ):
            values = {}
        else:
            raise RuntimeError(f"cannot capture preference domain: {item['domain']}")
        for key in item["keys"]:
            entry = {
                "scope": item["scope"],
                "domain": item["domain"],
                "key": key,
                "state": "absent",
            }
            if key in values:
                entry.update(
                    state="present",
                    plist=base64.b64encode(plistlib.dumps(values[key])).decode(),
                )
            preferences.append(entry)
    return preferences


def prepare_snapshot(
    manifest, destination, previous, recovery_package, runner=run_command
):
    destination = Path(destination)
    if destination.exists() or destination.is_symlink():
        snapshot = load_snapshot(destination, manifest, os.geteuid())
        if (
            snapshot["host_id"] != host_id(runner)
            or snapshot["previous_system"] != previous
            or snapshot["recovery_package"] != recovery_package
        ):
            raise ValueError("existing snapshot belongs to another preparation")
        return snapshot
    # Read everything before creating a complete recovery artifact.
    preferences = read_preferences(manifest, runner)
    firewall = {
        flag: require_success((FIREWALL, flag), runner) for flag in READ_FIREWALL
    }
    firewall_restore_commands(firewall)
    power = read_display_sleep(
        require_success(("/usr/bin/pmset", "-g", "custom"), runner)
    )
    ssh = read_ssh_state(runner)
    if "unknown" in ssh.values():
        raise ValueError("cannot capture SSH state")
    snapshot = {
        "schema_version": 1,
        "manifest": manifest,
        "host_id": host_id(runner),
        "previous_system": previous,
        "recovery_package": recovery_package,
        "preferences": preferences,
        "firewall": firewall,
        "display_sleep": power,
        "ssh": ssh,
        "firewall_exceptions": require_success((FIREWALL, "--listapps"), runner),
    }
    validate_snapshot(snapshot, manifest)
    destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    destination.mkdir(mode=0o700)
    for name, target in (("generation", previous), ("recovery", recovery_package)):
        require_success(
            (
                "nix-store",
                "--add-root",
                str(destination / name),
                "--indirect",
                "--realise",
                target,
            ),
            runner,
        )
    path = destination / "snapshot.json"
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w") as stream:
        json.dump(snapshot, stream, indent=2)
        stream.write("\n")
    return snapshot


def load_snapshot(directory, manifest, owner_id):
    info = directory.lstat()
    path = directory / "snapshot.json"
    file_info = path.lstat()
    if (
        not stat.S_ISDIR(info.st_mode)
        or info.st_uid != owner_id
        or stat.S_IMODE(info.st_mode) != 0o700
        or not stat.S_ISREG(file_info.st_mode)
        or file_info.st_uid != owner_id
        or stat.S_IMODE(file_info.st_mode) != 0o600
    ):
        raise ValueError(
            "snapshot must be a private owner-owned directory and regular file"
        )
    with open(path) as source:
        snapshot = json.load(source)
    validate_snapshot(snapshot, manifest)
    return snapshot


def validate_snapshot(snapshot, manifest):
    if snapshot.get("schema_version") != 1 or snapshot.get("manifest") != manifest:
        raise ValueError("snapshot does not match this recovery manifest")
    expected = {
        (item["scope"], item["domain"], key)
        for item in manifest["preferences"]
        for key in item["keys"]
    }
    seen = set()
    for item in snapshot["preferences"]:
        identity = item["scope"], item["domain"], item["key"]
        if (
            identity not in expected
            or identity in seen
            or item["state"] not in ("present", "absent")
        ):
            raise ValueError("unexpected or duplicate preference in snapshot")
        seen.add(identity)
        if item["state"] == "present":
            plistlib.loads(base64.b64decode(item["plist"], validate=True))
    if seen != expected:
        raise ValueError("incomplete preference snapshot")
    firewall_restore_commands(snapshot["firewall"])
    if not {"AC Power", "Battery Power"}.issubset(snapshot["display_sleep"]) or any(
        key not in ("AC Power", "Battery Power", "UPS Power")
        or type(value) is not int
        or value < 0
        for key, value in snapshot["display_sleep"].items()
    ):
        raise ValueError("invalid power snapshot")
    if snapshot["ssh"]["override"] not in (
        "default",
        "enabled",
        "disabled",
    ) or snapshot["ssh"]["job"] not in ("loaded", "absent"):
        raise ValueError("invalid SSH snapshot")


def restore_snapshot(snapshot, manifest, user_id, runner=run_command):
    validate_snapshot(snapshot, manifest)
    if snapshot["host_id"] != host_id(runner):
        raise ValueError("snapshot belongs to another host")
    # Validate the entire artifact before issuing the first settings write.
    commands = []
    for item in snapshot["preferences"]:
        prefix = ("/usr/bin/defaults",)
        if item["scope"] == "user":
            prefix = (
                "/bin/launchctl",
                "asuser",
                str(user_id),
                "/usr/bin/sudo",
                f"--user={manifest['primary_user']}",
                "--",
                "/usr/bin/defaults",
            )
        if item["state"] == "present":
            payload = base64.b64decode(item["plist"], validate=True).decode()
            commands.append((*prefix, "write", item["domain"], item["key"], payload))
        else:
            commands.append((*prefix, "delete", item["domain"], item["key"]))
    for command in commands:
        result = runner(command)
        if result.returncode != 0 and not (
            "delete" in command and "does not exist" in result.output
        ):
            raise RuntimeError(
                "preference restoration failed; artifact retained for retry"
            )
    for command in firewall_restore_commands(snapshot["firewall"]):
        require_success(command, runner)
    for source, minutes in snapshot["display_sleep"].items():
        flag = {"AC Power": "-c", "Battery Power": "-b", "UPS Power": "-u"}[source]
        require_success(("/usr/bin/pmset", flag, "displaysleep", str(minutes)), runner)
    state = snapshot["ssh"]
    if state["job"] == "absent":
        disable_ssh(runner)
        if state["override"] == "enabled":
            require_success(
                ("/bin/launchctl", "enable", "system/com.openssh.sshd"), runner
            )
    else:
        require_success(("/bin/launchctl", "enable", "system/com.openssh.sshd"), runner)
        current = read_ssh_state(runner)
        if current["job"] == "unknown":
            raise RuntimeError("cannot establish SSH state during recovery")
        if current["job"] == "absent":
            require_success(
                (
                    "/bin/launchctl",
                    "bootstrap",
                    "system",
                    "/System/Library/LaunchDaemons/ssh.plist",
                ),
                runner,
            )
        if state["override"] == "disabled":
            require_success(
                ("/bin/launchctl", "disable", "system/com.openssh.sshd"), runner
            )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--recovery-package", required=True)
    parser.add_argument("operation", choices=("prepare", "restore"))
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    if platform.system() != "Darwin":
        parser.error("recovery requires macOS")
    with open(args.manifest) as source:
        manifest = json.load(source)
    owner = pwd.getpwnam(manifest["primary_user"])
    if args.operation == "prepare":
        if os.geteuid() != owner.pw_uid:
            parser.error("prepare must run as the configured primary user")
        previous = str(Path("/run/current-system").resolve(strict=True))
        for reference in (previous, args.recovery_package):
            if not Path(reference).is_dir() or Path(reference).parent != Path(
                "/nix/store"
            ):
                parser.error("recovery requires concrete Nix store closures")
        prepare_snapshot(
            manifest, args.directory.absolute(), previous, args.recovery_package
        )
        print(f"recovery snapshot prepared: {args.directory}")
    else:
        if os.geteuid() != 0:
            parser.error("restore requires explicit root administration")
        directory = args.directory.absolute()
        snapshot = load_snapshot(directory, manifest, owner.pw_uid)
        restore_snapshot(snapshot, manifest, owner.pw_uid)
        print(
            "selected settings restored; verify app exceptions and runtime behavior separately"
        )


if __name__ == "__main__":
    main()
