"""Apply Nix-declared Claude MCP registrations while preserving mutable state.

The work profile's registrations are exactly the declared set: anything added
locally is removed on activation. Other profiles keep local registrations and
only gain or override the declared ones.
"""

import json
import os
from pathlib import Path
import sys
import tempfile


RETIRED_WORK_SERVERS = {
    "atlassian", "linear", "vanta", "figma", "google-docs", "posthog",
    "sentry", "customerio", "grafana", "langfuse-staging",
    "langfuse-production", "temporal", "snowflake", "postgres",
}


def reconcile(destination, desired, profile):
    current = json.loads(destination.read_text()) if destination.exists() else {}
    servers = current.get("mcpServers") or {}
    if not isinstance(servers, dict) or not all(isinstance(server, dict) for server in servers.values()):
        raise ValueError("claude mcp servers must be named configuration objects")
    if profile == "work":
        if RETIRED_WORK_SERVERS.intersection(servers):
            backup = destination.with_name(destination.name + ".pre-contextforge")
            try:
                fd = os.open(backup, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            except FileExistsError:
                pass
            else:
                with os.fdopen(fd, "w") as stream:
                    json.dump(current, stream, indent=2)
        servers = {}
    servers.update(desired["mcpServers"])
    current.update({key: value for key, value in desired.items() if key != "mcpServers"})
    current["mcpServers"] = {
        name: {key: value for key, value in server.items() if key != "disabledTools"}
        for name, server in servers.items()
    }
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=destination.parent)
    try:
        with os.fdopen(fd, "w") as stream:
            json.dump(current, stream, indent=2)
        os.replace(temporary, destination)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


if __name__ == "__main__":
    destination, desired, profile = sys.argv[1:]
    reconcile(Path(destination), json.loads(Path(desired).read_text()), profile)
