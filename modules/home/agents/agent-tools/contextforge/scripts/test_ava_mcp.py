#!/usr/bin/env python3
"""Unit tests for ava_mcp.py (no browser or network calls)."""

from __future__ import annotations

import base64
import io
import json
import os
import sqlite3
import struct
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
import ava_mcp  # noqa: E402


def encode_mozlz4_literals(payload: bytes) -> bytes:
    """Encode raw bytes as a valid single-literal-run mozLz40 stream."""
    n = len(payload)
    out = bytearray(b"mozLz40\x00")
    out.extend(struct.pack("<I", n))
    if n == 0:
        return bytes(out)
    if n < 15:
        out.append(n << 4)
    else:
        out.append(15 << 4)
        rem = n - 15
        while rem >= 255:
            out.append(255)
            rem -= 255
        out.append(rem)
    out.extend(payload)
    return bytes(out)


def create_cookies_db(
    db_path: Path,
    rows: list[tuple[str, str, str, str, int]],
) -> None:
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute(
            "CREATE TABLE moz_cookies ("
            "id INTEGER PRIMARY KEY, name TEXT, value TEXT, host TEXT, path TEXT, expiry INTEGER"
            ")"
        )
        conn.executemany(
            "INSERT INTO moz_cookies (name, value, host, path, expiry) VALUES (?, ?, ?, ?, ?)",
            rows,
        )
        conn.commit()
    finally:
        conn.close()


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

    def test_write_private_atomic_and_permissions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "nested" / "session-cookie"
            ava_mcp.write_private(dest, "IDCSessionToken=first")
            self.assertEqual(ava_mcp.read_first_line(dest), "IDCSessionToken=first")
            self.assertEqual(dest.stat().st_mode & 0o777, 0o600)

            ava_mcp.write_private(dest, "IDCSessionToken=second")
            self.assertEqual(ava_mcp.read_first_line(dest), "IDCSessionToken=second")
            leftovers = [p for p in dest.parent.iterdir() if p.name != "session-cookie"]
            self.assertEqual(leftovers, [])

    def test_read_mozlz4_literals_and_matches(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            large_json = json.dumps({"cookies": [{"name": "IDCSessionToken", "value": "x" * 600}]}).encode("utf-8")
            p = Path(tmp) / "recovery.jsonlz4"
            p.write_bytes(encode_mozlz4_literals(large_json))
            self.assertEqual(ava_mcp.read_mozlz4(p), large_json)

            # Construct stream with back-reference match: 4 literal bytes "ABCD" + match offset=4, len=8 -> "ABCDABCDABCD"
            match_stream = bytearray(b"mozLz40\x00")
            match_stream.extend(struct.pack("<I", 12))
            match_stream.append((4 << 4) | 4)  # lit_len=4, match_len=4+4=8
            match_stream.extend(b"ABCD")
            match_stream.extend(struct.pack("<H", 4))  # offset=4
            p_match = Path(tmp) / "match.jsonlz4"
            p_match.write_bytes(bytes(match_stream))
            self.assertEqual(ava_mcp.read_mozlz4(p_match), b"ABCDABCDABCD")

            p_bad = Path(tmp) / "bad.jsonlz4"
            p_bad.write_bytes(b"notmozlz4")
            with self.assertRaises(ValueError):
                ava_mcp.read_mozlz4(p_bad)

    def test_read_firefox_profile_cookies_combines_sqlite_and_sessionstore(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            prof = Path(tmp)
            now = int(time.time())
            future_ms = (now + 3600) * 1000
            expired_sec = now - 60

            create_cookies_db(
                prof / "cookies.sqlite",
                [
                    ("langfuse_tok", "lf1", "staff.arrofinance.io", "/ops/langfuse", future_ms),
                    ("expired_tok", "old", "staff.arrofinance.io", "/", expired_sec),
                    ("persist_root", "pr1", ".staff.arrofinance.io", "/", future_ms),
                    ("other_host", "no", "arrofinance.com", "/", future_ms),
                ],
            )
            ss_dir = prof / "sessionstore-backups"
            ss_dir.mkdir()
            recovery_payload = json.dumps(
                {
                    "cookies": [
                        {
                            "host": "staff.arrofinance.io",
                            "name": "IDCSessionToken",
                            "value": "ava_live_tok",
                            "path": "/",
                        }
                    ]
                }
            ).encode("utf-8")
            (ss_dir / "recovery.jsonlz4").write_bytes(encode_mozlz4_literals(recovery_payload))

            grafana_cookie = ava_mcp.read_firefox_profile_cookies(
                prof, "staff.arrofinance.io", "/ops/grafana/api/health"
            )
            self.assertEqual(grafana_cookie, "persist_root=pr1; IDCSessionToken=ava_live_tok")

            langfuse_cookie = ava_mcp.read_firefox_profile_cookies(
                prof, "staff.arrofinance.io", "/ops/langfuse/api/public/health"
            )
            self.assertEqual(
                langfuse_cookie,
                "langfuse_tok=lf1; persist_root=pr1; IDCSessionToken=ava_live_tok",
            )

    def test_find_firefox_profile_selects_arrofinance_profile_group(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ff_root = Path(tmp)
            profiles_dir = ff_root / "Profiles"
            pg_dir = ff_root / "Profile Groups"
            profiles_dir.mkdir()
            pg_dir.mkdir()

            orig = profiles_dir / "aa63cg5h.default-release"
            mood = profiles_dir / "Sdg8EVSa.Profile 1"
            arro = profiles_dir / "J13wEEPk.Profile 2"
            for d in (orig, mood, arro):
                d.mkdir()

            # Personal profile happens to have a marketing cookie on .arrofinance.com
            (orig / "signedInUser.json").write_text(
                json.dumps({"accountData": {"email": "personal@example.org"}}), encoding="utf-8"
            )
            create_cookies_db(
                orig / "cookies.sqlite",
                [("_ga", "1", ".arrofinance.com", "/", int(time.time() + 3600) * 1000)],
            )

            # Arro Finance profile has @arrofinance.com FxA and Profile Group metadata
            (arro / "signedInUser.json").write_text(
                json.dumps({"accountData": {"email": "adam@arrofinance.com"}}), encoding="utf-8"
            )

            (ff_root / "profiles.ini").write_text(
                "[Profile0]\n"
                "Name=default-release\n"
                "IsRelative=1\n"
                "Path=Profiles/J13wEEPk.Profile 2\n"
                "StoreID=1f189c5d\n",
                encoding="utf-8",
            )

            pg_conn = sqlite3.connect(str(pg_dir / "1f189c5d.sqlite"))
            try:
                pg_conn.execute("CREATE TABLE Profiles (id INTEGER PRIMARY KEY, path TEXT, name TEXT)")
                pg_conn.executemany(
                    "INSERT INTO Profiles (id, path, name) VALUES (?, ?, ?)",
                    [
                        (1, "Profiles/aa63cg5h.default-release", "Original profile"),
                        (2, "Profiles/Sdg8EVSa.Profile 1", "Your Mood, Inc."),
                        (3, "Profiles/J13wEEPk.Profile 2", "Arro Finance, Inc."),
                    ],
                )
                pg_conn.commit()
            finally:
                pg_conn.close()

            matched_explicit = ava_mcp.find_firefox_profile(
                "staff.arrofinance.io", hint="arrofinance.com", roots=[ff_root]
            )
            self.assertIsNotNone(matched_explicit)
            assert matched_explicit is not None
            self.assertEqual(matched_explicit.path, arro.resolve())
            self.assertEqual(matched_explicit.display_name, "Arro Finance, Inc.")
            self.assertEqual(matched_explicit.fxa_email, "adam@arrofinance.com")

            matched_auto = ava_mcp.find_firefox_profile("staff.arrofinance.io", hint=None, roots=[ff_root])
            self.assertIsNotNone(matched_auto)
            assert matched_auto is not None
            self.assertEqual(matched_auto.path, arro.resolve())

            # Without the Arro profile, incidental marketing cookie on personal profile must NOT match
            matched_unrelated = ava_mcp.find_firefox_profile(
                "staff.arrofinance.io", hint="arrofinance.com", roots=[]
            )
            self.assertIsNone(matched_unrelated)

            import shutil as _shutil

            _shutil.rmtree(arro)
            pg_conn = sqlite3.connect(str(pg_dir / "1f189c5d.sqlite"))
            try:
                pg_conn.execute("DELETE FROM Profiles WHERE id = 3")
                pg_conn.commit()
            finally:
                pg_conn.close()
            self.assertIsNone(
                ava_mcp.find_firefox_profile("staff.arrofinance.io", hint="arrofinance.com", roots=[ff_root])
            )

    def test_find_browser_prefers_official_firefox_on_darwin(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("AVA_MCP_BROWSER", None)
            os.environ.pop("ARRO_OBSERVABILITY_BROWSER", None)
            with mock.patch.object(sys, "platform", "darwin"), mock.patch.object(
                ava_mcp, "mac_default_bundle", return_value="com.google.chrome"
            ), mock.patch.object(
                ava_mcp,
                "mac_app_binary",
                side_effect=lambda b: "/Applications/Firefox.app/Contents/MacOS/firefox"
                if b == "org.mozilla.firefox"
                else "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            ):
                browser, note = ava_mcp.find_browser()
        self.assertEqual(browser, ("firefox", "/Applications/Firefox.app/Contents/MacOS/firefox", "Firefox"))
        self.assertEqual(note, "official Firefox")

    def test_sessionstore_allows_cookies_respects_privacy_level(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            prof = Path(tmp)
            self.assertTrue(ava_mcp.sessionstore_allows_cookies(prof, "https"))
            (prof / "prefs.js").write_text('user_pref("browser.sessionstore.privacy_level", 1);\n', encoding="utf-8")
            self.assertFalse(ava_mcp.sessionstore_allows_cookies(prof, "https"))
            self.assertTrue(ava_mcp.sessionstore_allows_cookies(prof, "http"))
            (prof / "user.js").write_text('user_pref("browser.sessionstore.privacy_level", 0);\n', encoding="utf-8")
            self.assertTrue(ava_mcp.sessionstore_allows_cookies(prof, "https"))

    def test_ensure_session_passive_harvest_skips_detached_login(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp) / "state"
            state.mkdir()
            with mock.patch.object(ava_mcp, "harvest_firefox_cookie", return_value="IDCSessionToken=harvested"), mock.patch.object(
                ava_mcp, "spawn_detached_login"
            ) as mock_spawn:
                cookie = ava_mcp.ensure_session(
                    state,
                    "https://staff.arrofinance.io",
                    "/ops/grafana/api/health",
                    wait_secs=5,
                    firefox_profile="arrofinance.com",
                )
            self.assertEqual(cookie, "IDCSessionToken=harvested")
            self.assertEqual(ava_mcp.read_first_line(state / "session-cookie"), "IDCSessionToken=harvested")
            mock_spawn.assert_not_called()

    def test_firefox_profile_sign_in_opens_new_tab_and_captures_flushed_cookie(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            prof_dir = Path(tmp) / "J13wEEPk.Profile 2"
            ss_dir = prof_dir / "sessionstore-backups"
            ss_dir.mkdir(parents=True)
            profile = ava_mcp.FirefoxProfile(
                path=prof_dir,
                display_name="Arro Finance, Inc.",
                fxa_email="adam@arrofinance.com",
                running=True,
            )

            # Seed an expired session cookie first
            (ss_dir / "recovery.jsonlz4").write_bytes(
                encode_mozlz4_literals(
                    json.dumps(
                        {
                            "cookies": [
                                {"host": "staff.arrofinance.io", "name": "IDCSessionToken", "value": "stale", "path": "/"}
                            ]
                        }
                    ).encode("utf-8")
                )
            )

            popen_calls = []

            def fake_popen(cmd, **kwargs):
                popen_calls.append((cmd, kwargs))
                # Simulate Firefox flushing a fresh IDCSessionToken after OAuth tab completes
                (ss_dir / "recovery.jsonlz4").write_bytes(
                    encode_mozlz4_literals(
                        json.dumps(
                            {
                                "cookies": [
                                    {
                                        "host": "staff.arrofinance.io",
                                        "name": "IDCSessionToken",
                                        "value": "fresh_tok",
                                        "path": "/",
                                    }
                                ]
                            }
                        ).encode("utf-8")
                    )
                )
                return mock.MagicMock()

            def fake_status(cookie: str, url: str, timeout: float = 5.0) -> int:
                return 200 if cookie == "IDCSessionToken=fresh_tok" else 303

            with mock.patch.object(ava_mcp.subprocess, "Popen", side_effect=fake_popen), mock.patch.object(
                ava_mcp, "session_status", side_effect=fake_status
            ), mock.patch.object(ava_mcp.time, "sleep"):
                cookie = ava_mcp.firefox_profile_sign_in(
                    "/Applications/Firefox.app/Contents/MacOS/firefox",
                    profile,
                    "staff.arrofinance.io",
                    "/ops/grafana/api/health",
                    "https://staff.arrofinance.io/ops/grafana/api/health",
                    timeout_secs=10,
                )

            self.assertEqual(cookie, "IDCSessionToken=fresh_tok")
            self.assertEqual(len(popen_calls), 1)
            self.assertEqual(
                popen_calls[0][0],
                [
                    "/Applications/Firefox.app/Contents/MacOS/firefox",
                    "--profile",
                    str(prof_dir),
                    "--new-tab",
                    "https://staff.arrofinance.io/ops/grafana/api/health",
                ],
            )
            self.assertTrue(popen_calls[0][1].get("start_new_session"))

    def test_spawn_detached_login_uses_popen_not_fork(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            captured = {}

            def fake_popen(cmd, **kwargs):
                captured["cmd"] = cmd
                captured["kwargs"] = kwargs
                return mock.MagicMock()

            with mock.patch.object(
                ava_mcp, "find_browser", return_value=(("firefox", "/usr/bin/firefox", "firefox"), "official Firefox")
            ), mock.patch.object(ava_mcp.subprocess, "Popen", side_effect=fake_popen), mock.patch.object(
                os, "fork", side_effect=AssertionError("os.fork must not be called")
            ):
                ok = ava_mcp.spawn_detached_login(
                    home,
                    "https://staff.arrofinance.io",
                    "/ops/grafana/api/health",
                    timeout=120,
                    force=True,
                    firefox_profile="arrofinance.com",
                )

            self.assertTrue(ok)
            self.assertIn("login", captured["cmd"])
            self.assertIn("--inherited-lock-fd", captured["cmd"])
            self.assertIn("--firefox-profile", captured["cmd"])
            self.assertIn("arrofinance.com", captured["cmd"])
            self.assertTrue(captured["kwargs"].get("start_new_session"))
            self.assertEqual(len(captured["kwargs"].get("pass_fds", ())), 1)

    def test_headers_with_basic_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            basic_path = Path(tmp) / "langfuse-staging.basic"
            encoded = base64.b64encode(b"pk-lf-test:sk-lf-test").decode("ascii")
            basic_path.write_text(encoded + "\n", encoding="utf-8")

            stdout = io.StringIO()
            with mock.patch.object(ava_mcp, "ensure_session", return_value="IDCSessionToken=xyz") as mock_ensure, mock.patch.object(
                sys, "stdout", stdout
            ):
                rc = ava_mcp.main(
                    [
                        "--state-dir",
                        tmp,
                        "headers",
                        "--perimeter",
                        "https://staff.arrofinance.io",
                        "--firefox-profile",
                        "arrofinance.com",
                        "--basic-file",
                        str(basic_path),
                    ]
                )
            self.assertEqual(rc, 0)
            mock_ensure.assert_called_once()
            self.assertEqual(mock_ensure.call_args.kwargs.get("firefox_profile"), "arrofinance.com")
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
            ) as mock_ensure, mock.patch.object(os, "execvp", side_effect=fake_execvp):
                ava_mcp.main(
                    [
                        "--state-dir",
                        tmp,
                        "exec",
                        "--firefox-profile",
                        "arrofinance.com",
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
            mock_ensure.assert_called_once()
            self.assertEqual(mock_ensure.call_args.kwargs.get("firefox_profile"), "arrofinance.com")
            self.assertEqual(captured["file"], "uvx")
            self.assertEqual(captured["argv"], ["uvx", "mcp-grafana@2.2.0"])
            self.assertEqual(json.loads(captured["cookie_env"]), {"Cookie": "IDCSessionToken=exec123"})
            self.assertFalse(captured["token_present"])


if __name__ == "__main__":
    unittest.main()
