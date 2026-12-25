"""Resolve each server's declared settings without putting their values in argv."""

import os
from pathlib import Path
import re
import stat
import sys
import tomllib


def requirements(server):
    names = server.get("required_env", [])
    if not isinstance(names, list) or any(
        not isinstance(key, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key)
        for key in names
    ):
        raise ValueError(f"{server['name']}: invalid required_env")
    return set(names)


def settings_path(config, name):
    if not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_.-]*", name):
        raise ValueError("invalid server name")
    return Path(config).parent / "servers" / f"{name}.env"


def read_settings(path, keys):
    """Read literal assignments only. A private file replaces inherited settings."""
    try:
        fd = os.open(path, os.O_NOFOLLOW | os.O_RDONLY | os.O_NONBLOCK)
    except FileNotFoundError:
        return {key: os.environ.get(key, "") for key in keys}
    with os.fdopen(fd, encoding="utf-8") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ValueError("expected a private file")
        values = {}
        for line in stream:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            name, sep, value = line.partition("=")
            if not sep or name not in keys or name in values or "\0" in value:
                raise ValueError("invalid server setting")
            values[name] = value.strip()
    return values


def resolve(config, server):
    keys = requirements(server)
    if not keys:
        return {}, []
    path = settings_path(config, server["name"])
    try:
        values = read_settings(path, keys)
    except (OSError, ValueError):
        print(f"{server['name']}: invalid settings or permissions in {path}", file=sys.stderr)
        return {}, sorted(keys)
    missing = sorted(key for key in keys if not values.get(key, "").strip())
    return values, missing


def launch(config, name):
    with open(config, "rb") as stream:
        server = next(item for item in tomllib.load(stream)["servers"] if item["name"] == name)
    settings, missing = resolve(config, server)
    if missing:
        sys.exit(f"{name}: missing configuration: {', '.join(missing)}")
    os.environ.update(settings)
    for key, value in server.get("env", {}).items():
        os.environ[key] = os.path.expandvars(value)
    command = [server["command"], *server.get("args", [])]
    argv = [os.path.expanduser(os.path.expandvars(arg)) for arg in command]
    os.execvp(argv[0], argv)


if __name__ == "__main__":
    launch(*sys.argv[1:])
