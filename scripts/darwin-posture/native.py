"""Narrow native command contracts shared by inspection and recovery."""

from dataclasses import dataclass
import os
import re
import subprocess


@dataclass(frozen=True)
class CommandResult:
    returncode: int
    output: str


def run_command(command):
    try:
        result = subprocess.run(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=15,
            env=dict(os.environ, LC_ALL="C", LANG="C"),
            check=False,
        )
        return CommandResult(result.returncode, result.stdout.strip())
    except (OSError, subprocess.TimeoutExpired) as error:
        return CommandResult(-1, str(error))


def require_success(command, runner=run_command):
    result = runner(tuple(command))
    if result.returncode != 0:
        raise RuntimeError(f"command failed: {command[0]}: {result.output}")
    return result.output


def read_ssh_state(runner=run_command):
    overrides = runner(("/bin/launchctl", "print-disabled", "system"))
    override = "unknown"
    if overrides.returncode == 0 and "disabled services = {" in overrides.output:
        match = re.search(
            r'^\s*"com\.openssh\.sshd"\s*=>\s*(true|false|disabled|enabled)\s*$',
            overrides.output,
            re.M,
        )
        override = (
            ("disabled" if match[1] in ("true", "disabled") else "enabled")
            if match
            else "default"
        )
    result = runner(("/bin/launchctl", "print", "system/com.openssh.sshd"))
    job = "unknown"
    if result.returncode == 0 and re.search(
        r"^system/com\.openssh\.sshd\s*=\s*\{", result.output, re.M
    ):
        job = "loaded"
    elif (
        result.returncode == 113
        and 'Could not find service "com.openssh.sshd" in domain for system'
        in result.output
    ):
        job = "absent"
    return {"override": override, "job": job}


def read_display_sleep(output):
    values = {}
    section = None
    for line in output.splitlines():
        match = re.fullmatch(r"(Battery Power|AC Power|UPS Power):", line.strip())
        if match:
            section = match[1]
        elif section:
            match = re.fullmatch(r"\s*displaysleep\s+(\d+)\s*", line)
            if match:
                if section in values:
                    raise ValueError("duplicate display-sleep value")
                values[section] = int(match[1])
    if "AC Power" not in values:
        raise ValueError("missing AC display-sleep setting")
    return values


def disable_ssh(runner=run_command):
    state = read_ssh_state(runner)
    if state["job"] == "unknown":
        raise RuntimeError("cannot establish SSH job state")
    if state["job"] == "loaded":
        require_success(
            ("/bin/launchctl", "bootout", "system/com.openssh.sshd"), runner
        )
    require_success(("/bin/launchctl", "disable", "system/com.openssh.sshd"), runner)


if __name__ == "__main__":
    import sys

    if sys.argv[1:] != ["disable-ssh"] or os.geteuid() != 0:
        raise SystemExit("disable-ssh requires explicit root administration")
    disable_ssh()
