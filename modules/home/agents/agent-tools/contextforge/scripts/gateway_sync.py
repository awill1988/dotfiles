"""Reconcile existing gateway identities without removing manual deactivations."""

from collections import Counter
import json
import os
from pathlib import Path
import re
import runpy
import sys
import time
import tomllib
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from profile_access import atomic_write, reconcile
from server_env import resolve


MISSING = "missing-config"
BRIDGE_PROBE = {
    "jsonrpc": "2.0", "id": 1, "method": "initialize",
    "params": {"protocolVersion": "2025-11-25", "capabilities": {},
               "clientInfo": {"name": "contextforge-sync", "version": "0"}},
}
list_resources = runpy.run_path(str(Path(__file__).with_name("list-resources.py")))["list_resources"]


def endpoint(server):
    return server["bridge_url"] if server["transport"] == "stdio" else server["url"]


def endpoint_identity(url):
    # ContextForge canonicalizes the local IPv4 address to localhost.
    return re.sub(r"^(https?://)localhost(?=[:/])", r"\g<1>127.0.0.1", url.rstrip("/"))


def missing_keys(server):
    return sorted(set(server["missing_env"] + server["missing_headers"]))


def expand(value, settings):
    if isinstance(value, str):
        return re.sub(r"\$(\w+)|\$\{([^}]+)\}", lambda m: settings[m[1] or m[2]], value)
    if isinstance(value, list):
        return [expand(item, settings) for item in value]
    if isinstance(value, dict):
        return {key: expand(item, settings) for key, item in value.items()}
    return value


def registration(server, settings):
    body = {"name": server["name"], "url": endpoint(server)}
    if server["gateway_transport"]:
        body["transport"] = server["gateway_transport"]
    for name in ("auth_type", "auth_headers", "oauth_config", "passthrough_headers"):
        if server.get(name):
            body[name] = expand(server[name], settings)
    return body


def tag_name(tag):
    return tag.get("id") if isinstance(tag, dict) else tag


def change_tags(request, gateway, tags):
    path = "/v1/gateways/" + gateway["id"]
    request("PUT", path, {"tags": tags})


def deactivate(request, gateway):
    request("POST", f"/v1/gateways/{gateway['id']}/state?activate=false", {})


def activate(request, gateway):
    request("POST", f"/v1/gateways/{gateway['id']}/state?activate=true", {})


def adjust(request, server, gateway, settings, operation):
    """Only a configuration-owned inactive gateway may recover automatically."""
    missing = missing_keys(server)
    tags = (gateway or {}).get("tags") or []
    other_tags = [tag for tag in tags if tag_name(tag) != MISSING]
    managed = len(tags) != len(other_tags)
    enabled = gateway and gateway["enabled"]

    if operation == "disable":
        if not gateway:
            raise ValueError("no registered gateway")
        if enabled:
            deactivate(request, gateway)
        if managed:
            change_tags(request, gateway, other_tags)
        return "inactive (manual)"

    if missing:
        if enabled:
            deactivate(request, gateway)
            if not managed:
                change_tags(request, gateway, [*tags, MISSING])
        return "inactive (missing " + ", ".join(missing) + ")"

    if gateway and not enabled and not managed and operation != "enable":
        return "inactive (manual)"

    if not gateway:
        request("POST", "/v1/gateways", registration(server, settings))
        return "registered"

    path = "/v1/gateways/" + gateway["id"]
    updates = {}
    headers = gateway.get("passthroughHeaders", gateway.get("passthrough_headers")) or []
    if headers != server["passthrough_headers"]:
        updates["passthrough_headers"] = server["passthrough_headers"]
    if not enabled:
        # Header credentials may have changed while the gateway was inactive.
        body = registration(server, settings)
        for key in ("auth_type", "auth_headers", "oauth_config"):
            if key in body:
                updates[key] = body[key]
    if updates:
        request("PUT", path, updates)
    if not enabled:
        activate(request, gateway)
    if managed:
        change_tags(request, gateway, other_tags)
    if not enabled:
        return "reactivated"
    return "active" if gateway.get("reachable", True) else "offline"


def bridge_fault(url, open_url=urlopen):
    """Return why a local bridge cannot serve MCP, or "" when it answers.

    The gateway reports every unreachable bridge as http 502; the bridge's own
    reply names the cause, such as an expired upstream sign-in.
    """
    probe = Request(url, data=json.dumps(BRIDGE_PROBE).encode(), method="POST",
                    headers={"Content-Type": "application/json", "Accept": "application/json, text/event-stream"})
    try:
        with open_url(probe, timeout=10) as response:
            text = response.read().decode(errors="replace")
    except HTTPError as exc:
        return f"bridge answered http {exc.code}; see the bridge log"
    except TimeoutError:
        return "bridge timed out"
    except (URLError, OSError):
        return "bridge not listening"
    # Streamable HTTP bridges answer either plain JSON or one SSE data line.
    payload = next((line[5:] for line in text.splitlines() if line.startswith("data:")), text)
    try:
        message = json.loads(payload).get("error", {}).get("message", "")
    except (ValueError, AttributeError):
        return ""
    return " ".join(str(message).split())[:200]


def registration_failure(exc, server, open_url=urlopen):
    detail = f"http {exc.code}" if isinstance(exc, HTTPError) else type(exc).__name__
    fault = bridge_fault(server["bridge_url"], open_url) if server.get("bridge_url") else ""
    return f"{detail}; {fault}" if fault else detail


def catalog_entry(server):
    missing = missing_keys(server)
    return {
        "id": server["name"], "name": server["name"], "url": endpoint(server),
        "description": "Missing settings: " + ", ".join(missing),
        "auth_type": server["auth_type"] or "Open", "provider": "Home Manager",
        "category": "Configuration required", "tags": [MISSING],
        "transport": server["gateway_transport"], "is_available": False,
    }


def sync(base_url, data_dir, config_path, inventory, profiles, operation, target):
    token = (data_dir / "gateway-token").read_text().strip()
    if not token:
        sys.exit("missing gateway token")

    def request(method, path, body):
        req = Request(base_url + path, data=json.dumps(body).encode(), method=method,
                      headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
        with urlopen(req, timeout=40) as response:
            return json.loads(response.read() or b"{}")

    def collection(name):
        return list_resources(base_url, name, token)

    config = tomllib.loads(config_path.read_text())
    declared = {item["name"]: item for item in config["servers"]}
    entries = {item["name"]: item for item in inventory if item["gateway_register"] and endpoint(item)}
    if target and target not in entries:
        sys.exit("unknown or unavailable server")
    gateways = collection("gateways")
    counts = Counter(tool.get("gatewayId", tool.get("gateway_id")) for tool in collection("tools"))
    catalog = []
    errors = []
    status = {}
    excluded = set()
    for name, server in entries.items():
        matches = [g for g in gateways if g["name"] == name]
        if missing_keys(server) and not matches:
            catalog.append(catalog_entry(server))
        if len(matches) > 1 or matches and endpoint_identity(matches[0]["url"]) != endpoint_identity(endpoint(server)):
            excluded.add(name)
            errors.append(f"{name}: ambiguous gateway or changed endpoint")
            continue
        if target and target != name:
            continue
        gateway = matches[0] if matches else None
        values, missing = resolve(config_path, declared[name])
        server["missing_env"] = missing
        try:
            result = adjust(request, server, gateway, {**os.environ, **values}, operation)
            status[name] = result
            print(f"  {name}: {result}")
            if operation == "enable" and missing_keys(server):
                errors.append(f"{name}: supply missing settings before enabling")
            if result == "active" and not counts[gateway["id"]] and server["bridge_url"]:
                request("POST", f"/v1/gateways/{gateway['id']}/tools/refresh", {})
        except (HTTPError, URLError, TimeoutError, ValueError, KeyError) as exc:
            print(f"  {name}: registration unavailable ({registration_failure(exc, server)})", file=sys.stderr)
            if (gateway and missing_keys(server)) or target:
                errors.append(f"{name}: failed to apply state")

    atomic_write(data_dir / "mcp-catalog.json", {"catalog_servers": catalog})
    # A failed native deactivation must never leave a tool in a profile view.
    config["servers"] = [
        declared[name] for name, server in entries.items()
        if name not in excluded and not missing_keys(server) and not status.get(name, "").startswith("inactive")
    ]
    if any(value in ("registered", "reactivated") for value in status.values()):
        time.sleep(2)
    reconcile(data_dir, config, profiles, request, collection, os.environ["JWT_SECRET_KEY"])
    if errors:
        sys.exit("\n".join(errors))


if __name__ == "__main__":
    url, data, config, inventory_path, profiles_path, action, name = sys.argv[1:]
    try:
        sync(url, Path(data), Path(config), json.loads(Path(inventory_path).read_text()),
             json.loads(Path(profiles_path).read_text()), action, name)
    except HTTPError as error:
        sys.exit(f"gateway sync failed: http {error.code}")
