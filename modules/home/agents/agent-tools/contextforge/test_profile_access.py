import concurrent.futures
import importlib.util
import json
import os
from pathlib import Path
import shutil
import shlex
import subprocess
import sys
import tempfile
import tomllib
import unittest

import jwt

ROOT = Path(__file__).parent


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ProfileAccessTest(unittest.TestCase):
    def test_custom_registrations_are_unique_and_work_only(self):
        config_path = os.environ.get("CONTEXTFORGE_SERVERS_CONFIG")
        if config_path is None:
            config_path = ROOT.parents[4] / "home/config/contextforge/mcp-servers.toml"
        with open(config_path, "rb") as stream:
            servers = tomllib.load(stream)["servers"]
        names = [server["name"] for server in servers]
        ports = [server["bridge"]["port"] for server in servers if "port" in server.get("bridge", {})]
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(len(ports), len(set(ports)))
        router = next(server for server in servers if server["name"] == "opnsense")
        self.assertEqual(router["profiles"], ["personal"])
        self.assertEqual(set(router["required_env"]), {"OPNSENSE_HOST", "OPNSENSE_API_KEY", "OPNSENSE_API_SECRET"})
        for name in ("grafana", "langfuse-staging", "langfuse-production", "temporal", "snowflake", "postgres"):
            server = next(server for server in servers if server["name"] == name)
            self.assertEqual(server["profiles"], ["work"])

    def test_gateway_identity_controls_discovery_and_exclusions(self):
        policy = load("profile_access")
        config = {"servers": [{"name": "grafana", "profiles": ["work"]}, {"name": "docs"}],
                  "exclude_tools": ["*-delete-*"]}
        gateways = [{"name": "grafana", "id": "work"}, {"name": "docs", "id": "shared"}]
        tools = [{"id": "custom", "name": "surprising-name", "gatewayId": "work"},
                 {"id": "shared", "name": "docs-read", "gatewayId": "shared"},
                 {"id": "delete", "name": "grafana-delete-data", "gatewayId": "work"},
                 {"id": "unknown", "name": "docs-safe", "gatewayId": "unmanaged"}]
        self.assertEqual(policy.tool_ids_for_profile(config, gateways, tools, "work"), ["custom", "shared"])
        for profile in ("personal", "yourmoodai"):
            self.assertEqual(policy.tool_ids_for_profile(config, gateways, tools, profile), ["shared"])

    def test_bridge_and_registration_filter_absent_profiles_and_preserve_arguments(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = root / "servers.toml"
            config.write_text('[[servers]]\nname="custom"\nprofiles=["work"]\ntransport="stdio"\n'
                              'command="proxy"\nargs=["https://example.com/mcp?project=staging", "~/key with spaces"]\n'
                              'bridge={port=4464}\n')
            profiles = root / "profiles.json"
            output = root / "inventory.json"
            for installed in (["personal"], ["work"]):
                profiles.write_text(json.dumps(installed))
                bridge = subprocess.check_output([sys.executable, str(ROOT / "scripts/bridge-supervisor-parse-toml.py"),
                                                  str(config), str(profiles)], text=True, env={**os.environ, "HOME": str(root)})
                subprocess.run([sys.executable, str(ROOT / "scripts/sync-parse-toml.py"), str(config), str(output), str(profiles)], check=True)
                inventory = json.loads(output.read_text())
                if installed == ["personal"]:
                    self.assertEqual(bridge, "")
                    self.assertEqual(inventory, [])
                else:
                    self.assertEqual(inventory[0]["name"], "custom")
                    command = bridge.split("\t")[3]
                    self.assertEqual(shlex.split(command), ["proxy", "https://example.com/mcp?project=staging", str(root / "key with spaces")])

    def test_reconcile_clears_legacy_view_and_issues_scoped_credentials(self):
        policy = load("profile_access")
        signing_key = "fixture-signing-key-with-at-least-32-bytes"
        collections = {"gateways": [{"name": "grafana", "id": "work"}],
                       "tools": [{"id": "custom", "name": "grafana-read", "gatewayId": "work"}],
                       "servers": [{"id": "legacy", "name": "contextforge-all"}]}
        updates = {}

        def request(method, path, body):
            if method == "POST":
                server = {"id": body["server"]["name"], "name": body["server"]["name"]}
                collections["servers"].append(server)
                return server
            updates[path] = body
            return body

        with tempfile.TemporaryDirectory() as directory:
            data_dir = Path(directory)
            # Match the existing management identity; client scopes narrow it.
            claims = {"sub": "admin@example.com", "iss": "mcpgateway", "aud": "mcpgateway-api", "teams": None}
            (data_dir / "gateway-token").write_text(jwt.encode(claims, signing_key, algorithm="HS256"))
            config = {"servers": [{"name": "grafana", "profiles": ["work"]}]}
            for _ in range(2):
                policy.reconcile(data_dir, config, ["personal", "work", "yourmoodai"],
                                 request, lambda name: collections[name], signing_key)
            self.assertEqual(len(collections["servers"]), 4)
            self.assertEqual(updates["/v1/servers/legacy"]["associatedTools"], [])
            for profile in ("personal", "work", "yourmoodai"):
                path = data_dir / "profiles" / f"{profile}.json"
                client = json.loads(path.read_text())
                token = jwt.decode(client["token"], signing_key, algorithms=["HS256"], audience="mcpgateway-api")
                self.assertEqual(token["scopes"], {"server_id": client["server_id"], "permissions": policy.CLIENT_PERMISSIONS})
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                self.assertEqual(updates[f'/v1/servers/{client["server_id"]}']["associatedTools"], ["custom"] if profile == "work" else [])

    def test_wrapper_uses_cwd_under_stale_environment_and_concurrent_sessions(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            router = root / "router"
            router.write_text('#!/bin/sh\ncase "$1" in\n--show-profile) basename "$(pwd -P)";;\n--show-client-drive-account) :;;\nesac\n')
            router.chmod(0o755)
            remote = root / "remote"
            remote.write_text('#!/bin/sh\nprintf "%s\\n%s\\n" "$1" "$MCP_AUTH"\n')
            remote.chmod(0o755)
            template = (ROOT / "scripts/client-wrapper.sh.tpl").read_text()
            for key, value in {"BASH": shutil.which("bash"), "PATH": os.environ["PATH"], "DATA_DIR": str(root),
                               "PROFILE_ROUTER": str(router), "GATEWAY_HOST": "127.0.0.1", "GATEWAY_PORT": "4444",
                               "REMOTE_BIN": str(remote)}.items():
                template = template.replace(f"@{key}@", value)
            wrapper = root / "wrapper"
            wrapper.write_text(template)
            wrapper.chmod(0o755)
            (root / "profiles").mkdir()
            for profile in ("work", "personal"):
                (root / profile).mkdir()
                (root / "profiles" / f"{profile}.json").write_text(json.dumps({"server_id": profile, "token": profile}))

            def invoke(profile):
                return subprocess.run([str(wrapper)], cwd=root / profile,
                                      env={**os.environ, "DEVELOPER_PROFILE": "work", "MCP_AUTH": "stale-admin"},
                                      capture_output=True, text=True, check=True).stdout

            with concurrent.futures.ThreadPoolExecutor() as executor:
                outputs = list(executor.map(invoke, ["work", "personal"] * 3))
            for profile, output in zip(["work", "personal"] * 3, outputs):
                self.assertEqual(output.splitlines(), [f"http://127.0.0.1:4444/servers/{profile}/mcp/", f"Bearer {profile}"])
            (root / "profiles/personal.json").unlink()
            failed = subprocess.run([str(wrapper)], cwd=root / "personal", capture_output=True, text=True)
            self.assertNotEqual(failed.returncode, 0)
            self.assertNotIn("stale-admin", failed.stdout)


class HeadersProxyTest(unittest.IsolatedAsyncioTestCase):
    async def test_headers_are_refreshed_and_failures_do_not_expose_secrets(self):
        proxy = load("headers_proxy")
        import httpx2
        with tempfile.TemporaryDirectory() as directory:
            header_file = Path(directory) / "headers.json"
            auth = proxy.HeadersHelperAuth([sys.executable, "-c", "import pathlib,sys; print(pathlib.Path(sys.argv[1]).read_text())", str(header_file)])
            for value in ("first-cookie", "rotated-cookie"):
                header_file.write_text(json.dumps({"Cookie": value, "Authorization": "Basic fixture"}))
                request = httpx2.Request("POST", "https://example.com/mcp")
                flow = auth.async_auth_flow(request)
                updated = await anext(flow)
                self.assertEqual(updated.headers["Cookie"], value)
                await flow.aclose()
            failing = proxy.HeadersHelperAuth([sys.executable, "-c", "import sys; print('secret', file=sys.stderr); sys.exit(1)"])
            with self.assertRaisesRegex(RuntimeError, "headers helper failed") as failure:
                await anext(failing.async_auth_flow(httpx2.Request("POST", "https://example.com/mcp")))
            self.assertNotIn("secret", str(failure.exception))


if __name__ == "__main__":
    unittest.main()
