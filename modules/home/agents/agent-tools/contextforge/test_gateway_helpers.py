import importlib.util
import io
import json
import os
from pathlib import Path
import tempfile
import subprocess
import sys
import unittest
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlparse


def load_script(name):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).parent / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def parse_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        values[key.strip()] = val.strip()
    return values


class GatewayHelpersTest(unittest.TestCase):
    def test_cursor_pages_preserve_every_tool_and_authentication(self):
        requests = []
        pages = iter([
            {"tools": [{"id": str(i)} for i in range(100)], "nextCursor": "cursor+/="},
            {"tools": [{"id": "100"}], "nextCursor": None},
        ])

        def open_url(request, timeout):
            requests.append(request)
            return io.StringIO(json.dumps(next(pages)))

        result = load_script("list-resources").list_resources("http://localhost:4444", "tools", "test-token", open_url)
        self.assertEqual(len(result), 101)
        self.assertEqual(result[-1], {"id": "100"})
        self.assertEqual(parse_qs(urlparse(requests[1].full_url).query)["cursor"], ["cursor+/="])
        for request in requests:
            self.assertEqual(request.get_header("Authorization"), "Bearer test-token")

    def test_repeated_cursor_fails_instead_of_returning_partial_inventory(self):
        def open_url(request, timeout):
            return io.StringIO(json.dumps({"tools": [], "nextCursor": "same"}))

        with self.assertRaisesRegex(RuntimeError, "repeated"):
            load_script("list-resources").list_resources("http://localhost:4444", "tools", "test-token", open_url)

    def test_failed_page_does_not_become_empty_inventory(self):
        def open_url(request, timeout):
            raise HTTPError(request.full_url, 401, "unauthorized", {}, None)

        with self.assertRaises(HTTPError) as failure:
            load_script("list-resources").list_resources("http://localhost:4444", "tools", "test-token", open_url)
        failure.exception.close()

    def test_empty_header_credentials_are_missing(self):
        script = Path(__file__).parent / "scripts" / "sync-parse-toml.py"
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / "servers.toml"
            output = Path(directory) / "servers.json"
            config.write_text('[[servers]]\nname="fixture"\nurl="https://example.com/mcp"\nheaders={Authorization="Bearer $TEST_TOKEN"}\n')
            for environment in ({}, {"TEST_TOKEN": ""}, {"TEST_TOKEN": "   "}):
                subprocess.run([sys.executable, str(script), str(config), str(output)], env=environment, check=True)
                self.assertEqual(json.loads(output.read_text())[0]["missing_headers"], ["TEST_TOKEN"])

    def test_private_server_settings_never_enter_inventory_or_supervisor_arguments(self):
        scripts = Path(__file__).parent / "scripts"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config, output = root / "servers.toml", root / "inventory.json"
            config.write_text('[[servers]]\nname="sample"\ntransport="stdio"\ncommand="python3"\n'
                              'args=["-c", "import os; print(len(os.environ[\'TEST_TOKEN\']))"]\n'
                              'required_env=["TEST_TOKEN"]\nbridge={port=4567}\n'
                              '[[servers]]\nname="other"\ntransport="http"\n'
                              'headers={ Authorization="Bearer $OTHER_TOKEN" }\n')
            profiles = root / "profiles.json"
            profiles.write_text('["personal"]')
            environment = {"PATH": os.environ["PATH"], "OTHER_TOKEN": "private-header"}
            bridge = [sys.executable, str(scripts / "bridge-supervisor-parse-toml.py"), str(config), str(profiles)]
            settings = root / "servers" / "sample.env"
            settings.parent.mkdir()
            inventory = [sys.executable, str(scripts / "sync-parse-toml.py"), str(config), str(output)]
            for value, mode in ((None, 0o600), ("", 0o600), ("    ", 0o600), ("private-value", 0o644),
                                ("private-value", 0o600)):
                if value is not None:
                    settings.write_text(f"TEST_TOKEN={value}\n")
                    settings.chmod(mode)
                subprocess.run(inventory, env=environment, check=True)
                expected = [] if value == "private-value" and mode == 0o600 else ["TEST_TOKEN"]
                self.assertEqual(json.loads(output.read_text())[1]["missing_env"], expected)
                revisions = subprocess.check_output(bridge + ["revisions"], text=True, env=environment)
                self.assertEqual("missing" in revisions, bool(expected))
                arguments = subprocess.check_output(bridge, text=True, env=environment)
                for secret in ("private-header", "private-value"):
                    self.assertNotIn(secret, output.read_text() + arguments + revisions)
            import shlex
            launch = shlex.split(arguments.split("\t")[3])
            self.assertEqual(subprocess.check_output(launch, text=True, env=environment).strip(), "13")
            settings.write_text("TEST_TOKEN=\n")
            self.assertNotEqual(subprocess.run(launch, env=environment).returncode, 0)

    def test_secret_initialization_preserves_identity_and_permissions(self):
        initialize = load_script("init-secrets").initialize
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "secrets.env"
            initialize(path)
            initial = path.read_bytes()
            initialize(path)
            self.assertEqual(path.read_bytes(), initial)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            values = [line.split("=", 1)[1] for line in initial.decode().splitlines()]
            self.assertEqual(len(set(values)), 5)
            self.assertTrue(all(len(value) >= 64 for value in values))

    def test_client_wrapper_template_disables_proxy_telemetry(self):
        wrapper = (Path(__file__).parent / "scripts" / "client-wrapper.sh.tpl").read_text(encoding="utf-8")
        for expected in (
            "export DO_NOT_TRACK=1",
            "export OTEL_SDK_DISABLED=true",
            "export FASTMCP_ENABLE_TELEMETRY=false",
        ):
            self.assertIn(expected, wrapper)

    def test_bridge_supervisor_parses_native_streamable_http_and_avoids_empty_json_probes(self):
        script = Path(__file__).parent / "scripts" / "bridge-supervisor-parse-toml.py"
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / "servers.toml"
            config.write_text(
                '[[servers]]\nname="translated"\ntransport="stdio"\ncommand="drawio-mcp"\nbridge={port=4457}\n'
                '[[servers]]\nname="native-srv"\ntransport="stdio"\ncommand="mcp-grafana"\nargs=["-transport","streamable-http"]\nbridge={port=4459,native=true}\n',
                encoding="utf-8",
            )
            out = subprocess.run([sys.executable, str(script), str(config)], capture_output=True, text=True, check=True).stdout.splitlines()
        self.assertEqual(out[0].split("\t"), ["translated", "4457", "false", "drawio-mcp", ""])
        self.assertEqual(out[1].split("\t"), ["native-srv", "4459", "true", "mcp-grafana -transport streamable-http", ""])

        for tpl in ("bridge-supervisor.sh.tpl", "sync.sh.tpl", "setup.sh.tpl"):
            text = (Path(__file__).parent / "scripts" / tpl).read_text(encoding="utf-8")
            self.assertNotIn("-d '{}'", text, f"{tpl} must use valid JSON-RPC 2.0 ping probes instead of '{{}}'")

    def test_rendered_gateway_env_enforces_meta_limits_and_privacy(self):
        env_path = os.environ.get("CONTEXTFORGE_GATEWAY_ENV")
        if not env_path:
            self.skipTest("CONTEXTFORGE_GATEWAY_ENV not provided outside Nix check")
        env_map = parse_env_file(Path(env_path))
        self.assertGreaterEqual(int(env_map["META_MAX_DEPTH"]), 8)
        self.assertGreaterEqual(int(env_map["META_MAX_KEYS"]), 64)
        self.assertGreaterEqual(int(env_map["META_MAX_BYTES"]), 16384)
        self.assertEqual(env_map["OBSERVABILITY_ENABLED"], "false")
        self.assertEqual(env_map["OTEL_ENABLE_OBSERVABILITY"], "false")
        self.assertEqual(env_map["OTEL_SDK_DISABLED"], "true")
        self.assertEqual(env_map["CPEX_CONTROL_TELEMETRY_ENABLED"], "false")
        self.assertEqual(env_map["CPEX_CONTROL_TELEMETRY_DB_ENABLED"], "false")
        self.assertEqual(env_map["DO_NOT_TRACK"], "1")
        self.assertEqual(env_map["MCPGATEWAY_A2A_ENABLED"], "false")
        # Caller protocol metadata reaches upstream servers unchanged, so the
        # gateway must not accept a newer version than it negotiates upstream.
        if env_map["MCP_CLIENT_CONNECT_MODE"] == "legacy":
            self.assertEqual(env_map["MCP_INBOUND_PROTOCOL_MODE"], "legacy")
        if os.environ.get("CONTEXTFORGE_IS_DARWIN") == "1":
            self.assertEqual(env_map.get("PROMPT_RENDER_ALLOW_INPROCESS_DEV"), "true")


if __name__ == "__main__":
    unittest.main()
