#!/usr/bin/env python3
"""Unit tests for ava_mcp.py (no browser or network calls)."""

from __future__ import annotations

import base64
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
import ava_mcp  # noqa: E402


class TestAvaMcp(unittest.TestCase):
    def test_probe_url_normalization(self) -> None:
        self.assertEqual(
            ava_mcp.probe_url("https://staff.arrofinance.io/", "/ops/grafana/api/health"),
            "https://staff.arrofinance.io/ops/grafana/api/health",
        )
        self.assertEqual(
            ava_mcp.probe_url("https://staff.arrofinance.io", "ops/langfuse/api/public/health"),
            "https://staff.arrofinance.io/ops/langfuse/api/public/health",
        )

    def test_perimeter_cookie_filters_host(self) -> None:
        cookies = [
            {"name": "IDCSessionToken", "value": "tok123", "domain": ".staff.arrofinance.io"},
            {"name": "other", "value": "nope", "domain": "example.com"},
        ]
        self.assertEqual(
            ava_mcp.perimeter_cookie(cookies, "staff.arrofinance.io"),
            "IDCSessionToken=tok123",
        )

    def test_format_cookie_env_value(self) -> None:
        self.assertEqual(
            json.loads(ava_mcp.format_cookie_env_value("IDCSessionToken=abc", "json-header")),
            {"Cookie": "IDCSessionToken=abc"},
        )
        self.assertEqual(
            ava_mcp.format_cookie_env_value("IDCSessionToken=abc", "raw"),
            "IDCSessionToken=abc",
        )

    def test_headers_with_basic_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            basic_path = Path(tmp) / "langfuse-staging.basic"
            encoded = base64.b64encode(b"pk-lf-test:sk-lf-test").decode("ascii")
            basic_path.write_text(encoded + "\n", encoding="utf-8")

            stdout = io.StringIO()
            with mock.patch.object(ava_mcp, "ensure_session", return_value="IDCSessionToken=xyz"), mock.patch.object(
                sys, "stdout", stdout
            ):
                rc = ava_mcp.main(
                    [
                        "--state-dir",
                        tmp,
                        "headers",
                        "--perimeter",
                        "https://staff.arrofinance.io",
                        "--basic-file",
                        str(basic_path),
                    ]
                )
            self.assertEqual(rc, 0)
            payload = json.loads(stdout.getvalue())
            self.assertEqual(
                payload,
                {
                    "Cookie": "IDCSessionToken=xyz",
                    "Authorization": f"Basic {encoded}",
                },
            )

    def test_exec_injects_and_unsets_env(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            captured = {}

            def fake_execvp(file: str, argv: list[str]) -> None:
                captured["file"] = file
                captured["argv"] = argv
                captured["cookie_env"] = os.environ.get("GRAFANA_EXTRA_HEADERS")
                captured["token_present"] = "GRAFANA_SERVICE_ACCOUNT_TOKEN" in os.environ

            with mock.patch.dict(os.environ, {"GRAFANA_SERVICE_ACCOUNT_TOKEN": "stale"}, clear=False), mock.patch.object(
                ava_mcp, "ensure_session", return_value="IDCSessionToken=exec123"
            ), mock.patch.object(os, "execvp", side_effect=fake_execvp):
                ava_mcp.main(
                    [
                        "--state-dir",
                        tmp,
                        "exec",
                        "--cookie-env",
                        "GRAFANA_EXTRA_HEADERS",
                        "--cookie-format",
                        "json-header",
                        "--unset-env",
                        "GRAFANA_SERVICE_ACCOUNT_TOKEN",
                        "--",
                        "uvx",
                        "mcp-grafana@2.2.0",
                    ]
                )
            self.assertEqual(captured["file"], "uvx")
            self.assertEqual(captured["argv"], ["uvx", "mcp-grafana@2.2.0"])
            self.assertEqual(json.loads(captured["cookie_env"]), {"Cookie": "IDCSessionToken=exec123"})
            self.assertFalse(captured["token_present"])


if __name__ == "__main__":
    unittest.main()
