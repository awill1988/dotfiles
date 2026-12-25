import json
import os
import shlex
import sys
from pathlib import Path

from server_env import requirements, resolve, settings_path

try:
    import tomllib
except ModuleNotFoundError:
    print("error: python3 lacks tomllib", file=sys.stderr)
    sys.exit(1)

config_path = sys.argv[1]
with open(config_path, "rb") as f:
    data = tomllib.load(f)


def current_platforms():
    platforms = {"linux" if sys.platform.startswith("linux") else sys.platform}
    if sys.platform.startswith("linux"):
        try:
            with open("/proc/version", encoding="utf-8") as version_file:
                if "microsoft" in version_file.read().lower():
                    platforms.add("wsl")
        except OSError:
            pass
    return platforms


available_platforms = current_platforms()
installed_profiles = set(json.loads(open(sys.argv[2]).read())) if len(sys.argv) > 2 else None

for server in data.get("servers", []):
    if not isinstance(server, dict):
        continue
    profiles = server.get("profiles")
    if profiles is not None and installed_profiles is not None and not installed_profiles.intersection(profiles):
        continue
    transport = (server.get("transport") or "").lower()
    if transport != "stdio":
        continue
    platforms = server.get("platforms") or []
    if platforms and not available_platforms.intersection(platforms):
        continue
    bridge = server.get("bridge") or {}
    port = bridge.get("port")
    if not port:
        continue
    native = "true" if bridge.get("native") else "false"
    name = server.get("name", "unknown")
    command = server.get("command", "")
    args = server.get("args") or []
    if requirements(server):
        path = settings_path(config_path, name)
        _, missing = resolve(config_path, server)
        if len(sys.argv) > 3 and sys.argv[3] == "revisions":
            if missing:
                revision = "missing"
            else:
                try:
                    revision = str(path.stat().st_ctime_ns)
                except FileNotFoundError:
                    revision = "inherited"
            print(f"{name}\t{revision}")
            continue
        # Read credentials inside the child, after translation. Never embed
        # the settings in the process arguments or the supervisor log.
        command = shlex.join([sys.executable, str(Path(__file__).with_name("server_env.py")), config_path, name])
        print(f"{name}\t{port}\t{native}\t{command}\t")
        continue
    if len(sys.argv) > 3:
        continue
    env = server.get("env") or {}
    cmd_parts = [os.path.expanduser(os.path.expandvars(part)) for part in [command] + args]
    env_pairs = " ".join(f"{key}={shlex.quote(os.path.expandvars(value))}" for key, value in env.items())
    print(f"{name}\t{port}\t{native}\t{shlex.join(cmd_parts)}\t{env_pairs}")
