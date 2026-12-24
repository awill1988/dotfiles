import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

spec = importlib.util.spec_from_file_location("reconcile_mcp", Path(__file__).with_name("reconcile-claude-mcp.py"))
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class ReconcileMcpTest(unittest.TestCase):
    def test_work_migration_preserves_state_and_backup_on_repeated_activation(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / ".claude.json"
            original = {"oauthAccount": {"accountUuid": "fixture"}, "projects": {"/work": {}},
                        "mcpServers": {"grafana": {"command": "old"}, "linear": {"url": "old"},
                                       "local": {"command": "custom"}}}
            path.write_text(json.dumps(original))
            desired = {"autoUpdates": False, "mcpServers": {"contextforge": {"command": "mcpgw-wrapper"}}}
            module.reconcile(path, desired, "work")
            first = path.read_bytes()
            module.reconcile(path, desired, "work")
            self.assertEqual(path.read_bytes(), first)
            result = json.loads(first)
            self.assertEqual(set(result["mcpServers"]), {"contextforge", "local"})
            self.assertEqual(result["oauthAccount"], original["oauthAccount"])
            self.assertEqual(result["projects"], original["projects"])
            backup = path.with_name(".claude.json.pre-contextforge")
            self.assertEqual(json.loads(backup.read_text()), original)
            self.assertEqual(backup.stat().st_mode & 0o777, 0o600)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_personal_configuration_keeps_same_named_local_servers(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / ".claude.json"
            path.write_text(json.dumps({"mcpServers": {"grafana": {"command": "local"}}}))
            module.reconcile(path, {"mcpServers": {}}, "personal")
            self.assertIn("grafana", json.loads(path.read_text())["mcpServers"])
            self.assertFalse(path.with_name(".claude.json.pre-contextforge").exists())


if __name__ == "__main__":
    unittest.main()
