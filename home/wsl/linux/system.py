"""Explicit Debian WSL bootstrap, PCSC provisioning, inspection, and recovery."""

import argparse
import base64
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile

from ini_policy import patch_ini, read_ini

CONFIG = Path("/etc/wsl.conf")
UNIT = Path("/etc/systemd/system/pcscd-wsl.service")


def machine_identity():
    return Path("/etc/machine-id").read_text().strip()


def secure_parent(path):
    for parent in (path, *path.parents):
        info = parent.lstat()
        if parent.is_symlink() or info.st_uid != 0 or info.st_mode & 0o022:
            raise ValueError(
                "system recovery paths require root-owned parents without group or other write access"
            )


def command(arguments):
    try:
        result = subprocess.run(
            arguments,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        return 127, "", str(error)
    return result.returncode, result.stdout.strip(), result.stderr.strip()


def require(arguments):
    code, output, error = command(arguments)
    if code:
        raise RuntimeError(f"command failed: {arguments[0]}: {error}")
    return output


def desired_config(text, username):
    return patch_ini(
        text,
        {
            "boot": {"systemd": "true"},
            "network": {"generateResolvConf": "true"},
            "interop": {"enabled": "true", "appendWindowsPath": "true"},
            "user": {"default": username},
        },
    )


def capture_file(path):
    if path.is_symlink():
        raise ValueError(f"refusing managed-file symlink: {path}")
    try:
        content = path.read_bytes()
    except FileNotFoundError:
        return {"state": "absent"}
    return {
        "state": "present",
        "content": base64.b64encode(content).decode(),
        "mode": stat.S_IMODE(path.stat().st_mode),
    }


def atomic_write(path, content, mode=0o644):
    if path.is_symlink():
        raise ValueError(f"refusing managed-file symlink: {path}")
    descriptor, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(content)
        os.chmod(temporary, mode)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def unit_state():
    code, output, _ = command(
        (
            "systemctl",
            "show",
            "pcscd-wsl.service",
            "--property=LoadState,UnitFileState,ActiveState",
        )
    )
    if code:
        raise RuntimeError("cannot capture PCSC service state")
    values = dict(line.split("=", 1) for line in output.splitlines() if "=" in line)
    if values.get("LoadState") == "not-found":
        return {"startup": "absent", "runtime": "inactive"}
    if values.get("UnitFileState") not in ("enabled", "disabled") or values.get(
        "ActiveState"
    ) not in ("active", "inactive", "failed"):
        raise RuntimeError("unsupported PCSC service state")
    return {"startup": values["UnitFileState"], "runtime": values["ActiveState"]}


def inspect(manifest, detail):
    checks = []
    try:
        values = read_ini(CONFIG.read_text())
        expected = read_ini(desired_config("", manifest["username"]))
        for identity, value in expected.items():
            checks.append(
                {
                    "name": "/".join(identity),
                    "status": "pass" if values.get(identity) == value else "fail",
                }
            )
    except (OSError, ValueError):
        checks.append({"name": "distro_configuration", "status": "unknown"})
    for service in ("nix-daemon.service", "pcscd-wsl.service"):
        code, output, _ = command(("systemctl", "is-active", service))
        checks.append(
            {
                "name": service,
                "status": (
                    "pass"
                    if code == 0 and output == "active"
                    else "fail" if output in ("inactive", "failed") else "unknown"
                ),
            }
        )
    try:
        matches = UNIT.read_bytes() == Path(manifest["unit_source"]).read_bytes()
        checks.append(
            {"name": "pcsc_unit_version", "status": "pass" if matches else "fail"}
        )
    except OSError:
        checks.append({"name": "pcsc_unit_version", "status": "unknown"})
    report = {
        "schema_version": 1,
        "checks": checks,
        "coverage": "Linux checks only; use wsl-host inspect for Windows and restart-pending host policy",
    }
    statuses = {item["status"] for item in checks}
    report["status"] = (
        "fail" if "fail" in statuses else "unknown" if "unknown" in statuses else "pass"
    )
    if detail == "diagnostic":
        report["listeners"] = command(("ss", "-lnt"))[1]
    return report


def apply(manifest, snapshot, operation):
    if os.geteuid() != 0:
        raise PermissionError("run this named system operation with sudo")
    if snapshot.exists() or snapshot.is_symlink():
        raise ValueError("use a new recovery directory for each system apply")
    current = CONFIG.read_text() if CONFIG.exists() else ""
    desired = desired_config(current, manifest["username"])
    state = None
    if operation == "apply":
        if not Path("/run/systemd/system").is_dir():
            raise RuntimeError(
                "run bootstrap first, then explicitly restart WSL to enable systemd"
            )
        for service in ("pcscd.service", "pcscd.socket"):
            code, output, _ = command(("systemctl", "is-active", service))
            if code == 0 or output == "active":
                raise RuntimeError(
                    f"conflicting distro provider: {service}; select one PCSC provider before applying"
                )
            if output not in ("inactive", "failed", "unknown"):
                raise RuntimeError(
                    f"cannot establish conflicting provider state: {service}"
                )
        state = unit_state()
    targets = (CONFIG, UNIT) if operation == "apply" else (CONFIG,)
    saved = {
        "schema_version": 1,
        "username": manifest["username"],
        "machine": machine_identity(),
        "operation": operation,
        "files": {str(path): capture_file(path) for path in targets},
        "service": state,
    }
    ancestor = snapshot.parent
    while not ancestor.exists():
        ancestor = ancestor.parent
    secure_parent(ancestor)
    snapshot.parent.mkdir(parents=True, exist_ok=True)
    snapshot.mkdir(mode=0o700)
    # Root every Nix reference needed by old and new PCSC unit versions.
    references = {manifest["unit_source"]}
    if operation == "apply" and saved["files"][str(UNIT)]["state"] == "present":
        old_unit = base64.b64decode(saved["files"][str(UNIT)]["content"]).decode()
        references.update(re.findall(r"/nix/store/[a-z0-9]{32}-[^/\s]+", old_unit))
    for index, reference in enumerate(sorted(references)):
        require(
            (
                "nix-store",
                "--add-root",
                str(snapshot / f"unit-{index}"),
                "--indirect",
                "--realise",
                reference,
            )
        )
    atomic_write(
        snapshot / "snapshot.json", json.dumps(saved, indent=2).encode(), 0o600
    )
    original_mode = saved["files"][str(CONFIG)].get("mode", 0o644)
    atomic_write(CONFIG, desired.encode(), original_mode)
    if operation == "apply":
        source = Path(manifest["unit_source"]).read_bytes()
        changed = not UNIT.exists() or UNIT.read_bytes() != source
        atomic_write(UNIT, source)
        require(("systemctl", "daemon-reload"))
        require(("systemctl", "enable", "--now", "pcscd-wsl.service"))
        if changed:
            require(("systemctl", "restart", "pcscd-wsl.service"))
    print(
        "system configuration written; WSL configuration requires an explicit distro restart"
    )


def restore(manifest, snapshot):
    if os.geteuid() != 0:
        raise PermissionError("restore requires explicit root administration")
    path = snapshot / "snapshot.json"
    secure_parent(snapshot.parent)
    for item, mode in ((snapshot, 0o700), (path, 0o600)):
        info = item.lstat()
        if item.is_symlink() or info.st_uid != 0 or stat.S_IMODE(info.st_mode) != mode:
            raise ValueError("recovery requires a private root-owned snapshot")
    saved = json.loads(path.read_text())
    targets = (
        {str(CONFIG), str(UNIT)} if saved.get("operation") == "apply" else {str(CONFIG)}
    )
    if (
        saved.get("schema_version") != 1
        or saved.get("username") != manifest["username"]
        or saved.get("machine") != machine_identity()
        or saved.get("operation") not in ("apply", "bootstrap")
        or set(saved["files"]) != targets
    ):
        raise ValueError("snapshot manifest mismatch")
    for value in saved["files"].values():
        if value["state"] not in ("present", "absent"):
            raise ValueError("invalid saved file state")
        if value["state"] == "present":
            base64.b64decode(value["content"], validate=True)
            if type(value["mode"]) is not int or value["mode"] & ~0o777:
                raise ValueError("invalid saved file mode")
    service = saved["service"]
    if (saved["operation"] == "bootstrap") != (service is None):
        raise ValueError("snapshot operation and service state differ")
    if service is not None and (
        service.get("startup") not in ("absent", "enabled", "disabled")
        or service.get("runtime") not in ("active", "inactive", "failed")
    ):
        raise ValueError("invalid saved service state")
    for name in saved["files"]:
        if Path(name).is_symlink():
            raise ValueError("refusing recovery through a symlink")
    if service is not None and unit_state()["startup"] != "absent":
        require(("systemctl", "disable", "--now", "pcscd-wsl.service"))
    for name, value in saved["files"].items():
        target = Path(name)
        if value["state"] == "present":
            atomic_write(target, base64.b64decode(value["content"]), value["mode"])
        elif target.exists():
            if target.is_symlink():
                raise ValueError("refusing recovery through a symlink")
            target.unlink()
    if service is not None:
        require(("systemctl", "daemon-reload"))
        if service["startup"] == "enabled":
            require(("systemctl", "enable", "pcscd-wsl.service"))
        if service["runtime"] == "active":
            require(("systemctl", "start", "pcscd-wsl.service"))
    print(
        "selected system files restored; explicitly restart the distro and verify runtime behavior"
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument(
        "operation", choices=("plan", "bootstrap", "apply", "restore", "inspect")
    )
    parser.add_argument("--snapshot", type=Path)
    parser.add_argument(
        "--detail", choices=("summary", "diagnostic"), default="summary"
    )
    args = parser.parse_args()
    manifest = json.loads(args.manifest.read_text())
    if not re.fullmatch(r"[a-z_][a-z0-9_-]*", manifest["username"]):
        parser.error("invalid Linux username")
    if args.operation == "plan":
        current = CONFIG.read_text() if CONFIG.exists() else ""
        print(desired_config(current, manifest["username"]))
        return
    if (
        not Path("/proc/sys/kernel/osrelease").exists()
        or "microsoft" not in Path("/proc/sys/kernel/osrelease").read_text().lower()
    ):
        parser.error("this command requires a WSL Linux environment")
    if args.operation == "inspect":
        report = inspect(manifest, args.detail)
        print(json.dumps(report, indent=2))
        raise SystemExit({"pass": 0, "fail": 1, "unknown": 2}[report["status"]])
    if args.snapshot is None:
        parser.error("mutating operations require --snapshot")
    if args.operation == "restore":
        restore(manifest, args.snapshot.absolute())
    else:
        apply(manifest, args.snapshot.absolute(), args.operation)


if __name__ == "__main__":
    main()
