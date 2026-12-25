"""Reconcile cwd-selected client views without sharing management credentials."""

import fnmatch
import json
import os
from pathlib import Path
import runpy
import sys
import tempfile
import time
import tomllib
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import uuid

import jwt


CLIENT_PERMISSIONS = [
    "servers.read", "tools.read", "tools.execute", "resources.read", "prompts.read",
]


def atomic_write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "w") as stream:
            json.dump(value, stream)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def tool_ids_for_profile(config, gateways, tools, profile):
    """Authorize by gateway identity, never by a tool's display-name prefix."""
    allowed_names = {
        server["name"] for server in config.get("servers", [])
        if profile in server.get("profiles", [profile])
    }
    allowed_gateways = {gateway["id"] for gateway in gateways if gateway["name"] in allowed_names and gateway.get("enabled", True)}
    patterns = config.get("exclude_tools", [])
    return sorted({
        tool["id"] for tool in tools
        if tool.get("enabled", True) and tool.get("gatewayId", tool.get("gateway_id")) in allowed_gateways
        and not any(fnmatch.fnmatch(tool["name"], pattern) for pattern in patterns)
    })


def reconcile(data_dir, config, profiles, request, list_collection, signing_key):
    gateways = list_collection("gateways")
    tools = list_collection("tools")
    servers = {server["name"]: server for server in list_collection("servers")}
    # Existing clients must reconnect after migration; the legacy shared view
    # must never retain custom work tools as an alternate route.
    legacy = servers.get("contextforge-all")
    if legacy:
        request("PUT", f'/v1/servers/{legacy["id"]}', {"associatedTools": []})

    for profile in profiles:
        name = f"contextforge-{profile}"
        server = servers.get(name)
        if server is None:
            server = request("POST", "/v1/servers", {"server": {"name": name, "associatedTools": []}})
        server_id = server["id"]
        tool_ids = tool_ids_for_profile(config, gateways, tools, profile)
        request("PUT", f"/v1/servers/{server_id}", {"associatedTools": tool_ids})

        # Preserve the configured local administrator identity, narrowing every
        # client credential to its virtual server and MCP operations. The
        # management token remains confined to the setup/sync path.
        admin_token = (data_dir / "gateway-token").read_text().strip()
        claims = jwt.decode(admin_token, signing_key, algorithms=["HS256"], audience="mcpgateway-api", issuer="mcpgateway")
        claims.update({
            "jti": str(uuid.uuid4()), "iat": int(time.time()), "token_use": "api",
            "scopes": {"server_id": server_id, "permissions": CLIENT_PERMISSIONS},
        })
        token = jwt.encode(claims, signing_key, algorithm="HS256")
        atomic_write(data_dir / "profiles" / f"{profile}.json", {"server_id": server_id, "token": token})
        print(f"profile {profile}: {len(tool_ids)} tools associated")


def main():
    base_url, data_path, config_path, profiles_path = sys.argv[1:]
    data_dir = Path(data_path)
    token = (data_dir / "gateway-token").read_text().strip()

    def request(method, path, body):
        req = Request(base_url + path, data=json.dumps(body).encode(), method=method,
                      headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
        with urlopen(req, timeout=30) as response:
            return json.load(response)

    list_resources = runpy.run_path(str(Path(__file__).with_name("list-resources.py")))["list_resources"]
    with open(config_path, "rb") as stream:
        config = tomllib.load(stream)
    profiles = json.loads(Path(profiles_path).read_text())
    reconcile(data_dir, config, profiles, request,
              lambda collection: list_resources(base_url, collection, token), os.environ["JWT_SECRET_KEY"])


if __name__ == "__main__":
    try:
        main()
    except HTTPError as exc:
        sys.exit(f"profile reconciliation failed: http {exc.code}")
