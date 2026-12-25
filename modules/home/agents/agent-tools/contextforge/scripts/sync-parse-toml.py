import json
import os
import re
import sys

from server_env import resolve

try:
    import tomllib
except ModuleNotFoundError:
    print("error: python3 lacks tomllib", file=sys.stderr)
    sys.exit(1)

config_path = sys.argv[1]
output_path = sys.argv[2]
installed_profiles = set(json.load(open(sys.argv[3]))) if len(sys.argv) > 3 else None


def read_toml(path):
    try:
        with open(path, "rb") as handle:
            return tomllib.load(handle)
    except FileNotFoundError:
        return {}
    except tomllib.TOMLDecodeError as exc:
        print(f"error: invalid toml: {exc}", file=sys.stderr)
        sys.exit(1)


pattern = re.compile(r"\$(\w+)|\${([^}]+)}")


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


def referenced_names(value):
    if isinstance(value, str):
        for match in pattern.finditer(value):
            yield match[1] or match[2]
    elif isinstance(value, dict):
        for item in value.values():
            yield from referenced_names(item)
    elif isinstance(value, list):
        for item in value:
            yield from referenced_names(item)


data = read_toml(config_path)
servers = data.get("servers", [])
if not isinstance(servers, list):
    servers = []

inventory = []
for item in servers:
    if not isinstance(item, dict):
        continue
    profiles = item.get("profiles")
    if profiles is not None and installed_profiles is not None and not installed_profiles.intersection(profiles):
        continue
    platforms = item.get("platforms") or []
    if platforms and not available_platforms.intersection(platforms):
        continue
    name = item.get("name")
    if not name:
        continue
    transport = (item.get("transport") or "http").lower()
    url = item.get("url")
    values, missing_env = resolve(config_path, item)
    headers = item.get("headers", {})
    auth_headers = item.get("auth_headers") or [
        {"key": key, "value": value} for key, value in headers.items()
    ]
    oauth_config = item.get("oauth_config") or {}
    # Keep unresolved references in the inventory. Only the management
    # process expands credentials immediately before sending a request.
    settings = {**os.environ, **values}
    missing = {var for var in referenced_names([auth_headers, oauth_config])
               if not settings.get(var, "").strip()}

    auth_type = item.get("auth_type")
    if not auth_type:
        if oauth_config:
            auth_type = "oauth"
        elif auth_headers:
            auth_type = "authheaders"
    command = item.get("command")
    args = item.get("args") or []
    env = item.get("env") or {}
    bridge = item.get("bridge") or {}
    bridge_port = bridge.get("port")
    bridge_url = bridge.get("url")
    if bridge_port and not bridge_url:
        bridge_url = f"http://127.0.0.1:{bridge_port}/mcp"
    gateway_register = item.get("gateway_register")
    if gateway_register is None:
        if transport == "http":
            gateway_register = True
        else:
            gateway_register = bool(bridge_url)

    gateway_transport = None
    if transport in ("http", "streamablehttp", "streamable_http"):
        gateway_transport = "STREAMABLEHTTP"
    elif transport == "sse":
        gateway_transport = "SSE"
    elif transport == "stdio" and bridge_url:
        # stdio servers can register via their http bridge
        gateway_transport = "STREAMABLEHTTP"

    passthrough_raw = item.get("passthrough_headers")
    passthrough_headers = (
        [str(h) for h in passthrough_raw if isinstance(h, str) and h.strip()]
        if isinstance(passthrough_raw, list)
        else []
    )

    inventory.append(
        {
            "name": name,
            "transport": transport,
            "gateway_transport": gateway_transport,
            "url": url,
            "headers": headers,
            "missing_env": missing_env,
            "missing_headers": sorted(missing),
            "auth_type": auth_type,
            "auth_headers": auth_headers,
            "oauth_config": oauth_config,
            "passthrough_headers": passthrough_headers,
            "command": command,
            "args": args,
            "env": env,
            "bridge_url": bridge_url,
            "gateway_register": bool(gateway_register),
        }
    )

inventory = sorted(inventory, key=lambda item: item["name"])
with open(output_path, "w", encoding="utf-8") as handle:
    json.dump(inventory, handle, indent=2, sort_keys=True)
