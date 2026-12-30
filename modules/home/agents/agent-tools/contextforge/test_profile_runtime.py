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
                def do_POST(self):
                    message = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                    if "id" not in message:
                        self.send_response(202)
                        self.end_headers()
                        return
                    result = {
                        "initialize": {"protocolVersion": message.get("params", {}).get("protocolVersion"),
                                       "capabilities": {"tools": {}}, "serverInfo": {"name": "sample", "version": "1"}},
                        "tools/list": {"tools": [{"name": "sample-read", "inputSchema": {"type": "object"}}]},
                    }.get(message["method"], {})
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(json.dumps({"jsonrpc": "2.0", "id": message["id"], "result": result}).encode())

                def do_GET(self):
                    if self.path == "/mcp":
                        self.send_response(405)
                        self.end_headers()
                        return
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
                    sys.path.insert(0, str(ROOT / "scripts"))
                    self.addCleanup(sys.path.pop, 0)
                    from gateway_sync import adjust, endpoint_identity, tag_name

                    entry = {"name": "sample", "transport": "stdio", "gateway_transport": "STREAMABLEHTTP",
                             "bridge_url": f"http://127.0.0.1:{upstream.server_port}/mcp",
                             "missing_env": [], "missing_headers": [], "passthrough_headers": []}

                    def sample_gateway():
                        return next(g for g in list_resources(base_url, "gateways", admin) if g["name"] == "sample")

                    def sample_tools():
                        return [t for t in list_resources(base_url, "tools", admin) if t.get("gatewayId") == original_id]

                    adjust(request, entry, None, {}, "sync")
                    original_id = sample_gateway()["id"]
                    local = entry["bridge_url"].replace("127.0.0.1", "localhost")
                    self.assertEqual(endpoint_identity(local), endpoint_identity(entry["bridge_url"]))
                    self.assertNotEqual(endpoint_identity(local), endpoint_identity(local + "/different"))
                    self.assertTrue(sample_tools())
                    entry["missing_env"] = ["SAMPLE_KEY"]
                    adjust(request, entry, sample_gateway(), {}, "sync")
                    disabled = sample_gateway()
                    self.assertFalse(disabled["enabled"])
                    self.assertIn("missing-config", [tag_name(t) for t in disabled["tags"]])
                    self.assertEqual(sample_tools(), [])
                    entry["missing_env"] = []
                    adjust(request, entry, disabled, {}, "sync")
                    self.assertEqual(sample_gateway()["id"], original_id)
                    self.assertTrue(sample_gateway()["enabled"])
                    self.assertTrue(sample_tools())
                    adjust(request, entry, sample_gateway(), {}, "disable")
                    adjust(request, entry, sample_gateway(), {}, "sync")
                    self.assertFalse(sample_gateway()["enabled"])
                finally:
                    gateway.terminate()
                    try:
                        gateway.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        gateway.kill()
                        gateway.wait()


class RegistrationFailureTest(unittest.TestCase):
    def setUp(self):
        sys.path.insert(0, str(ROOT / "scripts"))
        self.addCleanup(sys.path.pop, 0)

    def test_registration_failure_names_the_bridge_cause(self):
        from gateway_sync import registration_failure

        class Reply:
            def __init__(self, text):
                self.text = text

            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

            def read(self):
                return self.text.encode()

        fault = {"jsonrpc": "2.0", "id": 1,
                 "error": {"code": 0, "message": "headers helper failed;\n authenticate with ava-mcp"}}
        healthy = {"jsonrpc": "2.0", "id": 1, "result": {"capabilities": {}}}
        bridged = {"name": "sample", "bridge_url": "http://127.0.0.1:4464/mcp"}

        def rejected():
            return HTTPError("http://localhost:4444/v1/gateways", 502, "bad gateway", {}, None)

        def answering(text):
            return lambda request, timeout: Reply(text)

        def refusing(request, timeout):
            raise URLError(ConnectionRefusedError())

        def failing(request, timeout):
            raise HTTPError(request.full_url, 500, "internal server error", {}, None)

        def unreachable(request, timeout):
            self.fail("a server without a bridge must not be probed")

        cases = [
            (bridged, answering(json.dumps(fault)), "http 502; headers helper failed; authenticate with ava-mcp"),
            (bridged, answering("event: message\ndata: " + json.dumps(fault) + "\n\n"),
             "http 502; headers helper failed; authenticate with ava-mcp"),
            (bridged, answering(json.dumps(healthy)), "http 502"),
            (bridged, refusing, "http 502; bridge not listening"),
            (bridged, failing, "http 502; bridge answered http 500; see the bridge log"),
            ({"name": "remote", "bridge_url": None}, unreachable, "http 502"),
        ]
        for server, open_url, expected in cases:
            with self.subTest(expected=expected):
                error = rejected()
                self.addCleanup(error.close)
                self.assertEqual(registration_failure(error, server, open_url), expected)
        self.assertEqual(registration_failure(TimeoutError(), {"name": "remote"}, unreachable), "TimeoutError")


if __name__ == "__main__":
    unittest.main()
