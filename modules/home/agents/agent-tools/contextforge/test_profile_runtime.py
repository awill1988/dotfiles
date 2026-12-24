"""Exercise profile credentials against an isolated, pinned gateway process."""

import asyncio
from http.server import BaseHTTPRequestHandler, HTTPServer
import importlib.util
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import runpy
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport

ROOT = Path(__file__).parent


class ProfileRuntimeTest(unittest.TestCase):
    def test_gateway_enforces_discovery_invocation_and_server_scope(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            calls = []

            class Handler(BaseHTTPRequestHandler):
                def do_GET(self):
                    calls.append(self.path)
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(b'{"result":"fixture"}')

                def log_message(self, *args):
                    pass

            upstream = HTTPServer(("127.0.0.1", 0), Handler)
            thread = threading.Thread(target=upstream.serve_forever)
            thread.start()
            self.addCleanup(thread.join)
            self.addCleanup(upstream.server_close)
            self.addCleanup(upstream.shutdown)
            with socket.socket() as listener:
                listener.bind(("127.0.0.1", 0))
                port = listener.getsockname()[1]
            base_url = f"http://127.0.0.1:{port}"
            environment = {
                **os.environ, "HOME": str(root), "HOST": "127.0.0.1", "PORT": str(port),
                "DATABASE_URL": f"sqlite:///{root}/gateway.db", "LOG_LEVEL": "ERROR",
                "JWT_SECRET_KEY": "fixture-signing-key-with-at-least-32-bytes",
                "AUTH_ENCRYPTION_SECRET": "fixture-encryption-key-with-at-least-32-bytes",
                "PLATFORM_ADMIN_EMAIL": "admin@example.com", "DEFAULT_USER_EMAIL": "admin@example.com",
                "PLATFORM_ADMIN_PASSWORD": "Fixture-password-with-at-least-32-characters!",
                "DEFAULT_USER_PASSWORD": "Fixture-password-with-at-least-32-characters!",
                "ENVIRONMENT": "development", "AUTH_REQUIRED": "true", "MCP_REQUIRE_AUTH": "true",
                "MCP_CLIENT_AUTH_ENABLED": "true", "REQUIRE_TOKEN_EXPIRATION": "false",
                "SSRF_ALLOW_LOCALHOST": "true", "PLUGINS_ENABLED": "false",
                "OBSERVABILITY_ENABLED": "false", "OTEL_SDK_DISABLED": "true",
                "MCPGATEWAY_A2A_ENABLED": "false", "PROMPT_RENDER_ALLOW_INPROCESS_DEV": "true",
            }
            with (root / "gateway.log").open("w+") as log:
                bootstrap = subprocess.run([sys.executable, "-m", "mcpgateway.bootstrap_db"], env=environment,
                                           stdout=log, stderr=log, timeout=60)
                if bootstrap.returncode:
                    log.seek(0)
                    self.fail("fixture bootstrap failed: " + log.read()[-5000:])
                gateway = subprocess.Popen([sys.executable, "-m", "mcpgateway"], env=environment, stdout=log, stderr=log)
                try:
                    deadline = time.monotonic() + 45
                    while True:
                        try:
                            with urlopen(base_url + "/health", timeout=1):
                                break
                        except (URLError, TimeoutError):
                            if gateway.poll() is not None or time.monotonic() >= deadline:
                                log.seek(0)
                                self.fail("fixture gateway failed to start: " + log.read()[-5000:])
                            time.sleep(0.2)
                    admin = subprocess.check_output([sys.executable, str(ROOT / "scripts/setup-generate-token.py")],
                                                    env=environment, text=True).strip()
                    (root / "gateway-token").write_text(admin)

                    def request(method, path, body, token=admin):
                        data = json.dumps(body).encode() if body is not None else None
                        req = Request(base_url + path, data=data, method=method,
                                      headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
                        try:
                            with urlopen(req, timeout=15) as response:
                                return json.load(response)
                        except HTTPError as exc:
                            if exc.code == 422:
                                raise AssertionError(exc.read().decode()) from exc
                            raise

                    tool = request("POST", "/v1/tools", {"tool": {
                        "name": "work-read", "url": f"http://127.0.0.1:{upstream.server_port}/work",
                        "integration_type": "REST", "request_type": "GET", "inputSchema": {"type": "object"},
                    }})
                    list_resources = runpy.run_path(str(ROOT / "scripts/list-resources.py"))["list_resources"]
                    self.assertEqual(list_resources(base_url, "servers", admin), [])
                    spec = importlib.util.spec_from_file_location("profile_access", ROOT / "scripts/profile_access.py")
                    policy = importlib.util.module_from_spec(spec)
                    spec.loader.exec_module(policy)
                    # The fixture REST tool stands in for a discovered custom
                    # gateway tool; all authorization below uses real MCP paths.
                    collections = {"gateways": [{"name": "grafana", "id": "custom"}],
                                   "tools": [{**tool, "gatewayId": "custom"}], "servers": []}
                    policy.reconcile(root, {"servers": [{"name": "grafana", "profiles": ["work"]}]},
                                     ["work", "personal"], request, lambda name: collections[name], environment["JWT_SECRET_KEY"])
                    work = json.loads((root / "profiles/work.json").read_text())
                    personal = json.loads((root / "profiles/personal.json").read_text())

                    async def exercise(client_config):
                        transport = StreamableHttpTransport(
                            f'{base_url}/servers/{client_config["server_id"]}/mcp/',
                            headers={"Authorization": f'Bearer {client_config["token"]}'},
                        )
                        async with Client(transport) as client:
                            names = [entry.name for entry in await client.list_tools()]
                            if client_config == work:
                                self.assertIn(tool["name"], names)
                                await client.call_tool(tool["name"], {})
                            else:
                                self.assertNotIn(tool["name"], names)
                                with self.assertRaisesRegex(Exception, "(?i)not found|unknown tool|not available|access denied|forbidden"):
                                    await client.call_tool(tool["name"], {})

                    asyncio.run(exercise(work))
                    self.assertEqual(calls, ["/work"])
                    asyncio.run(exercise(personal))
                    self.assertEqual(calls, ["/work"])
                    for path in (f'/v1/servers/{work["server_id"]}', f'/servers/{work["server_id"]}/mcp/', "/v1/tools"):
                        with self.assertRaises(HTTPError) as failure:
                            request("GET", path, None, personal["token"])
                        self.assertEqual(failure.exception.code, 403)
                        failure.exception.close()
                finally:
                    gateway.terminate()
                    try:
                        gateway.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        gateway.kill()
                        gateway.wait()


if __name__ == "__main__":
    unittest.main()
