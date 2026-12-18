#!/usr/bin/env python3
"""Unified AWS Verified Access (AVA) OAuth cookie manager and MCP launcher.

Manages browser-captured AWS Verified Access session cookies (IDCSessionToken)
and injects them into any HTTP MCP server (via `headers` as a Claude Code
`headersHelper`) or stdio MCP server (via `exec` with env injection).

Python 3.9+ standard library only (macOS and Linux).
"""

from __future__ import annotations

import argparse
import base64
import fcntl
import getpass
import json
import os
import plistlib
import shutil
import signal
import socket
import struct
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import List, Optional, Tuple

DEFAULT_PERIMETER = "https://staff.arrofinance.io"
DEFAULT_PROBE_PATH = "/ops/grafana/api/health"
DEFAULT_LANGFUSE_PROJECTS_PATH = "/ops/langfuse/api/public/projects"
PROJECTS = ("staging", "production")

FIREFOX, CHROMIUM = "firefox", "chromium"

MAC_BUNDLES = {
    "org.mozilla.firefox": FIREFOX,
    "org.mozilla.firefoxdeveloperedition": FIREFOX,
    "org.mozilla.nightly": FIREFOX,
    "com.google.chrome": CHROMIUM,
    "com.google.chrome.beta": CHROMIUM,
    "org.chromium.chromium": CHROMIUM,
    "com.microsoft.edgemac": CHROMIUM,
    "com.brave.browser": CHROMIUM,
    "company.thebrowser.browser": CHROMIUM,
    "com.vivaldi.vivaldi": CHROMIUM,
    "com.operasoftware.opera": CHROMIUM,
}
LINUX_DESKTOPS = (
    ("firefox", FIREFOX, ("firefox",)),
    ("google-chrome", CHROMIUM, ("google-chrome", "google-chrome-stable")),
    ("chromium", CHROMIUM, ("chromium", "chromium-browser")),
    ("microsoft-edge", CHROMIUM, ("microsoft-edge", "microsoft-edge-stable")),
    ("brave-browser", CHROMIUM, ("brave-browser",)),
    ("vivaldi", CHROMIUM, ("vivaldi", "vivaldi-stable")),
)
FALLBACK_MAC_BUNDLES = (
    "org.mozilla.firefox",
    "com.google.chrome",
    "com.microsoft.edgemac",
    "com.brave.browser",
    "org.chromium.chromium",
)

Browser = Tuple[str, str, str]


def state_dir(override: Optional[str] = None) -> Path:
    if override:
        return Path(os.path.expanduser(override))
    env_dir = os.environ.get("AVA_SESSION_DIR") or os.environ.get("ARRO_OBSERVABILITY_HOME")
    if env_dir:
        return Path(os.path.expanduser(env_dir))
    xdg = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(xdg) / "arro-observability"


def normalize_perimeter(perimeter: str) -> Tuple[str, str]:
    base = perimeter.rstrip("/")
    parsed = urllib.parse.urlparse(base)
    if not parsed.scheme or not parsed.hostname:
        raise ValueError(f"invalid perimeter URL: {perimeter}")
    return base, parsed.hostname


def probe_url(perimeter: str, probe_path: str) -> str:
    base, _ = normalize_perimeter(perimeter)
    path = probe_path if probe_path.startswith("/") else f"/{probe_path}"
    return f"{base}{path}"


def say(key: str, status: str, detail: str = "") -> None:
    print(f"{key}: {status}{' ' + detail if detail else ''}", flush=True)


def write_private(path: Path, text: str) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text + "\n")
    os.chmod(path, 0o600)


def read_first_line(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8").splitlines()[0].strip()
    except (OSError, IndexError):
        return ""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def http_status(url: str, headers: dict, timeout: float = 5.0) -> Tuple[int, bytes]:
    opener = urllib.request.build_opener(_NoRedirect)
    req = urllib.request.Request(url, headers={"User-Agent": "ava-mcp/1", **headers})
    try:
        with opener.open(req, timeout=timeout) as resp:
            return resp.status, resp.read(65536)
    except urllib.error.HTTPError as exc:
        return exc.code, b""
    except Exception:
        return 0, b""


def refused(code: int) -> bool:
    return 300 <= code < 400 or code == 401


def accepted(code: int) -> bool:
    return code != 0 and not refused(code)


def session_status(cookie: str, url: str, timeout: float = 5.0) -> int:
    if not cookie:
        return 0
    return http_status(url, {"Cookie": cookie}, timeout=timeout)[0]


def engine_for_binary(binary: str) -> str:
    return FIREFOX if "firefox" in os.path.basename(binary).lower() else CHROMIUM


def mac_app_binary(bundle_id: str) -> Optional[str]:
    try:
        found = subprocess.run(
            ["mdfind", f'kMDItemCFBundleIdentifier == "{bundle_id}"c'],
            capture_output=True,
            text=True,
            timeout=5,
        ).stdout.split("\n")
    except (OSError, subprocess.SubprocessError):
        return None
    for app in (p for p in found if p.endswith(".app")):
        try:
            with open(os.path.join(app, "Contents", "Info.plist"), "rb") as f:
                exe = plistlib.load(f).get("CFBundleExecutable")
        except (OSError, plistlib.InvalidFileException, ValueError):
            continue
        binary = os.path.join(app, "Contents", "MacOS", exe or "")
        if exe and os.access(binary, os.X_OK):
            return binary
    return None


def mac_default_bundle() -> str:
    prefs = Path.home() / "Library/Preferences/com.apple.LaunchServices/com.apple.launchservices.secure.plist"
    try:
        with open(prefs, "rb") as f:
            handlers = plistlib.load(f).get("LSHandlers", [])
    except (OSError, plistlib.InvalidFileException, ValueError):
        return ""
    for h in handlers:
        if h.get("LSHandlerURLScheme") == "https":
            return str(h.get("LSHandlerRoleAll", "")).lower()
    return ""


def linux_default_desktop() -> str:
    try:
        return (
            subprocess.run(
                ["xdg-settings", "get", "default-web-browser"],
                capture_output=True,
                text=True,
                timeout=5,
            )
            .stdout.strip()
            .lower()
        )
    except (OSError, subprocess.SubprocessError):
        return ""


def find_browser() -> Tuple[Optional[Browser], str]:
    override = os.environ.get("AVA_MCP_BROWSER") or os.environ.get("ARRO_OBSERVABILITY_BROWSER")
    if override:
        binary = override if os.path.isabs(override) else (shutil.which(override) or "")
        if binary and os.access(binary, os.X_OK):
            return (engine_for_binary(binary), binary, os.path.basename(binary)), "from browser override"
        return None, f"browser override {override} is not an executable browser"

    if sys.platform == "darwin":
        default = mac_default_bundle()
        if default in MAC_BUNDLES:
            binary = mac_app_binary(default)
            if binary:
                return (MAC_BUNDLES[default], binary, Path(binary).parents[2].stem), "your default browser"
        why = "Safari can't be automated" if default == "com.apple.safari" else "your default browser can't be automated"
        for bundle in FALLBACK_MAC_BUNDLES:
            binary = mac_app_binary(bundle)
            if binary:
                return (MAC_BUNDLES[bundle], binary, Path(binary).parents[2].stem), f"{why}; using it instead"
        return None, f"{why}, and no Firefox, Chrome, Edge, Brave or Chromium is installed"

    default = linux_default_desktop()
    ordered = sorted(LINUX_DESKTOPS, key=lambda d: not default.startswith(d[0]))
    for prefix, engine, names in ordered:
        for name in names:
            binary = shutil.which(name)
            if binary:
                note = (
                    "your default browser"
                    if default.startswith(prefix)
                    else "your default browser can't be automated; using it instead"
                )
                return (engine, binary, name), note
    return None, "no Firefox, Chrome, Edge, Brave, Chromium or Vivaldi on PATH"


class WebSocket:
    """Minimal RFC 6455 client for loopback browser remote-protocol endpoints."""

    def __init__(self, url: str, timeout: float = 10.0):
        parsed = urllib.parse.urlparse(url)
        host, port = parsed.hostname or "127.0.0.1", parsed.port or 80
        self.sock = socket.create_connection((host, port), timeout=timeout)
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        self.sock.sendall(
            (
                f"GET {parsed.path or '/'} HTTP/1.1\r\nHost: {host}:{port}\r\nUpgrade: websocket\r\n"
                f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n"
            ).encode("ascii")
        )
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise RuntimeError("remote-protocol websocket closed during handshake")
            buf += chunk
        head, self.rest = buf.split(b"\r\n\r\n", 1)
        if b" 101 " not in head.splitlines()[0]:
            raise RuntimeError("remote-protocol websocket upgrade refused")
        self.next_id = 0

    def _read(self, count: int) -> bytes:
        while len(self.rest) < count:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise RuntimeError("remote-protocol websocket closed")
            self.rest += chunk
        out, self.rest = self.rest[:count], self.rest[count:]
        return out

    def _send(self, payload: bytes) -> None:
        mask = os.urandom(4)
        n = len(payload)
        if n < 126:
            header = struct.pack("!BB", 0x81, 0x80 | n)
        elif n < 65536:
            header = struct.pack("!BBH", 0x81, 0x80 | 126, n)
        else:
            header = struct.pack("!BBQ", 0x81, 0x80 | 127, n)
        self.sock.sendall(header + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(payload)))

    def _message(self) -> dict:
        message = b""
        while True:
            b1, b2 = struct.unpack("!BB", self._read(2))
            opcode, length = b1 & 0x0F, b2 & 0x7F
            if length == 126:
                (length,) = struct.unpack("!H", self._read(2))
            elif length == 127:
                (length,) = struct.unpack("!Q", self._read(8))
            frame_mask = self._read(4) if b2 & 0x80 else b""
            data = self._read(length)
            if frame_mask:
                data = bytes(b ^ frame_mask[i % 4] for i, b in enumerate(data))
            if opcode == 0x8:
                raise RuntimeError("remote-protocol websocket closed by the browser")
            if opcode in (0x1, 0x0):
                message += data
                if b1 & 0x80:
                    return json.loads(message.decode("utf-8"))

    def call(self, method: str, params: Optional[dict] = None) -> dict:
        self.next_id += 1
        mine = self.next_id
        self._send(json.dumps({"id": mine, "method": method, "params": params or {}}).encode("utf-8"))
        while True:
            reply = self._message()
            if reply.get("id") == mine:
                if reply.get("type") == "error" or ("error" in reply and reply.get("type") != "success"):
                    raise RuntimeError(f"{method}: {reply.get('error')} {reply.get('message', '')}".strip())
                return reply

    def close(self) -> None:
        try:
            self.sock.close()
        except OSError:
            pass


def perimeter_cookie(cookies: List[dict], host: str) -> str:
    pairs = [
        f"{c['name']}={c['value']}"
        for c in cookies
        if c.get("domain", "").lstrip(".") == host and c.get("name")
    ]
    return "; ".join(pairs)


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class SignInWindow:
    def __init__(self, browser: Browser, home: Path, host: str, url: str):
        self.engine, self.binary, self.name = browser
        self.profile = home / f"browser-profile-{self.engine}"
        self.host = host
        self.url = url
        self.proc: Optional[subprocess.Popen] = None
        self.ws: Optional[WebSocket] = None
        self.port = 0

    def open(self, deadline: float) -> None:
        self.profile.mkdir(mode=0o700, parents=True, exist_ok=True)
        if self.engine == FIREFOX:
            (self.profile / "user.js").write_text(
                "\n".join(
                    f'user_pref("{k}", {v});'
                    for k, v in (
                        ("browser.shell.checkDefaultBrowser", "false"),
                        ("browser.aboutwelcome.enabled", "false"),
                        ("datareporting.policy.dataSubmissionEnabled", "false"),
                        ("toolkit.telemetry.reportingpolicy.firstRun", "false"),
                        ("browser.startup.homepage_override.mstone", '"ignore"'),
                    )
                )
                + "\n",
                encoding="utf-8",
            )
            self.port = free_port()
            args = [
                self.binary,
                "-profile",
                str(self.profile),
                "-no-remote",
                "-new-instance",
                f"--remote-debugging-port={self.port}",
                self.url,
            ]
        else:
            port_file = self.profile / "DevToolsActivePort"
            if port_file.exists():
                port_file.unlink()
            args = [
                self.binary,
                f"--user-data-dir={self.profile}",
                "--remote-debugging-port=0",
                "--no-first-run",
                "--no-default-browser-check",
                "--disable-extensions",
                f"--app={self.url}",
            ]
        self.proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        while time.monotonic() < deadline:
            self.ensure_running()
            try:
                if self.engine == FIREFOX:
                    self.ws = WebSocket(f"ws://127.0.0.1:{self.port}/session")
                    self.ws.call("session.new", {"capabilities": {}})
                    return
                parts = (self.profile / "DevToolsActivePort").read_text(encoding="utf-8").split()
                if len(parts) >= 2 and parts[0].isdigit():
                    self.ws = WebSocket(f"ws://127.0.0.1:{parts[0]}{parts[1]}")
                    return
            except (OSError, RuntimeError, ValueError):
                pass
            time.sleep(0.5)
        raise RuntimeError(f"timed out waiting for {self.name} to start")

    def ensure_running(self) -> None:
        if self.proc is not None and self.proc.poll() is not None:
            raise RuntimeError("the sign-in window closed before sign-in finished")

    def cookies(self) -> List[dict]:
        assert self.ws is not None
        if self.engine == FIREFOX:
            reply = self.ws.call("storage.getCookies", {"filter": {"domain": self.host}})
            return [
                {
                    "name": c.get("name"),
                    "value": (c.get("value") or {}).get("value", ""),
                    "domain": c.get("domain", ""),
                }
                for c in reply.get("result", {}).get("cookies", [])
                if (c.get("value") or {}).get("type") == "string"
            ]
        return self.ws.call("Storage.getCookies").get("result", {}).get("cookies", [])

    def close(self) -> None:
        if self.ws is not None:
            self.ws.close()
        if self.proc is not None and self.proc.poll() is None:
            self.proc.send_signal(signal.SIGTERM)
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()


def browser_sign_in(browser: Browser, home: Path, host: str, url: str, timeout_secs: int) -> str:
    deadline = time.monotonic() + timeout_secs
    window = SignInWindow(browser, home, host, url)
    try:
        window.open(deadline)
        tried = ""
        while time.monotonic() < deadline:
            window.ensure_running()
            try:
                cookie = perimeter_cookie(window.cookies(), host)
            except (OSError, RuntimeError, ValueError):
                cookie = ""
            if cookie and cookie != tried:
                tried = cookie
                if accepted(session_status(cookie, url)):
                    return cookie
            time.sleep(1.0)
        raise RuntimeError("timed out waiting for the Workspace sign-in to finish")
    finally:
        window.close()


def take_lock(home: Path):
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    lock = open(home / "sign-in.lock", "a")  # noqa: SIM115
    try:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        lock.close()
        return None
    return lock


def _run_login(home: Path, perimeter: str, probe_path: str, timeout: int, force: bool) -> int:
    _, host = normalize_perimeter(perimeter)
    url = probe_url(perimeter, probe_path)
    cookie_file = home / "session-cookie"
    cached = read_first_line(cookie_file)
    if cached and not force and accepted(session_status(cached, url)):
        say("session", "valid", "already signed in")
        return 0
    browser, note = find_browser()
    if browser is None:
        say("session", "failed", note)
        return 1
    say("browser", "opening", f"{browser[2]} ({note}); sign in with Google Workspace there ({timeout}s)")
    try:
        cookie = browser_sign_in(browser, home, host, url, timeout)
    except RuntimeError as exc:
        say("session", "failed", str(exc))
        return 1
    write_private(cookie_file, cookie)
    say("session", "valid", f"saved to {cookie_file}")
    return 0


def spawn_detached_login(home: Path, perimeter: str, probe_path: str, timeout: int = 180, force: bool = True) -> bool:
    lock = take_lock(home)
    if lock is None:
        return True
    browser, _ = find_browser()
    if browser is None:
        lock.close()
        return False
    if os.fork() > 0:
        lock.close()
        return True
    os.setsid()
    log_fd = os.open(str(home / "sign-in.log"), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    null_fd = os.open(os.devnull, os.O_RDONLY)
    os.dup2(null_fd, 0)
    os.dup2(log_fd, 1)
    os.dup2(log_fd, 2)
    sys.stdout = os.fdopen(1, "w", buffering=1, encoding="utf-8", closefd=False)
    sys.stderr = os.fdopen(2, "w", buffering=1, encoding="utf-8", closefd=False)
    code = 1
    try:
        code = _run_login(home, perimeter, probe_path, timeout, force)
    except Exception as exc:  # noqa: BLE001
        say("session", "failed", repr(exc))
    finally:
        os._exit(code)


def ensure_session(home: Path, perimeter: str, probe_path: str, wait_secs: int) -> Optional[str]:
    url = probe_url(perimeter, probe_path)
    cookie_file = home / "session-cookie"
    cached = read_first_line(cookie_file)
    if cached and accepted(session_status(cached, url, timeout=3.0)):
        return cached

    if os.environ.get("AVA_AUTO_SIGN_IN", os.environ.get("ARRO_OBSERVABILITY_AUTO_SIGN_IN", "1")) == "0":
        return None

    if not spawn_detached_login(home, perimeter, probe_path, timeout=180, force=True):
        return None

    deadline = time.monotonic() + max(0, wait_secs)
    while time.monotonic() < deadline:
        time.sleep(1.0)
        fresh = read_first_line(cookie_file)
        if fresh and fresh != cached and accepted(session_status(fresh, url, timeout=3.0)):
            return fresh
    return None


def cmd_login(args: argparse.Namespace) -> int:
    home = state_dir(args.state_dir)
    if args.detach:
        if not spawn_detached_login(home, args.perimeter, args.probe_path, args.timeout, args.force):
            say("session", "failed", "could not start browser sign-in")
            return 1
        say("browser", "opening", f"in the background; progress in {home / 'sign-in.log'}")
        return 0
    lock = take_lock(home)
    if lock is None:
        say("session", "pending", "a sign-in is already in progress")
        return 0
    try:
        return _run_login(home, args.perimeter, args.probe_path, args.timeout, args.force)
    finally:
        lock.close()


def cmd_status(args: argparse.Namespace) -> int:
    home = state_dir(args.state_dir)
    _, host = normalize_perimeter(args.perimeter)
    url = probe_url(args.perimeter, args.probe_path)
    cookie = read_first_line(home / "session-cookie")
    code = session_status(cookie, url)
    if not cookie:
        say("session", "missing")
    elif code == 0:
        say("session", "unreachable", f"no answer from {host}")
    elif refused(code):
        say("session", "expired", f"http {code}")
    elif code == 200:
        say("session", "valid", url)
    else:
        say("session", "valid", f"{url} answered http {code}")
    browser, note = find_browser()
    say("browser", browser[2] if browser else "none", note)
    for project in PROJECTS:
        kf = home / f"langfuse-{project}.basic"
        basic = read_first_line(kf)
        if not basic:
            say(f"langfuse-{project}-keys", "missing")
        elif accepted(code):
            p_url = probe_url(args.perimeter, DEFAULT_LANGFUSE_PROJECTS_PATH)
            st, body = http_status(p_url, {"Cookie": cookie, "Authorization": f"Basic {basic}"})
            if st == 200:
                try:
                    names = [p.get("name", "?") for p in json.loads(body.decode("utf-8")).get("data", [])]
                except ValueError:
                    names = []
                say(f"langfuse-{project}-keys", "valid", f"({', '.join(names) or 'project'})")
            elif st in (401, 403):
                say(f"langfuse-{project}-keys", "rejected", f"http {st}")
            else:
                say(f"langfuse-{project}-keys", "unchecked", f"http {st or 'unreachable'}")
        else:
            say(f"langfuse-{project}-keys", "set", "(sign in first to verify)")
    return 0 if accepted(code) else 1


def cmd_keys(args: argparse.Namespace) -> int:
    home = state_dir(args.state_dir)
    if sys.stdin.isatty():
        public = input(f"Langfuse {args.project} public key (pk-lf-…): ").strip()
        secret = getpass.getpass(f"Langfuse {args.project} secret key (sk-lf-…, hidden): ").strip()
    else:
        lines = [line.strip() for line in sys.stdin.read().splitlines() if line.strip()]
        public, secret = (lines + ["", ""])[:2]
    if not public.startswith("pk-lf-") or not secret.startswith("sk-lf-"):
        say(f"langfuse-{args.project}-keys", "refused", "expected pk-lf-… and sk-lf-…")
        return 1
    basic = base64.b64encode(f"{public}:{secret}".encode("utf-8")).decode("ascii")
    dest = home / f"langfuse-{args.project}.basic"
    write_private(dest, basic)
    say(f"langfuse-{args.project}-keys", "saved", str(dest))
    return 0


def cmd_logout(args: argparse.Namespace) -> int:
    home = state_dir(args.state_dir)
    cookie_file = home / "session-cookie"
    if cookie_file.exists():
        cookie_file.unlink()
    for profile in home.glob("browser-profile*"):
        shutil.rmtree(profile, ignore_errors=True)
    say("session", "cleared", "project keys are kept")
    return 0


def build_headers_payload(
    cookie: str,
    basic_file: Optional[str] = None,
    bearer_env: Optional[str] = None,
) -> dict:
    headers = {"Cookie": cookie}
    if basic_file:
        expanded = Path(os.path.expanduser(basic_file))
        basic = read_first_line(expanded)
        if not basic:
            raise RuntimeError(f"missing Basic auth key file: {expanded}")
        headers["Authorization"] = f"Basic {basic}"
    elif bearer_env:
        token = os.environ.get(bearer_env, "").strip()
        if not token:
            raise RuntimeError(f"missing bearer token env var: {bearer_env}")
        headers["Authorization"] = f"Bearer {token}"
    return headers


def cmd_headers(args: argparse.Namespace) -> int:
    home = state_dir(args.state_dir)
    if args.basic_file:
        expanded = Path(os.path.expanduser(args.basic_file))
        if not read_first_line(expanded):
            print(f"ava-mcp: missing Basic auth key file: {expanded} (run `ava-mcp keys`)", file=sys.stderr)
            return 1
    cookie = ensure_session(home, args.perimeter, args.probe_path, args.wait)
    if not cookie:
        print(f"ava-mcp: no valid session for {args.perimeter}; run `ava-mcp login`", file=sys.stderr)
        return 1
    try:
        payload = build_headers_payload(cookie, basic_file=args.basic_file, bearer_env=args.bearer_env)
    except RuntimeError as exc:
        print(f"ava-mcp: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(payload), flush=True)
    return 0


def format_cookie_env_value(cookie: str, fmt: str) -> str:
    if fmt == "json-header":
        return json.dumps({"Cookie": cookie})
    return cookie


def cmd_exec(args: argparse.Namespace) -> int:
    command = list(args.command)
    if command and command[0] == "--":
        command = command[1:]
    if not command:
        print("ava-mcp exec: missing command after --", file=sys.stderr)
        return 2
    home = state_dir(args.state_dir)
    cookie = ensure_session(home, args.perimeter, args.probe_path, args.wait)
    if not cookie:
        print(f"ava-mcp: no valid session for {args.perimeter}; run `ava-mcp login`", file=sys.stderr)
        return 1
    for var in args.unset_env or []:
        os.environ.pop(var, None)
    if args.cookie_env:
        os.environ[args.cookie_env] = format_cookie_env_value(cookie, args.cookie_format)
    os.execvp(command[0], command)
    return 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ava-mcp",
        description="AWS Verified Access OAuth cookie manager and generic MCP launcher.",
    )
    parser.add_argument("--state-dir", default=None, help="Directory for session cookie and keys")
    sub = parser.add_subparsers(dest="cmd")

    def add_perimeter_args(p: argparse.ArgumentParser) -> None:
        p.add_argument("--perimeter", default=DEFAULT_PERIMETER, help=f"AVA perimeter base URL (default: {DEFAULT_PERIMETER})")
        p.add_argument("--probe-path", default=DEFAULT_PROBE_PATH, help=f"Health probe path (default: {DEFAULT_PROBE_PATH})")

    p_login = sub.add_parser("login", help="sign in via browser and save the AVA session cookie")
    add_perimeter_args(p_login)
    p_login.add_argument("--force", action="store_true", help="re-authenticate even if cached session is valid")
    p_login.add_argument("--detach", action="store_true", help="run browser sign-in in the background")
    p_login.add_argument("--timeout", type=int, default=180, help="sign-in timeout in seconds")

    p_status = sub.add_parser("status", help="check AVA session cookie and Langfuse keys")
    add_perimeter_args(p_status)

    p_keys = sub.add_parser("keys", help="save a Langfuse project API key pair")
    p_keys.add_argument("--project", choices=PROJECTS, required=True)

    sub.add_parser("logout", help="clear saved AVA session cookie and browser profiles")

    p_headers = sub.add_parser("headers", help="emit JSON headers for HTTP MCP headersHelper")
    add_perimeter_args(p_headers)
    p_headers.add_argument("--basic-file", default=None, help="Path to base64 Basic auth key file")
    p_headers.add_argument("--bearer-env", default=None, help="Env var holding a Bearer token")
    p_headers.add_argument("--wait", type=int, default=6, help="Seconds to wait for background sign-in (default: 6)")

    p_exec = sub.add_parser("exec", help="inject AVA session cookie into env and exec a stdio MCP server")
    add_perimeter_args(p_exec)
    p_exec.add_argument("--cookie-env", required=True, help="Env var to receive the session cookie")
    p_exec.add_argument("--cookie-format", choices=("json-header", "raw"), default="json-header")
    p_exec.add_argument("--unset-env", action="append", default=[], help="Env var to unset before exec (repeatable)")
    p_exec.add_argument("--wait", type=int, default=20, help="Seconds to wait for background sign-in (default: 20)")
    p_exec.add_argument("command", nargs=argparse.REMAINDER, help="Command to exec (preceded by --)")

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    handlers = {
        "login": cmd_login,
        "status": cmd_status,
        "keys": cmd_keys,
        "logout": cmd_logout,
        "headers": cmd_headers,
        "exec": cmd_exec,
    }
    if not args.cmd:
        parser.print_help()
        return 2
    return handlers[args.cmd](args)


if __name__ == "__main__":
    raise SystemExit(main())
