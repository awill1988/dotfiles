#!/usr/bin/env python3
"""Audit flake-installed programs and packages against multi-shell usage metrics.

Collects command metrics across shell histories (zsh, bash, fish, nushell,
atuin, macOS session logs) and optional coding-agent tool logs, resolves
direct and indirect usage (aliases, shell functions, Nix closure referrers,
dotfiles/editor/MCP/launchd references, macOS Spotlight GUI usage), and ranks
unused or stale packages by disk footprint.
"""

from __future__ import annotations

import argparse
import csv
import dataclasses
import datetime as dt
import glob
import io
import json
import os
import platform
import re
import shlex
import sqlite3
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Iterable

# Shell keywords and builtins that are not external packages.
SHELL_BUILTINS: frozenset[str] = frozenset(
    {
        ".",
        ":",
        "[",
        "[[",
        "]]",
        "!",
        "alias",
        "autoload",
        "bg",
        "bind",
        "bindkey",
        "break",
        "builtin",
        "case",
        "cd",
        "chdir",
        "command",
        "compdef",
        "compinit",
        "continue",
        "declare",
        "dirs",
        "disown",
        "do",
        "done",
        "echo",
        "elif",
        "else",
        "emulate",
        "enable",
        "esac",
        "eval",
        "exec",
        "exit",
        "export",
        "false",
        "fc",
        "fg",
        "fi",
        "for",
        "foreach",
        "function",
        "getopts",
        "hash",
        "help",
        "history",
        "if",
        "in",
        "jobs",
        "kill",
        "let",
        "limit",
        "local",
        "logout",
        "nocorrect",
        "noglob",
        "popd",
        "print",
        "printf",
        "pushd",
        "pwd",
        "read",
        "readonly",
        "rehash",
        "repeat",
        "return",
        "select",
        "set",
        "setopt",
        "shift",
        "shopt",
        "source",
        "suspend",
        "test",
        "then",
        "time",
        "times",
        "trap",
        "true",
        "type",
        "typeset",
        "ulimit",
        "umask",
        "unalias",
        "unfunction",
        "unhash",
        "unlimit",
        "unset",
        "unsetopt",
        "until",
        "wait",
        "whence",
        "where",
        "which",
        "while",
        "zmodload",
        "zstyle",
        "{",
        "}",
    }
)

# Transparent wrapper commands that execute a nested command argument.
WRAPPER_COMMANDS: frozenset[str] = frozenset(
    {
        "sudo",
        "doas",
        "env",
        "time",
        "nohup",
        "exec",
        "command",
        "builtin",
        "noglob",
        "nocorrect",
        "nice",
        "ionice",
        "caffeinate",
        "setsid",
        "strace",
        "dtruss",
        "watch",
        "xargs",
        "timeout",
        "gtimeout",
        "rlwrap",
        "unbuffer",
        "stdbuf",
        "chrt",
        "taskset",
    }
)

# Wrapper flags that take a separate value token before the wrapped command.
WRAPPER_OPTS_WITH_ARG: dict[str, frozenset[str]] = {
    "sudo": frozenset({"-u", "-g", "-C", "-D", "-h", "-p", "-r", "-t", "-T", "-U"}),
    "env": frozenset({"-u", "-C", "-S", "--unset", "--chdir"}),
    "nice": frozenset({"-n"}),
    "ionice": frozenset({"-c", "-n", "-p"}),
    "watch": frozenset({"-n", "--interval"}),
    "xargs": frozenset({"-I", "-L", "-n", "-P", "-d", "-E", "-s", "-J"}),
    "timeout": frozenset({"-k", "-s", "--kill-after", "--signal"}),
    "gtimeout": frozenset({"-k", "-s", "--kill-after", "--signal"}),
    "stdbuf": frozenset({"-i", "-o", "-e"}),
}

# Nix store aggregator derivations that bundle everything without representing functional usage.
AGGREGATOR_STORE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"-home-manager-path$"),
    re.compile(r"-home-manager-generation$"),
    re.compile(r"-home-manager-files$"),
    re.compile(r"-home-manager-applications$"),
    re.compile(r"-home-manager-fonts$"),
    re.compile(r"-system-path$"),
    re.compile(r"-system-applications$"),
    re.compile(r"-darwin-system-"),
    re.compile(r"-nixos-system-"),
    re.compile(r"-user-environment$"),
    re.compile(r"-activation-"),
    re.compile(r"-etc$"),
    re.compile(r"-sw$"),
    re.compile(r"-man-paths$"),
)

ENV_ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
ZSH_EXTENDED_RE = re.compile(r"^:\s*(\d+):\d+;(.*)$")
BASH_TS_RE = re.compile(r"^#(\d{9,11})$")
FUNC_DEF_RE = re.compile(
    r"(?:^|\n)\s*(?:function\s+)?([A-Za-z0-9_.-]+)\s*(?:\(\s*\))?\s*\{(.*?)\n\s*\}",
    re.S,
)
REDIR_ONLY_RE = re.compile(r"^(?:\d*>>?|\d*<&?|\d*>&?|<|<<<?|&>>?)$")
SUBSHELL_CMD_RE = re.compile(r"\$\(([^()]+)\)|`([^`]+)`|<\(([^()]+)\)|>\(([^()]+)\)")
VALID_CMD_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.@+-]*$")

# Built-in derivations injected automatically by nix-darwin / home-manager / stylix
# rather than explicitly requested by user modules.
SYSTEM_INJECTED_PACKAGES: frozenset[str] = frozenset(
    {
        "darwin-help",
        "darwin-manpages",
        "darwin-manual-html",
        "darwin-option",
        "darwin-uninstaller",
        "darwin-version",
        "home-configuration-reference-manpage",
        "hm-session-vars.sh",
        "nix-info",
        "adw-gtk3",
        "dummy-fc-dir1",
        "dummy-fc-dir2",
    }
)

SKIP_WALK_DIRS: frozenset[str] = frozenset(
    {
        ".git",
        ".direnv",
        ".venv",
        "venv",
        ".tox",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        "__pycache__",
        "node_modules",
        "site-packages",
        "dist",
        "build",
        "target",
        "result",
        ".next",
        ".cache",
    }
)


@dataclasses.dataclass(frozen=True)
class HistoryEntry:
    shell: str
    source_path: str
    command: str
    timestamp: int | None = None


@dataclasses.dataclass
class CommandStats:
    hits: int = 0
    last_used: int | None = None
    first_used: int | None = None
    active_days: set[str] = dataclasses.field(default_factory=set)
    shells: set[str] = dataclasses.field(default_factory=set)

    def record(self, ts: int | None, shell: str) -> None:
        self.hits += 1
        self.shells.add(shell)
        if ts is not None and ts > 0:
            if self.last_used is None or ts > self.last_used:
                self.last_used = ts
            if self.first_used is None or ts < self.first_used:
                self.first_used = ts
            day = dt.datetime.fromtimestamp(ts, tz=dt.timezone.utc).strftime("%Y-%m-%d")
            self.active_days.add(day)


@dataclasses.dataclass
class PackageRecord:
    name: str
    source: str  # nix-home, nix-system, brew, cask, mas
    version: str = ""
    store_path: str = ""
    binaries: list[str] = dataclasses.field(default_factory=list)
    app_paths: list[str] = dataclasses.field(default_factory=list)
    asset_kind: str = "cli"  # cli, gui, font, shell-plugin, library, meta
    declared_in: list[str] = dataclasses.field(default_factory=list)
    closure_bytes: int | None = None
    self_bytes: int | None = None
    direct_hits: int = 0
    direct_last_used: int | None = None
    direct_active_days: int = 0
    direct_shells: list[str] = dataclasses.field(default_factory=list)
    matched_binaries: dict[str, int] = dataclasses.field(default_factory=dict)
    agent_hits: int = 0
    agent_last_used: int | None = None
    indirect_refs: list[str] = dataclasses.field(default_factory=list)
    indirect_hits: int = 0
    gui_last_used: int | None = None
    gui_use_count: int | None = None
    classification: str = "BLOAT_CANDIDATE"


def decode_zsh_metafied(raw: bytes) -> str:
    """Decode zsh metafied byte sequences (0x83 followed by byte ^ 0x20)."""
    out = bytearray()
    i = 0
    n = len(raw)
    while i < n:
        b = raw[i]
        if b == 0x83 and i + 1 < n:
            out.append(raw[i + 1] ^ 0x20)
            i += 2
        else:
            out.append(b)
            i += 1
    return out.decode("utf-8", errors="replace")


def parse_zsh_history(path: Path, shell_label: str = "zsh") -> list[HistoryEntry]:
    if not path.is_file():
        return []
    try:
        text = decode_zsh_metafied(path.read_bytes())
    except OSError:
        return []

    entries: list[HistoryEntry] = []
    current_ts: int | None = None
    buf: list[str] = []
    source_str = str(path)

    def flush() -> None:
        nonlocal current_ts, buf
        if buf:
            cmd = "\n".join(buf).strip()
            if cmd:
                entries.append(
                    HistoryEntry(
                        shell=shell_label,
                        source_path=source_str,
                        command=cmd,
                        timestamp=current_ts,
                    )
                )
        current_ts = None
        buf = []

    for raw_line in text.splitlines():
        m = ZSH_EXTENDED_RE.match(raw_line)
        if m and not (buf and buf[-1].endswith("\\")):
            flush()
            current_ts = int(m.group(1))
            part = m.group(2)
            if part.endswith("\\"):
                buf.append(part[:-1])
            else:
                buf.append(part)
                flush()
            continue

        if buf:
            if raw_line.endswith("\\"):
                buf.append(raw_line[:-1])
            else:
                buf.append(raw_line)
                flush()
        else:
            stripped = raw_line.strip()
            if not stripped:
                continue
            if stripped.endswith("\\"):
                buf.append(stripped[:-1])
            else:
                entries.append(
                    HistoryEntry(
                        shell=shell_label,
                        source_path=source_str,
                        command=stripped,
                        timestamp=None,
                    )
                )

    flush()
    return entries


def parse_bash_history(path: Path, shell_label: str = "bash") -> list[HistoryEntry]:
    if not path.is_file():
        return []
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []

    entries: list[HistoryEntry] = []
    pending_ts: int | None = None
    source_str = str(path)

    for raw_line in text.splitlines():
        m = BASH_TS_RE.match(raw_line.strip())
        if m:
            pending_ts = int(m.group(1))
            continue
        cmd = raw_line.strip()
        if not cmd:
            continue
        entries.append(
            HistoryEntry(
                shell=shell_label,
                source_path=source_str,
                command=cmd,
                timestamp=pending_ts,
            )
        )
        pending_ts = None
    return entries


def parse_fish_history(path: Path) -> list[HistoryEntry]:
    if not path.is_file():
        return []
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []

    entries: list[HistoryEntry] = []
    cur_cmd: str | None = None
    cur_ts: int | None = None
    source_str = str(path)

    def flush() -> None:
        nonlocal cur_cmd, cur_ts
        if cur_cmd:
            entries.append(
                HistoryEntry(
                    shell="fish",
                    source_path=source_str,
                    command=cur_cmd,
                    timestamp=cur_ts,
                )
            )
        cur_cmd = None
        cur_ts = None

    for line in text.splitlines():
        if line.startswith("- cmd:"):
            flush()
            cur_cmd = line[len("- cmd:") :].strip().replace("\\n", "\n")
        elif line.strip().startswith("when:"):
            val = line.strip()[len("when:") :].strip()
            if val.isdigit():
                cur_ts = int(val)
    flush()
    return entries


def parse_nushell_history(path: Path) -> list[HistoryEntry]:
    if not path.is_file():
        return []
    entries: list[HistoryEntry] = []
    source_str = str(path)
    if path.suffix in {".sqlite3", ".db"}:
        try:
            conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
            cur = conn.cursor()
            cur.execute("SELECT command_line, start_timestamp FROM history")
            for cmd, ts in cur.fetchall():
                if not cmd:
                    continue
                epoch = int(ts // 1000) if isinstance(ts, (int, float)) and ts > 1e11 else (int(ts) if ts else None)
                entries.append(
                    HistoryEntry(
                        shell="nushell",
                        source_path=source_str,
                        command=str(cmd).strip(),
                        timestamp=epoch,
                    )
                )
            conn.close()
        except (sqlite3.Error, OSError):
            return []
        return entries

    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    for line in text.splitlines():
        cmd = line.strip().replace("<\\n>", "\n")
        if cmd:
            entries.append(
                HistoryEntry(
                    shell="nushell",
                    source_path=source_str,
                    command=cmd,
                    timestamp=None,
                )
            )
    return entries


def parse_atuin_history(path: Path) -> list[HistoryEntry]:
    if not path.is_file():
        return []
    entries: list[HistoryEntry] = []
    source_str = str(path)
    try:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        cur = conn.cursor()
        cur.execute("SELECT command, timestamp FROM history WHERE deleted_at IS NULL")
        for cmd, ts in cur.fetchall():
            if not cmd:
                continue
            epoch: int | None = None
            if isinstance(ts, (int, float)) and ts > 0:
                if ts > 1e15:
                    epoch = int(ts // 1_000_000_000)
                elif ts > 1e12:
                    epoch = int(ts // 1_000)
                else:
                    epoch = int(ts)
            entries.append(
                HistoryEntry(
                    shell="atuin",
                    source_path=source_str,
                    command=str(cmd).strip(),
                    timestamp=epoch,
                )
            )
        conn.close()
    except (sqlite3.Error, OSError):
        return []
    return entries


def discover_shell_history_files(home: Path) -> list[tuple[str, Path]]:
    """Return ordered list of (parser_kind, path) for all discovered shell histories."""
    candidates: list[tuple[str, Path]] = []
    seen: set[Path] = set()

    def add(kind: str, p: Path) -> None:
        try:
            rp = p.resolve()
        except OSError:
            rp = p
        if rp not in seen and p.is_file():
            seen.add(rp)
            candidates.append((kind, p))

    zdotdir = os.environ.get("ZDOTDIR")
    if zdotdir:
        add("zsh", Path(zdotdir) / ".zsh_history")
        add("zsh", Path(zdotdir) / "history")

    add("zsh", home / ".config" / "zsh" / ".zsh_history")
    add("zsh", home / ".config" / "zsh" / "history")
    add("zsh", home / ".local" / "share" / "zsh" / "history")
    add("zsh", home / ".zsh_history")
    add("zsh", home / ".zhistory")

    for sess_dir in (home / ".zsh_sessions", home / ".config" / "zsh" / ".zsh_sessions"):
        if sess_dir.is_dir():
            for f in sorted(sess_dir.glob("*.history*")):
                add("zsh-session", f)

    add("bash", home / ".bash_history")
    add("bash", home / ".local" / "share" / "bash" / "history")
    bash_sess = home / ".bash_sessions"
    if bash_sess.is_dir():
        for f in sorted(bash_sess.glob("*.history*")):
            add("bash-session", f)

    add("fish", home / ".local" / "share" / "fish" / "fish_history")
    add("nushell", home / ".config" / "nushell" / "history.sqlite3")
    add("nushell", home / ".config" / "nushell" / "history.txt")
    add("atuin", home / ".local" / "share" / "atuin" / "history.db")

    return candidates


def collect_all_shell_histories(
    home: Path,
    since_ts: int | None = None,
) -> tuple[list[HistoryEntry], dict[str, int]]:
    """Collect and deduplicate shell history entries across all detected shells."""
    files = discover_shell_history_files(home)
    raw_entries: list[HistoryEntry] = []
    file_counts: dict[str, int] = {}

    for kind, path in files:
        if kind in {"zsh", "zsh-session"}:
            parsed = parse_zsh_history(path, shell_label="zsh")
        elif kind in {"bash", "bash-session"}:
            parsed = parse_bash_history(path, shell_label="bash")
        elif kind == "fish":
            parsed = parse_fish_history(path)
        elif kind == "nushell":
            parsed = parse_nushell_history(path)
        elif kind == "atuin":
            parsed = parse_atuin_history(path)
        else:
            parsed = []
        file_counts[str(path)] = len(parsed)
        raw_entries.extend(parsed)

    # Deduplicate overlapping session snapshots without collapsing distinct runs
    # inside primary history files.
    deduped: list[HistoryEntry] = []
    seen_ts_keys: set[tuple[str, int, str]] = set()
    primary_unscored: dict[str, Counter[str]] = defaultdict(Counter)
    session_seen: dict[str, set[str]] = defaultdict(set)

    for entry in raw_entries:
        if since_ts is not None and entry.timestamp is not None and entry.timestamp < since_ts:
            continue
        is_session = "_sessions" in entry.source_path
        if entry.timestamp is not None:
            key = (entry.shell, entry.timestamp, entry.command)
            if key in seen_ts_keys:
                continue
            seen_ts_keys.add(key)
            deduped.append(entry)
        else:
            if not is_session:
                primary_unscored[entry.shell][entry.command] += 1
                deduped.append(entry)
            else:
                # Session snapshots mirror main history; only keep commands unseen in primary.
                if (
                    entry.command in primary_unscored[entry.shell]
                    or entry.command in session_seen[entry.shell]
                ):
                    continue
                session_seen[entry.shell].add(entry.command)
                deduped.append(entry)

    return deduped, file_counts


def collect_agent_command_history(
    home: Path,
    since_ts: int | None = None,
    max_files_per_agent: int = 250,
) -> tuple[list[HistoryEntry], dict[str, int]]:
    """Collect shell commands executed by local coding agents (read-only)."""
    entries: list[HistoryEntry] = []
    source_counts: dict[str, int] = defaultdict(int)

    # 1. Claude Code session transcripts (~/.config/claude*/projects/*/*.jsonl)
    claude_files: list[Path] = []
    for base in (
        home / ".config" / "claude",
        home / ".config" / "claude-secondary",
        home / ".claude",
    ):
        proj = base / "projects"
        if proj.is_dir():
            claude_files.extend(proj.glob("*/*.jsonl"))
    claude_files.sort(key=lambda p: p.stat().st_mtime if p.exists() else 0, reverse=True)
    for path in claude_files[:max_files_per_agent]:
        try:
            mtime = int(path.stat().st_mtime)
            if since_ts is not None and mtime < since_ts:
                continue
            with path.open("r", encoding="utf-8", errors="replace") as f:
                for line in f:
                    if '"Bash"' not in line and '"command"' not in line:
                        continue
                    try:
                        obj = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    msg = obj.get("message") if isinstance(obj, dict) else None
                    content = msg.get("content") if isinstance(msg, dict) else None
                    if not isinstance(content, list):
                        continue
                    ts = _parse_iso_ts(obj.get("timestamp")) or mtime
                    if since_ts is not None and ts < since_ts:
                        continue
                    for block in content:
                        if (
                            isinstance(block, dict)
                            and block.get("type") == "tool_use"
                            and block.get("name") == "Bash"
                        ):
                            inp = block.get("input")
                            if isinstance(inp, dict) and isinstance(inp.get("command"), str):
                                entries.append(
                                    HistoryEntry(
                                        shell="agent:claude",
                                        source_path=str(path),
                                        command=inp["command"],
                                        timestamp=ts,
                                    )
                                )
                                source_counts["agent:claude"] += 1
        except OSError:
            continue

    # 2. AGY transcripts (~/.gemini/antigravity-cli/brain/*/.system_generated/logs/transcript.jsonl)
    agy_brain = home / ".gemini" / "antigravity-cli" / "brain"
    if agy_brain.is_dir():
        agy_files = sorted(
            agy_brain.glob("*/.system_generated/logs/transcript.jsonl"),
            key=lambda p: p.stat().st_mtime if p.exists() else 0,
            reverse=True,
        )
        for path in agy_files[:max_files_per_agent]:
            try:
                mtime = int(path.stat().st_mtime)
                if since_ts is not None and mtime < since_ts:
                    continue
                with path.open("r", encoding="utf-8", errors="replace") as f:
                    for line in f:
                        if "run_command" not in line or "CommandLine" not in line:
                            continue
                        try:
                            obj = json.loads(line)
                        except json.JSONDecodeError:
                            continue
                        tcalls = obj.get("tool_calls") if isinstance(obj, dict) else None
                        if not isinstance(tcalls, list):
                            continue
                        ts = _parse_iso_ts(obj.get("created_at")) or mtime
                        if since_ts is not None and ts < since_ts:
                            continue
                        for tc in tcalls:
                            if not isinstance(tc, dict):
                                continue
                            name = str(tc.get("name", ""))
                            if not name.endswith("run_command"):
                                continue
                            args = tc.get("arguments")
                            if isinstance(args, str):
                                try:
                                    args = json.loads(args)
                                except json.JSONDecodeError:
                                    args = None
                            if isinstance(args, dict) and isinstance(args.get("CommandLine"), str):
                                entries.append(
                                    HistoryEntry(
                                        shell="agent:agy",
                                        source_path=str(path),
                                        command=args["CommandLine"],
                                        timestamp=ts,
                                    )
                                )
                                source_counts["agent:agy"] += 1
            except OSError:
                continue

    # 3. Codex sessions (~/.config/codex*/sessions/**/*.jsonl)
    codex_files: list[Path] = []
    for base in (home / ".config" / "codex", home / ".config" / "profiles"):
        if base.is_dir():
            codex_files.extend(base.glob("**/sessions/**/*.jsonl"))
    codex_files.sort(key=lambda p: p.stat().st_mtime if p.exists() else 0, reverse=True)
    for path in codex_files[:max_files_per_agent]:
        try:
            mtime = int(path.stat().st_mtime)
            if since_ts is not None and mtime < since_ts:
                continue
            with path.open("r", encoding="utf-8", errors="replace") as f:
                for line in f:
                    if '"exec_command"' not in line and '"shell_command"' not in line and '"shell"' not in line:
                        continue
                    try:
                        obj = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    payload = obj.get("payload") if isinstance(obj, dict) else None
                    if not isinstance(payload, dict):
                        continue
                    if payload.get("name") not in {"exec_command", "shell_command", "shell"}:
                        continue
                    args = payload.get("arguments")
                    if isinstance(args, str):
                        try:
                            args = json.loads(args)
                        except json.JSONDecodeError:
                            args = None
                    if not isinstance(args, dict):
                        continue
                    cmd_val = args.get("cmd") or args.get("command")
                    if isinstance(cmd_val, list):
                        cmd_val = " ".join(str(x) for x in cmd_val)
                    if isinstance(cmd_val, str) and cmd_val.strip():
                        ts = _parse_iso_ts(obj.get("timestamp")) or mtime
                        if since_ts is not None and ts < since_ts:
                            continue
                        entries.append(
                            HistoryEntry(
                                shell="agent:codex",
                                source_path=str(path),
                                command=cmd_val,
                                timestamp=ts,
                            )
                        )
                        source_counts["agent:codex"] += 1
        except OSError:
            continue

    return entries, dict(source_counts)


def _parse_iso_ts(val: Any) -> int | None:
    if isinstance(val, (int, float)) and val > 0:
        return int(val // 1000) if val > 1e12 else int(val)
    if not isinstance(val, str) or not val:
        return None
    try:
        s = val.replace("Z", "+00:00")
        return int(dt.datetime.fromisoformat(s).timestamp())
    except ValueError:
        return None


def _split_shell_segments(command: str) -> list[str]:
    """Split a shell line into simple command segments, respecting quotes."""
    segments: list[str] = []
    cur: list[str] = []
    in_single = False
    in_double = False
    escaped = False
    i = 0
    n = len(command)

    while i < n:
        ch = command[i]
        if escaped:
            cur.append(ch)
            escaped = False
            i += 1
            continue
        if ch == "\\" and not in_single:
            cur.append(ch)
            escaped = True
            i += 1
            continue
        if ch == "'" and not in_double:
            in_single = not in_single
            cur.append(ch)
            i += 1
            continue
        if ch == '"' and not in_single:
            in_double = not in_double
            cur.append(ch)
            i += 1
            continue
        if not in_single and not in_double:
            if ch == "#" and (not cur or cur[-1].isspace()):
                break
            if ch in {";", "\n"}:
                seg = "".join(cur).strip()
                if seg:
                    segments.append(seg)
                cur = []
                i += 1
                continue
            if ch in {"|", "&"}:
                if i + 1 < n and command[i + 1] == ch:
                    i += 2
                else:
                    i += 1
                seg = "".join(cur).strip()
                if seg:
                    segments.append(seg)
                cur = []
                continue
        cur.append(ch)
        i += 1

    tail = "".join(cur).strip()
    if tail:
        segments.append(tail)
    return segments


def _tokenize_segment(segment: str) -> list[str]:
    try:
        return shlex.split(segment, comments=False, posix=True)
    except ValueError:
        # Unclosed quotes in interactive history: fall back to whitespace split.
        return segment.split()


def _normalize_cmd_name(token: str) -> str | None:
    if not token or token.startswith("-"):
        return None
    if ENV_ASSIGN_RE.match(token) or REDIR_ONLY_RE.match(token):
        return None
    if token.startswith(("$", "<", ">", "'", '"', "(", ")", "{", "}")):
        return None
    base = os.path.basename(token)
    if not base or not VALID_CMD_RE.match(base):
        return None
    return base


def extract_commands(command_line: str, _depth: int = 0) -> list[str]:
    """Extract all invoked command basenames from a shell command line."""
    if not command_line or _depth > 3:
        return []

    found: list[str] = []

    # Extract nested command substitutions and process substitutions.
    for m in SUBSHELL_CMD_RE.finditer(command_line):
        inner = next((g for g in m.groups() if g), "")
        if inner:
            found.extend(extract_commands(inner, _depth + 1))

    for segment in _split_shell_segments(command_line):
        tokens = _tokenize_segment(segment)
        if not tokens:
            continue
        found.extend(_extract_from_tokens(tokens))

    return found


def _extract_from_tokens(tokens: list[str]) -> list[str]:
    found: list[str] = []
    idx = 0
    n = len(tokens)

    while idx < n:
        tok = tokens[idx]
        if ENV_ASSIGN_RE.match(tok):
            idx += 1
            continue
        if REDIR_ONLY_RE.match(tok):
            idx += 2
            continue
        if tok in {"if", "then", "elif", "else", "do", "while", "until", "!", "{"}:
            idx += 1
            continue

        cmd = _normalize_cmd_name(tok)
        if cmd is None:
            break

        if cmd not in SHELL_BUILTINS:
            found.append(cmd)

        # Unwrap transparent wrapper commands.
        if cmd in WRAPPER_COMMANDS:
            idx += 1
            opts_with_arg = WRAPPER_OPTS_WITH_ARG.get(cmd, frozenset())
            # `timeout <duration> <cmd>` has a positional duration before <cmd>.
            if cmd in {"timeout", "gtimeout"}:
                while idx < n and tokens[idx].startswith("-"):
                    if tokens[idx] in opts_with_arg:
                        idx += 2
                    else:
                        idx += 1
                if idx < n:
                    idx += 1  # skip duration
                continue
            while idx < n:
                t = tokens[idx]
                if t == "--":
                    idx += 1
                    break
                if ENV_ASSIGN_RE.match(t):
                    idx += 1
                    continue
                if t.startswith("-"):
                    if t in opts_with_arg:
                        idx += 2
                    else:
                        idx += 1
                    continue
                break
            continue

        # `aws-vault exec <profile> -- <cmd>`
        if cmd == "aws-vault" and idx + 1 < n and tokens[idx + 1] == "exec":
            try:
                dd = tokens.index("--", idx + 2)
                if dd + 1 < n:
                    idx = dd + 1
                    continue
            except ValueError:
                pass

        # `direnv exec <dir> <cmd>`
        if cmd == "direnv" and idx + 3 < n and tokens[idx + 1] == "exec":
            idx += 3
            continue

        # `nix run <flake> -- <args>` or `nix shell ... -c <cmd>`
        if cmd == "nix" and idx + 2 < n and tokens[idx + 1] == "shell":
            try:
                c_idx = tokens.index("-c", idx + 2)
                if c_idx + 1 < n:
                    idx = c_idx + 1
                    continue
            except ValueError:
                pass

        # `find ... -exec <cmd> ... \;`
        if cmd == "find":
            j = idx + 1
            while j < n:
                if tokens[j] in {"-exec", "-execdir", "-ok", "-okdir"} and j + 1 < n:
                    sub = _normalize_cmd_name(tokens[j + 1])
                    if sub and sub not in SHELL_BUILTINS:
                        found.append(sub)
                j += 1
            break

        # `git <subcmd>` -> also record `git-<subcmd>` for custom git helpers/plugins.
        if cmd == "git":
            j = idx + 1
            while j < n and tokens[j].startswith("-"):
                if tokens[j] in {"-C", "-c", "--git-dir", "--work-tree"}:
                    j += 2
                else:
                    j += 1
            if j < n:
                sub = _normalize_cmd_name(tokens[j])
                if sub:
                    found.append(f"git-{sub}")
            break

        # `sh -c "..."` / `bash -c "..."` / `zsh -c "..."`
        if cmd in {"sh", "bash", "zsh"}:
            for j in range(idx + 1, n - 1):
                if tokens[j] in {"-c", "-lc"}:
                    found.extend(extract_commands(tokens[j + 1], _depth=1))
                    break
            break

        break

    return found


def parse_shell_functions(init_content: str) -> dict[str, list[str]]:
    """Extract shell function bodies and the commands each function invokes."""
    funcs: dict[str, list[str]] = {}
    if not init_content:
        return funcs
    for m in FUNC_DEF_RE.finditer(init_content):
        name = m.group(1)
        body = m.group(2)
        cmds: list[str] = []
        for line in body.splitlines():
            cmds.extend(extract_commands(line))
        # Deduplicate while preserving order, excluding recursion.
        unique = list(dict.fromkeys(c for c in cmds if c != name))
        if unique:
            funcs[name] = unique
    return funcs


def expand_aliases_and_functions(
    aliases: dict[str, str],
    functions: dict[str, list[str]],
) -> dict[str, set[str]]:
    """Map trigger name -> set of underlying executable names invoked by it."""
    mapping: dict[str, set[str]] = defaultdict(set)
    for alias_name, target in aliases.items():
        if not isinstance(target, str):
            continue
        for cmd in extract_commands(target):
            if cmd != alias_name:
                mapping[alias_name].add(cmd)
    for func_name, cmds in functions.items():
        for cmd in cmds:
            if cmd != func_name:
                mapping[func_name].add(cmd)
    return dict(mapping)


def detect_default_host(repo: Path) -> tuple[str, str, str]:
    """Return (config_kind, host_name, username) matching this machine."""
    is_darwin = platform.system() == "Darwin"
    user = os.environ.get("USER") or Path.home().name
    if is_darwin:
        return ("darwinConfigurations", "macbook-personal", user)
    return ("homeConfigurations", "wsl-debian-personal", user)


def _run_json_cmd(cmd: list[str], cwd: Path | None = None, timeout: int = 120) -> Any:
    proc = subprocess.run(
        cmd,
        cwd=str(cwd) if cwd else None,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"command failed ({proc.returncode}): {' '.join(cmd)}\n{proc.stderr.strip()}")
    return json.loads(proc.stdout)


def load_flake_inventory(
    repo: Path,
    host: str | None = None,
    config_kind: str | None = None,
    username: str | None = None,
) -> tuple[list[PackageRecord], dict[str, str], str]:
    """Evaluate the Nix flake in a single `nix eval` call for packages, Homebrew, aliases, and zsh init."""
    default_kind, default_host, default_user = detect_default_host(repo)
    kind = config_kind or default_kind
    target_host = host or default_host
    user = username or default_user

    if kind == "darwinConfigurations":
        root_attr = f".#darwinConfigurations.{target_host}.config"
        eval_apply = (
            'cfg: let '
            f'hm = cfg.home-manager.users."{user}"; '
            'mkPkg = p: { '
            'name = p.pname or p.name or "unknown"; '
            'version = p.version or ""; '
            'storePath = builtins.unsafeDiscardStringContext (toString p); '
            '}; '
            'hb = cfg.homebrew or {}; '
            'in { '
            'hmPackages = map mkPkg (hm.home.packages or []); '
            'sysPackages = map mkPkg (cfg.environment.systemPackages or []); '
            'brews = map (b: if builtins.isString b then b else b.name) (hb.brews or []); '
            'casks = map (c: if builtins.isString c then c else c.name) (hb.casks or []); '
            'masApps = builtins.attrNames (hb.masApps or {}); '
            'homeAliases = hm.home.shellAliases or {}; '
            'zshAliases = (hm.programs.zsh or {}).shellAliases or {}; '
            'zshInit = (hm.programs.zsh or {}).initContent or ""; '
            '}'
        )
    else:
        root_attr = f".#homeConfigurations.{target_host}.config"
        eval_apply = (
            'hm: let '
            'mkPkg = p: { '
            'name = p.pname or p.name or "unknown"; '
            'version = p.version or ""; '
            'storePath = builtins.unsafeDiscardStringContext (toString p); '
            '}; '
            'in { '
            'hmPackages = map mkPkg (hm.home.packages or []); '
            'sysPackages = []; '
            'brews = []; '
            'casks = []; '
            'masApps = []; '
            'homeAliases = hm.home.shellAliases or {}; '
            'zshAliases = (hm.programs.zsh or {}).shellAliases or {}; '
            'zshInit = (hm.programs.zsh or {}).initContent or ""; '
            '}'
        )

    data = _run_json_cmd(["nix", "eval", "--json", root_attr, "--apply", eval_apply], cwd=repo)

    records: list[PackageRecord] = []
    seen_store_paths: set[str] = set()

    for item in data.get("hmPackages", []):
        sp = item["storePath"]
        if sp in seen_store_paths:
            continue
        seen_store_paths.add(sp)
        records.append(
            PackageRecord(
                name=item["name"],
                source="nix-home",
                version=item.get("version", ""),
                store_path=sp,
            )
        )

    for item in data.get("sysPackages", []):
        sp = item["storePath"]
        if sp in seen_store_paths:
            continue
        seen_store_paths.add(sp)
        records.append(
            PackageRecord(
                name=item["name"],
                source="nix-system",
                version=item.get("version", ""),
                store_path=sp,
            )
        )

    for brew_name in data.get("brews", []):
        records.append(PackageRecord(name=brew_name, source="brew", asset_kind="cli"))
    for cask_name in data.get("casks", []):
        records.append(PackageRecord(name=cask_name, source="cask", asset_kind="gui"))
    for mas_name in data.get("masApps", []):
        records.append(PackageRecord(name=mas_name, source="mas", asset_kind="gui"))

    aliases: dict[str, str] = {}
    for key in ("homeAliases", "zshAliases"):
        raw = data.get(key)
        if isinstance(raw, dict):
            aliases.update({k: v for k, v in raw.items() if isinstance(v, str)})

    init_content = data.get("zshInit") if isinstance(data.get("zshInit"), str) else ""
    return records, aliases, init_content


def inspect_nix_store_artifacts(records: list[PackageRecord], skip_sizes: bool = False) -> None:
    """Populate binaries, app paths, asset_kind, and Nix closure sizes for Nix packages."""
    nix_records = [r for r in records if r.source.startswith("nix-") and r.store_path]
    existing_paths = [r.store_path for r in nix_records if os.path.exists(r.store_path)]

    for r in nix_records:
        sp = Path(r.store_path)
        if not sp.exists():
            continue
        bins: list[str] = []
        bin_dir = sp / "bin"
        if bin_dir.is_dir():
            for entry in sorted(bin_dir.iterdir()):
                if entry.name.startswith("."):
                    continue
                if entry.is_file() or entry.is_symlink():
                    bins.append(entry.name)
        r.binaries = bins

        apps_dir = sp / "Applications"
        if apps_dir.is_dir():
            r.app_paths = [str(p) for p in sorted(apps_dir.glob("*.app"))]

        if r.binaries:
            r.asset_kind = "cli"
        elif r.app_paths:
            r.asset_kind = "gui"
        elif (sp / "share" / "fonts").is_dir() or "font" in r.name.lower():
            r.asset_kind = "font"
        elif (
            (sp / "share" / "zsh").is_dir()
            or (sp / "share" / "oh-my-zsh").is_dir()
            or "zsh" in r.name.lower()
            or "plugin" in r.name.lower()
        ):
            r.asset_kind = "shell-plugin"
        elif (sp / "lib").is_dir() or (sp / "include").is_dir():
            r.asset_kind = "library"
        else:
            r.asset_kind = "meta"

    if skip_sizes or not existing_paths:
        return

    # Single batched nix path-info -S --json call (chunked to avoid argv limits).
    chunk_size = 80
    size_map: dict[str, tuple[int | None, int | None]] = {}
    for i in range(0, len(existing_paths), chunk_size):
        chunk = existing_paths[i : i + chunk_size]
        try:
            data = _run_json_cmd(["nix", "path-info", "-S", "--json", *chunk], timeout=120)
            if isinstance(data, dict):
                for path_key, meta in data.items():
                    if isinstance(meta, dict):
                        size_map[path_key] = (meta.get("closureSize"), meta.get("narSize"))
            elif isinstance(data, list):
                for meta in data:
                    if isinstance(meta, dict) and "path" in meta:
                        size_map[meta["path"]] = (meta.get("closureSize"), meta.get("narSize"))
        except RuntimeError:
            continue

    for r in nix_records:
        if r.store_path in size_map:
            r.closure_bytes, r.self_bytes = size_map[r.store_path]


def _dir_size_bytes(path: Path) -> int | None:
    if not path.exists():
        return None
    proc = subprocess.run(
        ["du", "-sk", str(path)],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    if proc.returncode != 0 or not proc.stdout.strip():
        return None
    first = proc.stdout.strip().split()[0]
    return int(first) * 1024 if first.isdigit() else None


def inspect_homebrew_artifacts(
    records: list[PackageRecord],
    skip_sizes: bool = False,
) -> dict[str, list[str]]:
    """Populate binaries, app paths, sizes, and reverse deps for Homebrew brews & casks."""
    reverse_deps: dict[str, list[str]] = defaultdict(list)
    brew_records = [r for r in records if r.source == "brew"]
    cask_records = [r for r in records if r.source == "cask"]
    if not brew_records and not cask_records:
        return reverse_deps

    prefix_proc = subprocess.run(
        ["brew", "--prefix"],
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    if prefix_proc.returncode != 0:
        return reverse_deps
    brew_prefix = Path(prefix_proc.stdout.strip())

    if brew_records:
        try:
            info = _run_json_cmd(["brew", "info", "--formula", "--json=v2", "--installed"], timeout=60)
            formulae = {f["name"]: f for f in info.get("formulae", []) if isinstance(f, dict) and "name" in f}
        except RuntimeError:
            formulae = {}

        # Build reverse dependency map among installed formulae.
        for fname, fmeta in formulae.items():
            for dep in fmeta.get("dependencies", []):
                reverse_deps[dep].append(fname)

        for r in brew_records:
            short = r.name.split("/")[-1]
            meta = formulae.get(short) or formulae.get(r.name)
            if not meta:
                continue
            installed = meta.get("installed") or []
            if installed and isinstance(installed[0], dict):
                r.version = str(installed[0].get("version", ""))
                cellar_dir = brew_prefix / "Cellar" / short / r.version
                r.store_path = str(cellar_dir)
                bins: list[str] = []
                for sub in ("bin", "sbin"):
                    bdir = cellar_dir / sub
                    if bdir.is_dir():
                        for entry in sorted(bdir.iterdir()):
                            if not entry.name.startswith("."):
                                bins.append(entry.name)
                r.binaries = bins
                if not skip_sizes:
                    sz = _dir_size_bytes(cellar_dir)
                    r.self_bytes = sz
                    r.closure_bytes = sz

    if cask_records:
        try:
            info = _run_json_cmd(["brew", "info", "--cask", "--json=v2", "--installed"], timeout=60)
            casks = {c["token"]: c for c in info.get("casks", []) if isinstance(c, dict) and "token" in c}
        except RuntimeError:
            casks = {}

        for r in cask_records:
            short = r.name.split("/")[-1]
            meta = casks.get(short) or casks.get(r.name)
            if not meta:
                continue
            r.version = str(meta.get("installed") or meta.get("version") or "")
            apps: list[str] = []
            bins: list[str] = []
            for art in meta.get("artifacts", []):
                if not isinstance(art, dict):
                    continue
                if "app" in art:
                    target = art.get("target")
                    if isinstance(target, str) and os.path.exists(target):
                        apps.append(target)
                    else:
                        for item in art["app"]:
                            if isinstance(item, str):
                                for base in (Path("/Applications"), Path.home() / "Applications"):
                                    cand = base / item
                                    if cand.exists():
                                        apps.append(str(cand))
                for key in ("binary", "command_wrapper"):
                    if key in art:
                        val = art[key]
                        if isinstance(val, list) and val:
                            if isinstance(val[0], str):
                                bins.append(os.path.basename(val[0]))
                        tgt = art.get("target")
                        if isinstance(tgt, str):
                            bins.append(os.path.basename(tgt))
            r.app_paths = list(dict.fromkeys(apps))
            r.binaries = list(dict.fromkeys(bins))
            if not skip_sizes:
                total = 0
                for ap in r.app_paths:
                    sz = _dir_size_bytes(Path(ap))
                    if sz:
                        total += sz
                caskroom = brew_prefix / "Caskroom" / short
                if total == 0 and caskroom.exists():
                    sz = _dir_size_bytes(caskroom)
                    if sz:
                        total = sz
                if total > 0:
                    r.self_bytes = total
                    r.closure_bytes = total

    return reverse_deps


def inspect_macos_gui_usage(records: list[PackageRecord]) -> None:
    """Query macOS Spotlight metadata (mdls) for GUI .app bundles."""
    if platform.system() != "Darwin":
        return
    for r in records:
        if not r.app_paths:
            continue
        best_ts: int | None = None
        total_uses: int | None = None
        for app_path in r.app_paths:
            if not os.path.exists(app_path):
                continue
            proc = subprocess.run(
                [
                    "mdls",
                    "-name",
                    "kMDItemLastUsedDate",
                    "-name",
                    "kMDItemUseCount",
                    app_path,
                ],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            if proc.returncode != 0:
                continue
            for line in proc.stdout.splitlines():
                if "=" not in line:
                    continue
                k, v = [x.strip() for x in line.split("=", 1)]
                if v in {"(null)", ""}:
                    continue
                if k == "kMDItemLastUsedDate":
                    ts = _parse_mdls_date(v)
                    if ts is not None and (best_ts is None or ts > best_ts):
                        best_ts = ts
                elif k == "kMDItemUseCount" and v.isdigit():
                    total_uses = (total_uses or 0) + int(v)
        r.gui_last_used = best_ts
        r.gui_use_count = total_uses


def _parse_mdls_date(val: str) -> int | None:
    # Example: "2026-12-18 19:22:10 +0000"
    for fmt in ("%Y-%m-%d %H:%M:%S %z", "%Y-%m-%d %H:%M:%S"):
        try:
            d = dt.datetime.strptime(val, fmt)
            if d.tzinfo is None:
                d = d.replace(tzinfo=dt.timezone.utc)
            return int(d.timestamp())
        except ValueError:
            continue
    return None


def is_aggregator_store_path(store_path: str) -> bool:
    base = os.path.basename(store_path)
    return any(pat.search(base) for pat in AGGREGATOR_STORE_PATTERNS)


def find_nix_closure_referrers(records: list[PackageRecord]) -> dict[str, list[str]]:
    """Find non-aggregator Nix store paths referencing each package via batched closure inversion."""
    referrers_map: dict[str, list[str]] = {}
    target_paths = {
        r.store_path: r.name
        for r in records
        if r.source.startswith("nix-") and r.store_path and os.path.exists(r.store_path)
    }
    if not target_paths:
        return referrers_map

    active_roots: list[str] = []
    for cand in (
        Path("/run/current-system"),
        Path.home() / ".local" / "state" / "nix" / "profiles" / "home-manager",
        Path.home() / ".nix-profile",
    ):
        if cand.exists():
            try:
                active_roots.append(str(cand.resolve()))
            except OSError:
                pass
    if not active_roots:
        return referrers_map

    # Single batched closure query (`nix path-info -r --json`) instead of N `nix-store --referrers` calls.
    try:
        info = _run_json_cmd(["nix", "path-info", "-r", "--json", *active_roots], timeout=60)
    except RuntimeError:
        return referrers_map

    inverted: dict[str, list[str]] = defaultdict(list)
    items: Iterable[tuple[str, Any]]
    if isinstance(info, dict):
        items = info.items()
    elif isinstance(info, list):
        items = ((m.get("path", ""), m) for m in info if isinstance(m, dict))
    else:
        return referrers_map

    for src_path, meta in items:
        if not src_path or not isinstance(meta, dict):
            continue
        if is_aggregator_store_path(src_path):
            continue
        refs = meta.get("references") or []
        short_src = re.sub(r"^/nix/store/[a-z0-9]{32}-", "", src_path)
        for ref_path in refs:
            if ref_path == src_path or ref_path not in target_paths:
                continue
            pkg_name = target_paths[ref_path]
            if short_src != pkg_name and not short_src.startswith(f"{pkg_name}-"):
                inverted[ref_path].append(short_src)

    for path_key, refs in inverted.items():
        referrers_map[path_key] = sorted(set(refs))[:6]
    return referrers_map


def scan_repo_declarations_and_refs(
    repo: Path,
    records: list[PackageRecord],
    home: Path,
) -> dict[str, list[str]]:
    """Locate where packages are declared in Nix and where binaries are referenced in configs."""
    config_refs: dict[str, list[str]] = defaultdict(list)

    nix_files: list[tuple[str, str]] = []
    other_config_files: list[tuple[str, str]] = []

    for root, dirs, files in os.walk(repo):
        dirs[:] = [d for d in dirs if d not in SKIP_WALK_DIRS]
        for fname in files:
            p = Path(root) / fname
            rel = str(p.relative_to(repo))
            if rel.startswith("scripts/flake-audit/"):
                continue
            ext = p.suffix.lower()
            if ext not in {".nix", ".lua", ".sh", ".zsh", ".py", ".toml", ".conf", ".json", ".yml", ".yaml"}:
                continue
            try:
                if p.stat().st_size > 512_000:
                    continue
                txt = p.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            if ext == ".nix":
                nix_files.append((rel, txt))
            else:
                # Exclude test fixtures, starship prompt-theme icons, and static command catalog metadata.
                if (
                    rel in {"home/config/starship.toml", "modules/home/terminal/shell/cmds.py"}
                    or fname.startswith("test_")
                    or fname.endswith("_spec.lua")
                ):
                    continue
                other_config_files.append((rel, txt))

    # Inspect user macOS LaunchAgents and gnupg agent configs for runtime helpers (e.g. pinentry-mac).
    launch_dir = home / "Library" / "LaunchAgents"
    if launch_dir.is_dir():
        for plist in launch_dir.glob("*.plist"):
            try:
                txt = plist.read_text(encoding="utf-8", errors="replace")
                other_config_files.append((f"~/Library/LaunchAgents/{plist.name}", txt))
            except OSError:
                continue
    for gpg_conf in (
        home / ".gnupg" / "gpg-agent.conf",
        home / ".local" / "share" / "gnupg" / "gpg-agent.conf",
        home / ".config" / "gnupg" / "gpg-agent.conf",
    ):
        if gpg_conf.is_file():
            try:
                other_config_files.append((str(gpg_conf), gpg_conf.read_text(encoding="utf-8", errors="replace")))
            except OSError:
                continue

    for r in records:
        # 1. Declaration files in .nix
        decl_patterns = [
            re.compile(rf'(?<![A-Za-z0-9_-]){re.escape(r.name)}(?![A-Za-z0-9_-])'),
        ]
        # Handle common Nix attr differences (e.g. `ripgrep` vs `pkgs.ripgrep`, `python3` vs `python313`)
        short_base = re.sub(r"-\d[\d.]*$", "", r.name)
        if short_base != r.name:
            decl_patterns.append(re.compile(rf'(?<![A-Za-z0-9_-]){re.escape(short_base)}(?![A-Za-z0-9_-])'))

        decls: list[str] = []
        for rel, txt in nix_files:
            if any(pat.search(txt) for pat in decl_patterns):
                decls.append(rel)
        r.declared_in = decls[:5]

        # 2. Functional config references in non-Nix config files (nvim, mcp, launchd, scripts)
        probe_names = set(r.binaries) | {r.name}
        # Avoid matching tiny 1-2 char binary names (like `[`, `w`, `tr`, `vi`) in arbitrary text.
        probe_names = {n for n in probe_names if len(n) >= 3 and n not in SHELL_BUILTINS}
        if not probe_names:
            continue
        combined_pat = re.compile(
            r'(?<![A-Za-z0-9_/-])(?:' + "|".join(re.escape(n) for n in sorted(probe_names)) + r')(?![A-Za-z0-9_-])'
        )
        matched_files: list[str] = []
        for rel, txt in other_config_files:
            if combined_pat.search(txt):
                matched_files.append(rel)
        if matched_files:
            config_refs[r.name] = matched_files[:5]

    return config_refs


def classify_packages(
    records: list[PackageRecord],
    shell_stats: dict[str, CommandStats],
    agent_stats: dict[str, CommandStats],
    alias_func_map: dict[str, set[str]],
    nix_referrers: dict[str, list[str]],
    brew_rev_deps: dict[str, list[str]],
    config_refs: dict[str, list[str]],
    now_ts: int,
    stale_days: int,
) -> None:
    """Populate usage metrics and classify every package record."""
    stale_cutoff = now_ts - stale_days * 86400

    # Pre-compute indirect hits from aliases/functions that were actually invoked in shell history.
    indirect_via_trigger: dict[str, list[tuple[str, int, int | None]]] = defaultdict(list)
    for trigger, targets in alias_func_map.items():
        st = shell_stats.get(trigger)
        if not st or st.hits == 0:
            continue
        for target in targets:
            indirect_via_trigger[target].append((trigger, st.hits, st.last_used))

    # First pass: direct shell hits, agent hits, alias/function hits, Nix referrers, config refs.
    for r in records:
        cand_cmds = list(dict.fromkeys(r.binaries if r.binaries else [r.name]))
        days_union: set[str] = set()
        shells_union: set[str] = set()

        for bin_name in cand_cmds:
            st = shell_stats.get(bin_name)
            if st and st.hits > 0:
                r.direct_hits += st.hits
                r.matched_binaries[bin_name] = st.hits
                days_union.update(st.active_days)
                shells_union.update(st.shells)
                if st.last_used is not None and (r.direct_last_used is None or st.last_used > r.direct_last_used):
                    r.direct_last_used = st.last_used

            ast = agent_stats.get(bin_name)
            if ast and ast.hits > 0:
                r.agent_hits += ast.hits
                if ast.last_used is not None and (r.agent_last_used is None or ast.last_used > r.agent_last_used):
                    r.agent_last_used = ast.last_used

            for trig, hits, _lts in indirect_via_trigger.get(bin_name, []):
                r.indirect_hits += hits
                r.indirect_refs.append(f"alias/fn:{trig} ({hits}x)")

        r.direct_active_days = len(days_union)
        r.direct_shells = sorted(shells_union)

        if r.store_path and r.store_path in nix_referrers:
            for ref in nix_referrers[r.store_path]:
                r.indirect_refs.append(f"nix-referrer:{ref}")

        for cfg_file in config_refs.get(r.name, []):
            r.indirect_refs.append(f"config:{cfg_file}")

        if r.agent_hits > 0:
            r.indirect_refs.append(f"agent-tools ({r.agent_hits}x)")

        r.indirect_refs = list(dict.fromkeys(r.indirect_refs))

    # Second pass: propagate Homebrew reverse dependencies from used formulae.
    used_brews = {
        r.name.split("/")[-1]
        for r in records
        if r.source == "brew" and (r.direct_hits > 0 or r.indirect_refs)
    }
    for r in records:
        if r.source != "brew":
            continue
        short = r.name.split("/")[-1]
        for parent in brew_rev_deps.get(short, []):
            if parent in used_brews:
                ref = f"brew-dep-of:{parent}"
                if ref not in r.indirect_refs:
                    r.indirect_refs.append(ref)

    # Final classification pass.
    for r in records:
        if r.name in SYSTEM_INJECTED_PACKAGES and not r.declared_in:
            r.asset_kind = "system-builtin"

        has_recent_direct = r.direct_hits > 0 and (
            r.direct_last_used is None or r.direct_last_used >= stale_cutoff
        )
        has_stale_direct = r.direct_hits > 0 and (
            r.direct_last_used is not None and r.direct_last_used < stale_cutoff
        )
        has_recent_gui = r.gui_last_used is not None and r.gui_last_used >= stale_cutoff
        has_stale_gui = r.gui_last_used is not None and r.gui_last_used < stale_cutoff

        if has_recent_direct:
            r.classification = "DIRECTLY_USED"
        elif r.asset_kind in {"font", "shell-plugin", "library", "system-builtin"}:
            r.classification = "GUI_OR_SYSTEM"
        elif r.asset_kind == "gui" and has_recent_gui:
            r.classification = "GUI_OR_SYSTEM"
        elif r.indirect_refs:
            r.classification = "INDIRECTLY_USED"
        elif has_stale_direct or has_stale_gui:
            r.classification = "STALE_USED"
        else:
            r.classification = "BLOAT_CANDIDATE"


def find_duplicate_packages(records: list[PackageRecord]) -> list[dict[str, Any]]:
    """Detect tools installed redundantly across both Nix and Homebrew."""
    by_bin: dict[str, list[PackageRecord]] = defaultdict(list)
    for r in records:
        if not r.binaries:
            continue
        for b in r.binaries:
            if len(b) >= 2:
                by_bin[b].append(r)

    seen_pairs: dict[tuple[str, ...], list[str]] = defaultdict(list)
    for b, recs in by_bin.items():
        sources = {r.source for r in recs}
        has_nix = any(s.startswith("nix-") for s in sources)
        has_brew = any(s in {"brew", "cask"} for s in sources)
        if has_nix and has_brew:
            key = tuple(sorted(f"{r.name} ({r.source})" for r in recs))
            seen_pairs[key].append(b)

    dups: list[dict[str, Any]] = []
    for pkg_pair, bins in sorted(seen_pairs.items()):
        dups.append({"packages": list(pkg_pair), "shared_binaries": sorted(set(bins))})
    return dups


def compute_unmanaged_commands(
    records: list[PackageRecord],
    shell_stats: dict[str, CommandStats],
    aliases: dict[str, str],
    functions: dict[str, list[str]],
    top_n: int = 25,
) -> list[dict[str, Any]]:
    """Return top frequently used commands not provided by any flake package."""
    managed_bins: set[str] = set(aliases.keys()) | set(functions.keys()) | set(SHELL_BUILTINS)
    for r in records:
        managed_bins.add(r.name)
        managed_bins.update(r.binaries)

    rows: list[dict[str, Any]] = []
    for cmd, st in shell_stats.items():
        if cmd in managed_bins:
            continue
        if cmd.startswith("git-"):
            continue
        rows.append(
            {
                "command": cmd,
                "hits": st.hits,
                "active_days": len(st.active_days),
                "last_used": _fmt_ts(st.last_used),
                "shells": sorted(st.shells),
            }
        )
    rows.sort(key=lambda x: (-x["hits"], x["command"]))
    return rows[:top_n]


def _fmt_mib(nbytes: int | None) -> str:
    if nbytes is None:
        return "—"
    return f"{nbytes / (1024 * 1024):.1f}"


def _fmt_ts(ts: int | None) -> str:
    if ts is None:
        return "—"
    return dt.datetime.fromtimestamp(ts, tz=dt.timezone.utc).strftime("%Y-%m-%d")


def render_markdown(
    records: list[PackageRecord],
    history_meta: dict[str, Any],
    unmanaged: list[dict[str, Any]],
    duplicates: list[dict[str, Any]] | None = None,
    category: str = "all",
    stale_days: int = 90,
    claude_audit: dict[str, Any] | None = None,
) -> str:
    lines: list[str] = []
    lines.append("# Flake Package Usage Audit")
    lines.append("")

    # Summary
    by_cls: dict[str, list[PackageRecord]] = defaultdict(list)
    for r in records:
        by_cls[r.classification].append(r)

    lines.append("## Summary")
    lines.append("")
    lines.append(f"- **Audited packages**: `{len(records)}`")
    lines.append(
        f"- **Shell history entries**: `{history_meta['shell_entries']}` "
        f"(date range: `{history_meta['date_range']}`, shells: `{', '.join(history_meta['shells']) or 'none'}`)"
    )
    if history_meta.get("agent_entries", 0) > 0:
        lines.append(f"- **Agent tool commands scanned**: `{history_meta['agent_entries']}`")
    lines.append(f"- **Stale threshold**: `{stale_days}` days")
    lines.append("")
    lines.append("| Classification | Count | Summed Closure Size (MiB) |")
    lines.append("|---|---:|---:|")
    order = ["BLOAT_CANDIDATE", "STALE_USED", "INDIRECTLY_USED", "DIRECTLY_USED", "GUI_OR_SYSTEM"]
    for cls in order:
        items = by_cls.get(cls, [])
        total_b = sum(r.closure_bytes or 0 for r in items)
        lines.append(f"| `{cls}` | {len(items)} | {_fmt_mib(total_b)} |")
    lines.append("")

    def sort_bloat(items: list[PackageRecord]) -> list[PackageRecord]:
        return sorted(items, key=lambda r: (-(r.closure_bytes or 0), r.name))

    if category in {"all", "bloat"}:
        bloat = sort_bloat(by_cls.get("BLOAT_CANDIDATE", []))
        lines.append(f"## Bloat Candidates ({len(bloat)})")
        lines.append("")
        if not bloat:
            lines.append("No unused bloat candidates detected.")
        else:
            lines.append("| Package | Source | Kind | Binaries | Closure MiB | Declared In |")
            lines.append("|---|---|---|---|---:|---|")
            for r in bloat:
                bins = ", ".join(f"`{b}`" for b in r.binaries[:4])
                if len(r.binaries) > 4:
                    bins += f" (+{len(r.binaries) - 4})"
                decls = ", ".join(f"`{d}`" for d in r.declared_in[:2]) or "—"
                lines.append(
                    f"| `{r.name}` | `{r.source}` | `{r.asset_kind}` | {bins or '—'} | {_fmt_mib(r.closure_bytes)} | {decls} |"
                )
        lines.append("")

    if category in {"all", "stale"}:
        stale = sort_bloat(by_cls.get("STALE_USED", []))
        lines.append(f"## Stale Packages (> {stale_days}d since last use: {len(stale)})")
        lines.append("")
        if not stale:
            lines.append("No stale packages detected.")
        else:
            lines.append("| Package | Source | Shell Hits | Last Used | GUI Last Used | Closure MiB | Declared In |")
            lines.append("|---|---|---:|---|---|---:|---|")
            for r in stale:
                decls = ", ".join(f"`{d}`" for d in r.declared_in[:2]) or "—"
                lines.append(
                    f"| `{r.name}` | `{r.source}` | {r.direct_hits} | {_fmt_ts(r.direct_last_used)} | {_fmt_ts(r.gui_last_used)} | {_fmt_mib(r.closure_bytes)} | {decls} |"
                )
        lines.append("")

    if category in {"all", "indirect"}:
        indirect = sort_bloat(by_cls.get("INDIRECTLY_USED", []))
        lines.append(f"## Indirectly Used Packages ({len(indirect)})")
        lines.append("")
        if not indirect:
            lines.append("No indirectly-only packages detected.")
        else:
            lines.append("| Package | Source | Agent Hits | Indirect Evidence | Closure MiB |")
            lines.append("|---|---|---:|---|---:|")
            for r in indirect:
                ev = ", ".join(f"`{e}`" for e in r.indirect_refs[:4])
                if len(r.indirect_refs) > 4:
                    ev += f" (+{len(r.indirect_refs) - 4})"
                lines.append(
                    f"| `{r.name}` | `{r.source}` | {r.agent_hits} | {ev} | {_fmt_mib(r.closure_bytes)} |"
                )
        lines.append("")

    if category in {"all", "direct"}:
        direct = sorted(
            by_cls.get("DIRECTLY_USED", []),
            key=lambda r: (-r.direct_hits, -(r.direct_last_used or 0), r.name),
        )
        lines.append(f"## Directly Used Packages ({len(direct)})")
        lines.append("")
        if direct:
            lines.append("| Package | Source | Shell Hits | Active Days | Last Used | Agent Hits | Closure MiB |")
            lines.append("|---|---|---:|---:|---|---:|---:|")
            for r in direct:
                lines.append(
                    f"| `{r.name}` | `{r.source}` | {r.direct_hits} | {r.direct_active_days} | {_fmt_ts(r.direct_last_used)} | {r.agent_hits} | {_fmt_mib(r.closure_bytes)} |"
                )
        lines.append("")

    if category in {"all", "gui"}:
        gui_sys = sort_bloat(by_cls.get("GUI_OR_SYSTEM", []))
        lines.append(f"## GUI Apps, Fonts, Plugins & Libraries ({len(gui_sys)})")
        lines.append("")
        if gui_sys:
            lines.append("| Package | Source | Kind | GUI Last Used | GUI Opens | Closure MiB |")
            lines.append("|---|---|---|---|---:|---:|")
            for r in gui_sys:
                opens = str(r.gui_use_count) if r.gui_use_count is not None else "—"
                lines.append(
                    f"| `{r.name}` | `{r.source}` | `{r.asset_kind}` | {_fmt_ts(r.gui_last_used)} | {opens} | {_fmt_mib(r.closure_bytes)} |"
                )
        lines.append("")

    if category in {"all", "bloat"} and duplicates:
        lines.append(f"## Duplicate Installations (Nix + Homebrew: {len(duplicates)})")
        lines.append("")
        lines.append("| Conflicting Packages | Shared Binaries |")
        lines.append("|---|---|")
        for d in duplicates:
            pkgs_str = ", ".join(f"`{p}`" for p in d["packages"])
            bins_str = ", ".join(f"`{b}`" for b in d["shared_binaries"][:5])
            lines.append(f"| {pkgs_str} | {bins_str} |")
        lines.append("")

    if category == "all" and unmanaged:
        lines.append(f"## Top Unmanaged Commands (Not Provided by Flake Packages: Top {len(unmanaged)})")
        lines.append("")
        lines.append("| Command | Shell Hits | Active Days | Last Used | Shells |")
        lines.append("|---|---:|---:|---|---|")
        for u in unmanaged:
            lines.append(
                f"| `{u['command']}` | {u['hits']} | {u['active_days']} | {u['last_used']} | `{', '.join(u['shells'])}` |"
            )
        lines.append("")

    if claude_audit is not None and category in {"all", "claude"}:
        lines.append(render_claude_audit_markdown(claude_audit))

    return "\n".join(lines)


CLAUDE_ENV_ASSIGN_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)=(.*)$")
CLAUDE_CREDENTIAL_KEY_RE = re.compile(
    r"(?:^|_)(?:PASSWORD|PASSWD|PASSPHRASE|SECRET|TOKEN|ACCESS_KEY|SECRET_KEY|API_KEY|APIKEY|AUTH_TOKEN|PRIVATE_KEY|PGPASSWORD)(?:$|_)",
    re.IGNORECASE,
)
CLAUDE_URI_CRED_RE = re.compile(r"[a-z0-9+.-]+://[^/\s:@]+:[^/\s@]+@", re.IGNORECASE)
CLAUDE_SAFE_ALLOW_ENV = frozenset(
    {
        "CARGO_TERM_COLOR",
        "CGO_ENABLED",
        "CI",
        "FORCE_COLOR",
        "GOARCH",
        "GOOS",
        "NODE_ENV",
        "NO_COLOR",
        "PYTHONDONTWRITEBYTECODE",
        "PYTHONUNBUFFERED",
        "RUST_BACKTRACE",
        "RUST_LOG",
        "TERM",
        "TZ",
    }
)


@dataclasses.dataclass
class ClaudeRuleIssue:
    path: str
    tier: str
    kind: str
    rule_preview: str
    is_local_file: bool


def redact_rule_secrets(rule: str) -> str:
    redacted = CLAUDE_URI_CRED_RE.sub("<scheme>://<redacted>@", rule)

    def _mask_token(tok: str) -> str:
        m = CLAUDE_ENV_ASSIGN_RE.match(tok)
        if m and CLAUDE_CREDENTIAL_KEY_RE.search(m.group(1)):
            return f"{m.group(1)}=<redacted>"
        return tok

    if redacted.startswith("Bash(") and redacted.endswith(")"):
        inner = redacted[5:-1]
        toks = inner.split(" ")
        masked = [_mask_token(t) for t in toks]
        redacted = f"Bash({' '.join(masked)})"
    if len(redacted) > 140:
        redacted = redacted[:137] + "..."
    return redacted.replace("\n", "\\n")


def _strip_claude_leading_env(cmd: str, only_safe: bool) -> str:
    toks = cmd.split(" ")
    idx = 0
    while idx < len(toks):
        m = CLAUDE_ENV_ASSIGN_RE.match(toks[idx])
        if not m:
            break
        if only_safe and m.group(1) not in CLAUDE_SAFE_ALLOW_ENV:
            break
        idx += 1
    return " ".join(toks[idx:]) if idx < len(toks) else cmd


def is_redundant_with_profile_permissions(rule: str, profile_perms: dict[str, Any] | None) -> bool:
    if not profile_perms or not isinstance(profile_perms, dict):
        return False
    allow_list = profile_perms.get("allow", [])
    ask_list = profile_perms.get("ask", [])
    deny_list = profile_perms.get("deny", [])
    if rule in allow_list:
        return True
    if rule.startswith("mcp__"):
        for pat in deny_list:
            if pat.startswith("mcp__") and fnmatch_case(rule, pat):
                return False
        for pat in ask_list:
            if pat.startswith("mcp__") and fnmatch_case(rule, pat):
                return False
        return any(pat.startswith("mcp__") and fnmatch_case(rule, pat) for pat in allow_list)
    if rule.startswith("Bash(") and rule.endswith(")"):
        cmd = rule[5:-1]
        if any(op in cmd for op in ("*", "&&", "||", ";", "|", "\n", "`", "$(")):
            return False
        stripped_any = _strip_claude_leading_env(cmd, only_safe=False)
        stripped_safe = _strip_claude_leading_env(cmd, only_safe=True)
        for tier, rules in (("deny", deny_list), ("ask", ask_list), ("allow", allow_list)):
            candidates = {cmd, stripped_safe} if tier == "allow" else {cmd, stripped_any}
            for pat_rule in rules:
                if pat_rule.startswith("Bash(") and pat_rule.endswith(")"):
                    pat = pat_rule[5:-1]
                    if any(fnmatch_case(c, pat) for c in candidates):
                        return tier == "allow"
    return False


def fnmatch_case(value: str, pattern: str) -> bool:
    import fnmatch

    return fnmatch.fnmatchcase(value, pattern)


def classify_claude_rule_issues(
    rule: str,
    tier: str,
    is_local_file: bool,
    profile_perms: dict[str, Any] | None = None,
) -> list[str]:
    kinds: list[str] = []
    if not isinstance(rule, str):
        return ["non_string_rule"]
    if ":*" in rule:
        kinds.append("legacy_colon_star")
    if "\\(" in rule or "\\)" in rule:
        kinds.append("ambiguous_escaped_parens")
    if CLAUDE_URI_CRED_RE.search(rule):
        kinds.append("inline_credential")

    if rule.startswith("Bash(") and rule.endswith(")"):
        inner = rule[5:-1]
        toks = inner.split(" ")
        idx = 0
        while idx < len(toks):
            m = CLAUDE_ENV_ASSIGN_RE.match(toks[idx])
            if not m:
                break
            key, val = m.group(1), m.group(2)
            if "*" in val and tier == "allow":
                kinds.append("env_wildcard_value")
            if CLAUDE_CREDENTIAL_KEY_RE.search(key) and val and val != "*":
                kinds.append("inline_credential")
            idx += 1

        rest = " ".join(toks[idx:])
        if tier == "allow":
            stripped = rest[:-2] if rest.endswith(" *") else (rest[:-1] if rest.endswith("*") else rest)
            if "*" in stripped and not is_local_file:
                kinds.append("mid_command_wildcard")
            elif "*" in stripped and is_local_file:
                # Flag option wildcards (e.g. --profile * or --flag=*) in local files too
                if re.search(r"--[A-Za-z0-9_-]+(?:=|\s+)\*", stripped):
                    kinds.append("mid_command_wildcard")
            first_bin = toks[idx] if idx < len(toks) else ""
            if first_bin == "rm" and ("*" in rest or "-rf" in toks[idx:] or "-f" in toks[idx:]):
                kinds.append("destructive_rm_allow")
            if is_local_file and (
                "\n" in inner
                or len(inner) > 160
                or any(sep in inner for sep in (" && ", " || ", "; ", " | "))
            ):
                kinds.append("compound_one_off_command")

    if tier == "allow" and is_local_file and is_redundant_with_profile_permissions(rule, profile_perms):
        kinds.append("redundant_with_profile")

    # Deduplicate while preserving order
    deduped: list[str] = []
    for k in kinds:
        if k not in deduped:
            deduped.append(k)
    return deduped


def discover_claude_settings_files(home: Path) -> list[Path]:
    candidates: list[Path] = [
        home / ".claude" / "settings.json",
        home / ".claude" / "settings.local.json",
        home / ".config" / "claude" / "settings.json",
        home / ".config" / "claude-secondary" / "settings.json",
    ]
    profiles_root = home / ".config" / "profiles"
    if profiles_root.is_dir():
        candidates.extend(sorted(profiles_root.glob("*/claude/settings.json")))
        candidates.extend(sorted(profiles_root.glob("*/permissions.local.json")))
    projects_root = home / "projects"
    if projects_root.is_dir():
        for depth_glob in (
            "*/.claude/settings.json",
            "*/.claude/settings.local.json",
            "*/*/.claude/settings.json",
            "*/*/.claude/settings.local.json",
        ):
            candidates.extend(sorted(projects_root.glob(depth_glob)))

    seen: set[str] = set()
    result: list[Path] = []
    for p in candidates:
        if not p.is_file():
            continue
        key = str(p)
        if key not in seen:
            seen.add(key)
            result.append(p)
    return result


def _load_profile_perms_for_path(path: Path, home: Path) -> dict[str, Any] | None:
    arro_root = home / "projects" / "arro"
    try:
        is_arro = path.resolve().is_relative_to(arro_root.resolve()) if arro_root.exists() else False
    except ValueError:
        is_arro = False
    cfg_file = (
        home / ".config" / "claude-secondary" / "settings.json"
        if is_arro
        else home / ".claude" / "settings.json"
    )
    if cfg_file.is_file():
        try:
            doc = json.loads(cfg_file.read_text(encoding="utf-8"))
            perms = doc.get("permissions")
            if isinstance(perms, dict):
                return perms
        except (OSError, json.JSONDecodeError):
            return None
    return None


def audit_all_claude_settings(
    home: Path,
    files: list[Path] | None = None,
    profile_perms_override: dict[str, Any] | None = None,
) -> dict[str, Any]:
    targets = files if files is not None else discover_claude_settings_files(home)
    issues: list[ClaudeRuleIssue] = []
    files_scanned = 0
    parse_errors: list[dict[str, str]] = []

    for path in targets:
        files_scanned += 1
        is_local = path.name.endswith(".local.json")
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            parse_errors.append({"path": str(path), "error": str(exc)})
            continue
        if not isinstance(doc, dict):
            continue
        perms = doc.get("permissions", doc if path.name == "permissions.local.json" else None)
        if not isinstance(perms, dict):
            continue
        prof_perms = (
            profile_perms_override
            if profile_perms_override is not None
            else (_load_profile_perms_for_path(path, home) if is_local else None)
        )
        for tier in ("allow", "ask", "deny"):
            rules = perms.get(tier, [])
            if not isinstance(rules, list):
                continue
            for rule in rules:
                rule_kinds = classify_claude_rule_issues(
                    rule, tier=tier, is_local_file=is_local, profile_perms=prof_perms
                )
                for kind in rule_kinds:
                    issues.append(
                        ClaudeRuleIssue(
                            path=str(path),
                            tier=tier,
                            kind=kind,
                            rule_preview=redact_rule_secrets(str(rule)),
                            is_local_file=is_local,
                        )
                    )

    by_kind = dict(Counter(i.kind for i in issues))
    by_file = dict(Counter(i.path for i in issues))
    return {
        "files_scanned": files_scanned,
        "issue_count": len(issues),
        "by_kind": by_kind,
        "by_file": by_file,
        "parse_errors": parse_errors,
        "issues": [dataclasses.asdict(i) for i in issues],
    }


PRUNABLE_LOCAL_ISSUE_KINDS = frozenset(
    {
        "ambiguous_escaped_parens",
        "compound_one_off_command",
        "destructive_rm_allow",
        "env_wildcard_value",
        "inline_credential",
        "legacy_colon_star",
        "mid_command_wildcard",
        "redundant_with_profile",
    }
)


def sanitize_claude_local_settings(
    home: Path,
    files: list[Path] | None = None,
    profile_perms_override: dict[str, Any] | None = None,
    apply: bool = False,
    backup_root: Path | None = None,
) -> dict[str, Any]:
    targets = [
        p
        for p in (files if files is not None else discover_claude_settings_files(home))
        if p.name == "settings.local.json"
    ]
    ts = dt.datetime.now(tz=dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    b_root = backup_root or (home / ".local" / "state" / "claude-settings-audit" / "backups" / ts)
    file_reports: list[dict[str, Any]] = []
    total_removed = 0

    for path in targets:
        try:
            raw_text = path.read_text(encoding="utf-8")
            doc = json.loads(raw_text)
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(doc, dict) or not isinstance(doc.get("permissions"), dict):
            continue
        perms = doc["permissions"]
        allow_rules = perms.get("allow")
        if not isinstance(allow_rules, list):
            continue

        prof_perms = (
            profile_perms_override
            if profile_perms_override is not None
            else _load_profile_perms_for_path(path, home)
        )
        kept: list[str] = []
        removed_reasons: Counter[str] = Counter()
        seen_kept: set[str] = set()

        for rule in allow_rules:
            if not isinstance(rule, str):
                removed_reasons["non_string_rule"] += 1
                continue
            kinds = classify_claude_rule_issues(
                rule, tier="allow", is_local_file=True, profile_perms=prof_perms
            )
            prunable = [k for k in kinds if k in PRUNABLE_LOCAL_ISSUE_KINDS]
            if prunable:
                for k in prunable:
                    removed_reasons[k] += 1
            else:
                if rule not in seen_kept:
                    kept.append(rule)
                    seen_kept.add(rule)

        removed_count = len(allow_rules) - len(kept)
        if removed_count <= 0:
            continue
        total_removed += removed_count
        backup_file: str | None = None

        if apply:
            rel_parts = path.resolve().parts[1:]
            dest_backup = b_root.joinpath(*rel_parts)
            dest_backup.parent.mkdir(parents=True, exist_ok=True)
            dest_backup.write_text(raw_text, encoding="utf-8")
            dest_backup.chmod(0o600)
            backup_file = str(dest_backup)

            new_doc = dict(doc)
            new_perms = dict(perms)
            new_perms["allow"] = kept
            new_doc["permissions"] = new_perms
            tmp = path.with_name(".settings.local.json.tmp")
            tmp.write_text(json.dumps(new_doc, indent=2) + "\n", encoding="utf-8")
            tmp.chmod(0o600)
            tmp.replace(path)

        file_reports.append(
            {
                "path": str(path),
                "before_allow": len(allow_rules),
                "after_allow": len(kept),
                "removed": removed_count,
                "reasons": dict(removed_reasons),
                "backup": backup_file,
            }
        )

    return {
        "applied": apply,
        "backup_root": str(b_root) if (apply and total_removed > 0) else None,
        "files_modified": len(file_reports),
        "total_rules_removed": total_removed,
        "files": file_reports,
    }


def render_claude_audit_markdown(claude_audit: dict[str, Any]) -> str:
    lines: list[str] = []
    lines.append(
        f"## Claude Settings Hygiene ({claude_audit['issue_count']} findings across {claude_audit['files_scanned']} files)"
    )
    lines.append("")
    if claude_audit["issue_count"] == 0 and not claude_audit["parse_errors"]:
        lines.append("No Claude permission rule warnings, credential leaks, or local sprawl detected.")
        lines.append("")
        return "\n".join(lines)

    if claude_audit["by_kind"]:
        lines.append("| Finding Kind | Count |")
        lines.append("|---|---:|")
        for kind, count in sorted(claude_audit["by_kind"].items(), key=lambda kv: (-kv[1], kv[0])):
            lines.append(f"| `{kind}` | {count} |")
        lines.append("")

    if claude_audit["by_file"]:
        lines.append("| Settings File | Findings |")
        lines.append("|---|---:|")
        for fpath, count in sorted(claude_audit["by_file"].items(), key=lambda kv: (-kv[1], kv[0])):
            lines.append(f"| `{fpath}` | {count} |")
        lines.append("")

    non_redundant = [i for i in claude_audit["issues"] if i["kind"] != "redundant_with_profile"]
    if non_redundant:
        lines.append("### Sample Actionable Rule Findings (Redacted)")
        lines.append("")
        lines.append("| File | Tier | Kind | Rule Preview |")
        lines.append("|---|---|---|---|")
        for item in non_redundant[:40]:
            safe_rule = item["rule_preview"].replace("|", "\\|").replace("`", "'")
            lines.append(f"| `{item['path']}` | `{item['tier']}` | `{item['kind']}` | `{safe_rule}` |")
        lines.append("")

    return "\n".join(lines)


def render_json(
    records: list[PackageRecord],
    history_meta: dict[str, Any],
    unmanaged: list[dict[str, Any]],
    duplicates: list[dict[str, Any]] | None = None,
    claude_audit: dict[str, Any] | None = None,
) -> str:
    payload: dict[str, Any] = {
        "history": history_meta,
        "summary": dict(Counter(r.classification for r in records)),
        "duplicates": duplicates or [],
        "packages": [dataclasses.asdict(r) for r in records],
        "unmanaged_commands": unmanaged,
    }
    if claude_audit is not None:
        payload["claude_settings_audit"] = claude_audit
    return json.dumps(payload, indent=2, sort_keys=True)


def render_csv(records: list[PackageRecord]) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "name",
            "source",
            "version",
            "asset_kind",
            "classification",
            "direct_hits",
            "direct_active_days",
            "direct_last_used",
            "agent_hits",
            "indirect_hits",
            "gui_last_used",
            "gui_use_count",
            "closure_mib",
            "binaries",
            "indirect_refs",
            "declared_in",
        ]
    )
    for r in sorted(records, key=lambda x: (x.classification, -(x.closure_bytes or 0), x.name)):
        writer.writerow(
            [
                r.name,
                r.source,
                r.version,
                r.asset_kind,
                r.classification,
                r.direct_hits,
                r.direct_active_days,
                _fmt_ts(r.direct_last_used),
                r.agent_hits,
                r.indirect_hits,
                _fmt_ts(r.gui_last_used),
                r.gui_use_count if r.gui_use_count is not None else "",
                round(r.closure_bytes / (1024 * 1024), 2) if r.closure_bytes is not None else "",
                " ".join(r.binaries),
                "; ".join(r.indirect_refs),
                "; ".join(r.declared_in),
            ]
        )
    return buf.getvalue()


def parse_since_arg(val: str | None, now_ts: int) -> int | None:
    if not val:
        return None
    if val.isdigit():
        return now_ts - int(val) * 86400
    d = dt.datetime.strptime(val, "%Y-%m-%d").replace(tzinfo=dt.timezone.utc)
    return int(d.timestamp())


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="flake-audit",
        description="Audit flake-installed packages against multi-shell usage metrics and indirect references.",
    )
    p.add_argument(
        "--repo",
        type=Path,
        default=Path.cwd(),
        help="Path to the dotfiles flake repository (default: current directory)",
    )
    p.add_argument(
        "--host",
        type=str,
        default=None,
        help="Target host configuration name (default: macbook-personal on Darwin, wsl-debian-personal on Linux)",
    )
    p.add_argument(
        "--config-kind",
        choices=("darwinConfigurations", "homeConfigurations"),
        default=None,
        help="Override flake configuration output kind",
    )
    p.add_argument(
        "--user",
        type=str,
        default=None,
        help="Target Home-Manager username (default: $USER)",
    )
    p.add_argument(
        "--format",
        choices=("markdown", "json", "csv"),
        default="markdown",
        help="Output report format (default: markdown)",
    )
    p.add_argument(
        "--category",
        choices=("all", "bloat", "stale", "indirect", "direct", "gui", "claude"),
        default="all",
        help="Filter Markdown report sections (default: all)",
    )
    p.add_argument(
        "--claude-only",
        action="store_true",
        help="Run only the Claude settings permission/hygiene audit (skips Nix and Homebrew evaluation)",
    )
    p.add_argument(
        "--sanitize-claude-local",
        action="store_true",
        help="Prune unsafe, credential-bearing, malformed, and redundant entries from .claude/settings.local.json files (dry-run unless --apply is set)",
    )
    p.add_argument(
        "--apply",
        action="store_true",
        help="Write changes (with mode-0600 backups) when --sanitize-claude-local is specified",
    )
    p.add_argument(
        "--stale-days",
        type=int,
        default=90,
        help="Days without direct/GUI use before a previously used package is classified STALE_USED (default: 90)",
    )
    p.add_argument(
        "--since",
        type=str,
        default=None,
        help="Only include timestamped history entries from the last N days or since YYYY-MM-DD",
    )
    agent_group = p.add_mutually_exclusive_group()
    agent_group.add_argument(
        "--include-agent-history",
        dest="include_agent_history",
        action="store_true",
        default=True,
        help="Include local coding-agent shell tool calls in a separate agent_hits column (default: enabled)",
    )
    agent_group.add_argument(
        "--no-agent-history",
        dest="include_agent_history",
        action="store_false",
        help="Exclude local coding-agent shell tool calls",
    )
    p.add_argument(
        "--skip-sizes",
        action="store_true",
        help="Skip Nix closure size and Homebrew du calculations for faster runs",
    )
    p.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Write report to a file instead of stdout",
    )
    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    home = Path.home()
    if args.claude_only or args.sanitize_claude_local:
        audit_res = audit_all_claude_settings(home)
        sanitize_res = (
            sanitize_claude_local_settings(home, apply=args.apply)
            if args.sanitize_claude_local
            else None
        )
        if args.format == "json":
            payload: dict[str, Any] = {"claude_settings_audit": audit_res}
            if sanitize_res is not None:
                payload["claude_local_sanitization"] = sanitize_res
            output_text = json.dumps(payload, indent=2, sort_keys=True)
        else:
            parts = [render_claude_audit_markdown(audit_res)]
            if sanitize_res is not None:
                mode = "Applied" if sanitize_res["applied"] else "Dry-Run"
                parts.append(
                    f"## Claude `settings.local.json` Sanitization ({mode}: "
                    f"{sanitize_res['total_rules_removed']} rules across {sanitize_res['files_modified']} files)\n"
                )
                if sanitize_res["backup_root"]:
                    parts.append(f"- Backup directory: `{sanitize_res['backup_root']}`\n")
                if sanitize_res["files"]:
                    parts.append("| File | Before | After | Removed | Breakdown |")
                    parts.append("|---|---:|---:|---:|---|")
                    for item in sanitize_res["files"]:
                        reasons = ", ".join(f"`{k}`={v}" for k, v in sorted(item["reasons"].items()))
                        parts.append(
                            f"| `{item['path']}` | {item['before_allow']} | {item['after_allow']} | {item['removed']} | {reasons} |"
                        )
                    parts.append("")
            output_text = "\n".join(parts)
        if args.output:
            args.output.write_text(output_text, encoding="utf-8")
        else:
            sys.stdout.write(output_text)
        return 0

    repo = args.repo.expanduser().resolve()
    if not (repo / "flake.nix").is_file():
        print(f"error: flake.nix not found in {repo}", file=sys.stderr)
        return 2

    now_ts = int(dt.datetime.now(tz=dt.timezone.utc).timestamp())
    since_ts = parse_since_arg(args.since, now_ts)

    # 1. Evaluate flake inventory
    records, aliases, init_content = load_flake_inventory(
        repo=repo,
        host=args.host,
        config_kind=args.config_kind,
        username=args.user,
    )

    # 2. Inspect installed Nix, Homebrew, and macOS GUI artifacts
    inspect_nix_store_artifacts(records, skip_sizes=args.skip_sizes)
    brew_rev_deps = inspect_homebrew_artifacts(records, skip_sizes=args.skip_sizes)
    inspect_macos_gui_usage(records)

    # 3. Collect all shell histories and aggregate command metrics
    shell_entries, shell_file_counts = collect_all_shell_histories(home, since_ts=since_ts)
    shell_stats: dict[str, CommandStats] = defaultdict(CommandStats)
    min_ts: int | None = None
    max_ts: int | None = None
    shells_seen: set[str] = set()

    for entry in shell_entries:
        shells_seen.add(entry.shell)
        if entry.timestamp is not None:
            if min_ts is None or entry.timestamp < min_ts:
                min_ts = entry.timestamp
            if max_ts is None or entry.timestamp > max_ts:
                max_ts = entry.timestamp
        for cmd in extract_commands(entry.command):
            shell_stats[cmd].record(entry.timestamp, entry.shell)

    # 4. Collect optional coding-agent tool execution history
    agent_stats: dict[str, CommandStats] = defaultdict(CommandStats)
    agent_entries_count = 0
    agent_source_counts: dict[str, int] = {}
    if args.include_agent_history:
        agent_entries, agent_source_counts = collect_agent_command_history(home, since_ts=since_ts)
        agent_entries_count = len(agent_entries)
        for entry in agent_entries:
            for cmd in extract_commands(entry.command):
                agent_stats[cmd].record(entry.timestamp, entry.shell)

    # 5. Indirect usage resolution
    functions = parse_shell_functions(init_content)
    alias_func_map = expand_aliases_and_functions(aliases, functions)
    nix_referrers = find_nix_closure_referrers(records)
    config_refs = scan_repo_declarations_and_refs(repo, records, home)

    classify_packages(
        records=records,
        shell_stats=shell_stats,
        agent_stats=agent_stats,
        alias_func_map=alias_func_map,
        nix_referrers=nix_referrers,
        brew_rev_deps=brew_rev_deps,
        config_refs=config_refs,
        now_ts=now_ts,
        stale_days=args.stale_days,
    )

    unmanaged = compute_unmanaged_commands(records, shell_stats, aliases, functions)
    duplicates = find_duplicate_packages(records)
    claude_audit = audit_all_claude_settings(home)
    date_range = f"{_fmt_ts(min_ts)} to {_fmt_ts(max_ts)}" if min_ts and max_ts else "untimestamped"
    history_meta = {
        "shell_entries": len(shell_entries),
        "shells": sorted(shells_seen),
        "shell_files": shell_file_counts,
        "date_range": date_range,
        "agent_entries": agent_entries_count,
        "agent_sources": agent_source_counts,
    }

    if args.format == "json":
        output_text = render_json(
            records,
            history_meta,
            unmanaged,
            duplicates=duplicates,
            claude_audit=claude_audit,
        )
    elif args.format == "csv":
        output_text = render_csv(records)
    else:
        output_text = render_markdown(
            records,
            history_meta,
            unmanaged,
            duplicates=duplicates,
            category=args.category,
            stale_days=args.stale_days,
            claude_audit=claude_audit,
        )

    if args.output:
        args.output.write_text(output_text, encoding="utf-8")
    else:
        sys.stdout.write(output_text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
