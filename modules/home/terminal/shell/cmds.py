#!/usr/bin/env python3
"""Catalog programs on PATH alongside active shell aliases and functions.

Classifies each entry structurally (compiled binary, Nix wrapper, shell script,
interpreted script, alias, shell function, generic executable), resolves its
installation origin, extracts a concise purpose summary, and organizes entries
into thematic categories.
"""

from __future__ import annotations

import argparse
import csv
import dataclasses
import getpass
import gzip
import io
import json
import math
import os
import re
import shlex
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from collections import Counter, defaultdict
from pathlib import Path
from typing import Iterable

THEMES: tuple[str, ...] = (
    "AI Agents & Orchestration",
    "Version Control & Code Review",
    "Shell, Terminal & Multiplexing",
    "Files, Search & Text Processing",
    "Editors & Document Tooling",
    "Nix & Package Management",
    "Compilers, Runtimes & Build Tools",
    "Cloud, Containers & Infrastructure",
    "Networking, HTTP & Remote Access",
    "Security, Crypto & Identity",
    "Media, Graphics & Mobile/GIS",
    "Processes, Hardware & OS Administration",
    "Data, Databases & Messaging",
    "System & General Utilities",
)
THEME_ORDER: dict[str, int] = {name: idx for idx, name in enumerate(THEMES)}

KINDS: tuple[str, ...] = (
    "binary",
    "nix-wrapper",
    "shell-script",
    "script",
    "alias",
    "function",
    "executable",
)

ORIGINS: tuple[str, ...] = (
    "shell",
    "local",
    "nix",
    "homebrew",
    "wsl-win",
    "system",
)

SHELL_INTERPRETERS: frozenset[str] = frozenset(
    {"sh", "bash", "zsh", "dash", "ksh", "mksh", "ash", "fish", "csh", "tcsh"}
)

INTERPRETER_ALIASES: dict[str, str] = {
    "python2": "python",
    "python3": "python",
    "pypy": "python",
    "pypy3": "python",
    "nodejs": "node",
    "gawk": "awk",
    "mawk": "awk",
    "nawk": "awk",
    "powershell": "pwsh",
    "luajit": "lua",
    "Rscript": "r",
    "rscript": "r",
    "wish": "tcl",
    "tclsh": "tcl",
    "escript": "elixir",
}

TRANSPARENT_WRAPPERS: frozenset[str] = frozenset(
    {
        "sudo",
        "doas",
        "env",
        "command",
        "builtin",
        "exec",
        "noglob",
        "nocorrect",
        "nohup",
        "time",
        "nice",
        "caffeinate",
        "timeout",
        "gtimeout",
        "aws-vault",
        "profile-router",
    }
)

CURATED_PURPOSES: dict[str, str] = {
    # Custom repository & shell commands
    "cmds": "List and categorize programs, scripts, aliases, and functions on PATH",
    "commands": "List and categorize programs, scripts, aliases, and functions on PATH",
    "path-commands": "Catalog PATH executables and active shell definitions by structure and theme",
    "ll": "List directory contents in long human-readable format (ls -lh)",
    "l": "List all directory entries including dotfiles in long format (ls -lah)",
    "arro-prs": "Query and summarize open pull requests across organizational repositories",
    "git-aicommit": "Commit staged changes while recording commit SHA provenance",
    "git-shamend": "Amend HEAD commit preserving git-aicommit tracking metadata",
    "git-prune-local": "Delete stale local Git branches whose upstream remote branch is gone",
    "flake-audit": "Audit Nix flake and Homebrew packages against shell and agent usage history",
    "theme": "Switch Base16 terminal, tmux, Alacritty, Neovim, and agent color themes",
    "darwin-theme-listener": "Watch macOS dark/light appearance notifications and sync terminal theme",
    "agent-mux": "Launch interactive coding agents inside managed tmux and Neovim workspaces",
    "agent-loop": "Run autonomous continuous coding agent iterations in isolated worktrees",
    "ws": "Open a directory in an agent-mux workspace layout",
    "savior": "Automated workspace backup and snapshot guardian daemon",
    "hold-up": "Agent execution gate and provider status hook manager",
    "hold-up-evaluate": "Evaluate hold-up execution gate policies for agent tool calls",
    "whip-it": "Agent workflow hook reconciler and enforcement harness",
    "profile-router": "Resolve directory-scoped developer profile identity and AWS environment",
    "profile": "Show or list developer profiles and run commands with directory-scoped identity",
    "agy-settings-reset": "Reconcile and reset Antigravity user settings from declarative configuration",
    "ava-mcp": "Model Context Protocol server for Ava workspace tools",
    "blender-mcp": "Model Context Protocol server bridging agents to Blender 3D",
    "blender-mcp-unwrapped": "Unwrapped Blender MCP server entrypoint",
    "contextforge-mcp-sync": "Synchronize declarative MCP server definitions into ContextForge gateway",
    "contextforge-postgres-mcp": "Read-only PostgreSQL Model Context Protocol server for ContextForge",
    "drawio-mcp": "Model Context Protocol server for generating and editing Draw.io diagrams",
    "drive-mcp-bridge": "Profile-routed Google Drive Model Context Protocol bridge",
    "fivetran-mcp-server": "Model Context Protocol server for Fivetran data pipelines",
    "github-mcp-server": "Official GitHub Model Context Protocol server",
    "mcpgw-wrapper": "ContextForge MCP gateway virtual server stdio client wrapper",
    "temporal-mcp-ssm": "SSM-authenticated Temporal workflow Model Context Protocol wrapper",
    "windows-dev-mcp": "WSL-to-Windows host development Model Context Protocol bridge",
    "opencode-personal": "Launch OpenCode CLI routed to the personal developer profile",
    "opencode-work": "Launch OpenCode CLI routed to the work developer profile",
    "opencode-yourmoodai": "Launch OpenCode CLI routed to the yourmoodai developer profile",
    "tf": "Run OpenTofu automatically wrapped with aws-vault when AWS_PROFILE is set",
    "wanip4": "Query external public IPv4 address via OpenDNS",
    "qgis": "Launch QGIS desktop geographic information system",
    # Modern AI & developer tools often lacking man1 pages
    "agy": "Google Antigravity agentic coding CLI",
    "antigravity": "Google Antigravity coding assistant",
    "claude": "Anthropic Claude Code agentic terminal CLI",
    "claude-secondary": "Work-profile isolated Claude Code CLI wrapper",
    "codex": "OpenAI Codex terminal coding agent CLI",
    "opencode": "OpenCode terminal coding agent CLI",
    "niro": "Offline-capable local model harness and reasoning CLI",
    "harness2": "Evaluation and solver harness for local and remote LLMs",
    "ollama": "Run and manage local large language models",
    "wt": "Worktrunk Git worktree manager for parallel branches",
    "mise": "Polyglot runtime, tool version, and environment manager",
    "tofu": "OpenTofu declarative infrastructure-as-code CLI",
    "terraform": "Alias routing Terraform CLI invocations to OpenTofu",
    "cf2tf": "Convert AWS CloudFormation templates into Terraform/OpenTofu HCL",
    "trufflehog": "Scan repositories and filesystems for verified secrets and credentials",
    "maestro": "Mobile and web UI end-to-end test automation runner",
    "act": "Run GitHub Actions workflows locally in containers",
    "just": "Command runner for project-specific recipes in a justfile",
    "fd": "Fast and user-friendly alternative to find",
    "rg": "Recursively search directories for regex patterns (ripgrep)",
    "fzf": "Interactive command-line fuzzy finder",
    "zoxide": "Smarter cd command that learns frequent directories",
    "starship": "Cross-shell customizable prompt renderer",
    "direnv": "Load and unload directory-scoped environment variables",
    "cachix": "Binary cache client for Nix derivations",
    "nixfmt": "RFC-style formatter for Nix expressions",
    "gh": "GitHub official command-line client",
    "jq": "Command-line JSON processor and filter language",
    "tree": "Display directory contents in a depth-indented tree",
    "socat": "Multipurpose bidirectional byte-stream relay",
    "aws-vault": "Securely store and access AWS credentials in OS keychains or pass",
}

EXACT_THEMES: dict[str, str] = {
    # AI Agents & Orchestration
    "agy": "AI Agents & Orchestration",
    "antigravity": "AI Agents & Orchestration",
    "claude": "AI Agents & Orchestration",
    "claude-secondary": "AI Agents & Orchestration",
    "codex": "AI Agents & Orchestration",
    "opencode": "AI Agents & Orchestration",
    "niro": "AI Agents & Orchestration",
    "harness2": "AI Agents & Orchestration",
    "ollama": "AI Agents & Orchestration",
    "agent-mux": "AI Agents & Orchestration",
    "ws": "AI Agents & Orchestration",
    "savior": "AI Agents & Orchestration",
    "hold-up": "AI Agents & Orchestration",
    "whip-it": "AI Agents & Orchestration",
    "agent-loop": "AI Agents & Orchestration",
    # Version Control & Code Review
    "git": "Version Control & Code Review",
    "gh": "Version Control & Code Review",
    "arro-prs": "Version Control & Code Review",
    "git-aicommit": "Version Control & Code Review",
    "git-shamend": "Version Control & Code Review",
    "git-prune-local": "Version Control & Code Review",
    "wt": "Version Control & Code Review",
    "act": "Version Control & Code Review",
    "tig": "Version Control & Code Review",
    "svn": "Version Control & Code Review",
    "hg": "Version Control & Code Review",
    "patch": "Version Control & Code Review",
    "diff": "Version Control & Code Review",
    "diff3": "Version Control & Code Review",
    "sdiff": "Version Control & Code Review",
    "cmp": "Version Control & Code Review",
    # Shell, Terminal & Multiplexing
    "cmds": "Shell, Terminal & Multiplexing",
    "commands": "Shell, Terminal & Multiplexing",
    "path-commands": "Shell, Terminal & Multiplexing",
    "zsh": "Shell, Terminal & Multiplexing",
    "bash": "Shell, Terminal & Multiplexing",
    "sh": "Shell, Terminal & Multiplexing",
    "dash": "Shell, Terminal & Multiplexing",
    "ksh": "Shell, Terminal & Multiplexing",
    "csh": "Shell, Terminal & Multiplexing",
    "tcsh": "Shell, Terminal & Multiplexing",
    "fish": "Shell, Terminal & Multiplexing",
    "tmux": "Shell, Terminal & Multiplexing",
    "screen": "Shell, Terminal & Multiplexing",
    "alacritty": "Shell, Terminal & Multiplexing",
    "starship": "Shell, Terminal & Multiplexing",
    "theme": "Shell, Terminal & Multiplexing",
    "darwin-theme-listener": "Shell, Terminal & Multiplexing",
    "profile-router": "Shell, Terminal & Multiplexing",
    "direnv": "Shell, Terminal & Multiplexing",
    "fzf": "Shell, Terminal & Multiplexing",
    "zoxide": "Shell, Terminal & Multiplexing",
    "clear": "Shell, Terminal & Multiplexing",
    "reset": "Shell, Terminal & Multiplexing",
    "tput": "Shell, Terminal & Multiplexing",
    "tset": "Shell, Terminal & Multiplexing",
    "tty": "Shell, Terminal & Multiplexing",
    "stty": "Shell, Terminal & Multiplexing",
    "tabs": "Shell, Terminal & Multiplexing",
    "infocmp": "Shell, Terminal & Multiplexing",
    "tic": "Shell, Terminal & Multiplexing",
    "toe": "Shell, Terminal & Multiplexing",
    "script": "Shell, Terminal & Multiplexing",
    # Files, Search & Text Processing
    "ls": "Files, Search & Text Processing",
    "ll": "Files, Search & Text Processing",
    "l": "Files, Search & Text Processing",
    "cp": "Files, Search & Text Processing",
    "mv": "Files, Search & Text Processing",
    "rm": "Files, Search & Text Processing",
    "mkdir": "Files, Search & Text Processing",
    "rmdir": "Files, Search & Text Processing",
    "ln": "Files, Search & Text Processing",
    "touch": "Files, Search & Text Processing",
    "readlink": "Files, Search & Text Processing",
    "realpath": "Files, Search & Text Processing",
    "basename": "Files, Search & Text Processing",
    "dirname": "Files, Search & Text Processing",
    "stat": "Files, Search & Text Processing",
    "file": "Files, Search & Text Processing",
    "find": "Files, Search & Text Processing",
    "xargs": "Files, Search & Text Processing",
    "locate": "Files, Search & Text Processing",
    "fd": "Files, Search & Text Processing",
    "rg": "Files, Search & Text Processing",
    "grep": "Files, Search & Text Processing",
    "egrep": "Files, Search & Text Processing",
    "fgrep": "Files, Search & Text Processing",
    "zgrep": "Files, Search & Text Processing",
    "sed": "Files, Search & Text Processing",
    "gsed": "Files, Search & Text Processing",
    "awk": "Files, Search & Text Processing",
    "gawk": "Files, Search & Text Processing",
    "jq": "Files, Search & Text Processing",
    "yq": "Files, Search & Text Processing",
    "cat": "Files, Search & Text Processing",
    "tac": "Files, Search & Text Processing",
    "bat": "Files, Search & Text Processing",
    "less": "Files, Search & Text Processing",
    "more": "Files, Search & Text Processing",
    "head": "Files, Search & Text Processing",
    "tail": "Files, Search & Text Processing",
    "wc": "Files, Search & Text Processing",
    "sort": "Files, Search & Text Processing",
    "uniq": "Files, Search & Text Processing",
    "cut": "Files, Search & Text Processing",
    "paste": "Files, Search & Text Processing",
    "join": "Files, Search & Text Processing",
    "tr": "Files, Search & Text Processing",
    "column": "Files, Search & Text Processing",
    "comm": "Files, Search & Text Processing",
    "fmt": "Files, Search & Text Processing",
    "fold": "Files, Search & Text Processing",
    "nl": "Files, Search & Text Processing",
    "pr": "Files, Search & Text Processing",
    "tee": "Files, Search & Text Processing",
    "split": "Files, Search & Text Processing",
    "csplit": "Files, Search & Text Processing",
    "tree": "Files, Search & Text Processing",
    "rsync": "Files, Search & Text Processing",
    "tar": "Files, Search & Text Processing",
    "gzip": "Files, Search & Text Processing",
    "gunzip": "Files, Search & Text Processing",
    "zcat": "Files, Search & Text Processing",
    "bzip2": "Files, Search & Text Processing",
    "bunzip2": "Files, Search & Text Processing",
    "xz": "Files, Search & Text Processing",
    "unxz": "Files, Search & Text Processing",
    "zstd": "Files, Search & Text Processing",
    "zip": "Files, Search & Text Processing",
    "unzip": "Files, Search & Text Processing",
    "cpio": "Files, Search & Text Processing",
    "pax": "Files, Search & Text Processing",
    "dd": "Files, Search & Text Processing",
    "shred": "Files, Search & Text Processing",
    "mktemp": "Files, Search & Text Processing",
    "install": "Files, Search & Text Processing",
    "iconv": "Files, Search & Text Processing",
    "strings": "Files, Search & Text Processing",
    "hexdump": "Files, Search & Text Processing",
    "xxd": "Files, Search & Text Processing",
    "od": "Files, Search & Text Processing",
    "base64": "Files, Search & Text Processing",
    "base32": "Files, Search & Text Processing",
    # Editors & Document Tooling
    "nvim": "Editors & Document Tooling",
    "vim": "Editors & Document Tooling",
    "vi": "Editors & Document Tooling",
    "view": "Editors & Document Tooling",
    "vimdiff": "Editors & Document Tooling",
    "vimtutor": "Editors & Document Tooling",
    "ex": "Editors & Document Tooling",
    "ed": "Editors & Document Tooling",
    "nano": "Editors & Document Tooling",
    "pico": "Editors & Document Tooling",
    "code": "Editors & Document Tooling",
    "cursor": "Editors & Document Tooling",
    "man": "Editors & Document Tooling",
    "mandoc": "Editors & Document Tooling",
    "whatis": "Editors & Document Tooling",
    "apropos": "Editors & Document Tooling",
    "info": "Editors & Document Tooling",
    "groff": "Editors & Document Tooling",
    "troff": "Editors & Document Tooling",
    "nroff": "Editors & Document Tooling",
    "tbl": "Editors & Document Tooling",
    "eqn": "Editors & Document Tooling",
    "pandoc": "Editors & Document Tooling",
    "qpdf": "Editors & Document Tooling",
    # Nix & Package Management
    "nix": "Nix & Package Management",
    "nixfmt": "Nix & Package Management",
    "cachix": "Nix & Package Management",
    "flake-audit": "Nix & Package Management",
    "home-manager": "Nix & Package Management",
    "brew": "Nix & Package Management",
    "mise": "Nix & Package Management",
    "apt": "Nix & Package Management",
    "apt-get": "Nix & Package Management",
    "apt-cache": "Nix & Package Management",
    "dpkg": "Nix & Package Management",
    "dpkg-query": "Nix & Package Management",
    "snap": "Nix & Package Management",
    "flatpak": "Nix & Package Management",
    "pkgutil": "Nix & Package Management",
    "softwareupdate": "Nix & Package Management",
    # Compilers, Runtimes & Build Tools
    "python": "Compilers, Runtimes & Build Tools",
    "python3": "Compilers, Runtimes & Build Tools",
    "pip": "Compilers, Runtimes & Build Tools",
    "pip3": "Compilers, Runtimes & Build Tools",
    "uv": "Compilers, Runtimes & Build Tools",
    "uvx": "Compilers, Runtimes & Build Tools",
    "pytest": "Compilers, Runtimes & Build Tools",
    "ruff": "Compilers, Runtimes & Build Tools",
    "mypy": "Compilers, Runtimes & Build Tools",
    "pyenv": "Compilers, Runtimes & Build Tools",
    "rustc": "Compilers, Runtimes & Build Tools",
    "cargo": "Compilers, Runtimes & Build Tools",
    "rustup": "Compilers, Runtimes & Build Tools",
    "rustfmt": "Compilers, Runtimes & Build Tools",
    "rust-analyzer": "Compilers, Runtimes & Build Tools",
    "go": "Compilers, Runtimes & Build Tools",
    "gofmt": "Compilers, Runtimes & Build Tools",
    "gopls": "Compilers, Runtimes & Build Tools",
    "node": "Compilers, Runtimes & Build Tools",
    "npm": "Compilers, Runtimes & Build Tools",
    "npx": "Compilers, Runtimes & Build Tools",
    "pnpm": "Compilers, Runtimes & Build Tools",
    "yarn": "Compilers, Runtimes & Build Tools",
    "bun": "Compilers, Runtimes & Build Tools",
    "deno": "Compilers, Runtimes & Build Tools",
    "tsc": "Compilers, Runtimes & Build Tools",
    "ruby": "Compilers, Runtimes & Build Tools",
    "irb": "Compilers, Runtimes & Build Tools",
    "gem": "Compilers, Runtimes & Build Tools",
    "bundle": "Compilers, Runtimes & Build Tools",
    "bundler": "Compilers, Runtimes & Build Tools",
    "rake": "Compilers, Runtimes & Build Tools",
    "rbenv": "Compilers, Runtimes & Build Tools",
    "elixir": "Compilers, Runtimes & Build Tools",
    "elixirc": "Compilers, Runtimes & Build Tools",
    "mix": "Compilers, Runtimes & Build Tools",
    "iex": "Compilers, Runtimes & Build Tools",
    "erl": "Compilers, Runtimes & Build Tools",
    "erlc": "Compilers, Runtimes & Build Tools",
    "escript": "Compilers, Runtimes & Build Tools",
    "java": "Compilers, Runtimes & Build Tools",
    "javac": "Compilers, Runtimes & Build Tools",
    "javadoc": "Compilers, Runtimes & Build Tools",
    "jar": "Compilers, Runtimes & Build Tools",
    "jshell": "Compilers, Runtimes & Build Tools",
    "perl": "Compilers, Runtimes & Build Tools",
    "cpan": "Compilers, Runtimes & Build Tools",
    "lua": "Compilers, Runtimes & Build Tools",
    "luac": "Compilers, Runtimes & Build Tools",
    "swift": "Compilers, Runtimes & Build Tools",
    "swiftc": "Compilers, Runtimes & Build Tools",
    "clang": "Compilers, Runtimes & Build Tools",
    "clang++": "Compilers, Runtimes & Build Tools",
    "gcc": "Compilers, Runtimes & Build Tools",
    "g++": "Compilers, Runtimes & Build Tools",
    "cc": "Compilers, Runtimes & Build Tools",
    "c++": "Compilers, Runtimes & Build Tools",
    "cpp": "Compilers, Runtimes & Build Tools",
    "ld": "Compilers, Runtimes & Build Tools",
    "ar": "Compilers, Runtimes & Build Tools",
    "as": "Compilers, Runtimes & Build Tools",
    "nm": "Compilers, Runtimes & Build Tools",
    "strip": "Compilers, Runtimes & Build Tools",
    "ranlib": "Compilers, Runtimes & Build Tools",
    "objdump": "Compilers, Runtimes & Build Tools",
    "objcopy": "Compilers, Runtimes & Build Tools",
    "otool": "Compilers, Runtimes & Build Tools",
    "install_name_tool": "Compilers, Runtimes & Build Tools",
    "lipo": "Compilers, Runtimes & Build Tools",
    "lldb": "Compilers, Runtimes & Build Tools",
    "gdb": "Compilers, Runtimes & Build Tools",
    "dtrace": "Compilers, Runtimes & Build Tools",
    "make": "Compilers, Runtimes & Build Tools",
    "gmake": "Compilers, Runtimes & Build Tools",
    "cmake": "Compilers, Runtimes & Build Tools",
    "ctest": "Compilers, Runtimes & Build Tools",
    "cpack": "Compilers, Runtimes & Build Tools",
    "ninja": "Compilers, Runtimes & Build Tools",
    "just": "Compilers, Runtimes & Build Tools",
    "pkg-config": "Compilers, Runtimes & Build Tools",
    "ccache": "Compilers, Runtimes & Build Tools",
    "protoc": "Compilers, Runtimes & Build Tools",
    "m4": "Compilers, Runtimes & Build Tools",
    "bison": "Compilers, Runtimes & Build Tools",
    "yacc": "Compilers, Runtimes & Build Tools",
    "flex": "Compilers, Runtimes & Build Tools",
    "lex": "Compilers, Runtimes & Build Tools",
    "xcrun": "Compilers, Runtimes & Build Tools",
    "xcodebuild": "Compilers, Runtimes & Build Tools",
    "xcode-select": "Compilers, Runtimes & Build Tools",
    # Cloud, Containers & Infrastructure
    "aws": "Cloud, Containers & Infrastructure",
    "aws-vault": "Cloud, Containers & Infrastructure",
    "gcloud": "Cloud, Containers & Infrastructure",
    "gsutil": "Cloud, Containers & Infrastructure",
    "bq": "Cloud, Containers & Infrastructure",
    "tofu": "Cloud, Containers & Infrastructure",
    "terraform": "Cloud, Containers & Infrastructure",
    "tf": "Cloud, Containers & Infrastructure",
    "cf2tf": "Cloud, Containers & Infrastructure",
    "docker": "Cloud, Containers & Infrastructure",
    "docker-compose": "Cloud, Containers & Infrastructure",
    "podman": "Cloud, Containers & Infrastructure",
    "colima": "Cloud, Containers & Infrastructure",
    "limactl": "Cloud, Containers & Infrastructure",
    "kubectl": "Cloud, Containers & Infrastructure",
    "helm": "Cloud, Containers & Infrastructure",
    "k9s": "Cloud, Containers & Infrastructure",
    "lazydocker": "Cloud, Containers & Infrastructure",
    "temporal": "Cloud, Containers & Infrastructure",
    # Networking, HTTP & Remote Access
    "curl": "Networking, HTTP & Remote Access",
    "wget": "Networking, HTTP & Remote Access",
    "ssh": "Networking, HTTP & Remote Access",
    "sshd": "Networking, HTTP & Remote Access",
    "scp": "Networking, HTTP & Remote Access",
    "sftp": "Networking, HTTP & Remote Access",
    "mosh": "Networking, HTTP & Remote Access",
    "dig": "Networking, HTTP & Remote Access",
    "host": "Networking, HTTP & Remote Access",
    "nslookup": "Networking, HTTP & Remote Access",
    "whois": "Networking, HTTP & Remote Access",
    "ping": "Networking, HTTP & Remote Access",
    "ping6": "Networking, HTTP & Remote Access",
    "traceroute": "Networking, HTTP & Remote Access",
    "traceroute6": "Networking, HTTP & Remote Access",
    "mtr": "Networking, HTTP & Remote Access",
    "nc": "Networking, HTTP & Remote Access",
    "netcat": "Networking, HTTP & Remote Access",
    "socat": "Networking, HTTP & Remote Access",
    "netstat": "Networking, HTTP & Remote Access",
    "ss": "Networking, HTTP & Remote Access",
    "lsof": "Networking, HTTP & Remote Access",
    "ifconfig": "Networking, HTTP & Remote Access",
    "ip": "Networking, HTTP & Remote Access",
    "route": "Networking, HTTP & Remote Access",
    "arp": "Networking, HTTP & Remote Access",
    "ndp": "Networking, HTTP & Remote Access",
    "tcpdump": "Networking, HTTP & Remote Access",
    "networksetup": "Networking, HTTP & Remote Access",
    "scutil": "Networking, HTTP & Remote Access",
    "dscacheutil": "Networking, HTTP & Remote Access",
    "pfctl": "Networking, HTTP & Remote Access",
    "wanip4": "Networking, HTTP & Remote Access",
    # Security, Crypto & Identity
    "gpg": "Security, Crypto & Identity",
    "gpg2": "Security, Crypto & Identity",
    "gpgconf": "Security, Crypto & Identity",
    "gpg-agent": "Security, Crypto & Identity",
    "gpg-connect-agent": "Security, Crypto & Identity",
    "pass": "Security, Crypto & Identity",
    "openssl": "Security, Crypto & Identity",
    "ssh-keygen": "Security, Crypto & Identity",
    "ssh-add": "Security, Crypto & Identity",
    "ssh-agent": "Security, Crypto & Identity",
    "ssh-keyscan": "Security, Crypto & Identity",
    "git-ssh-sign": "Security, Crypto & Identity",
    "ykman": "Security, Crypto & Identity",
    "trufflehog": "Security, Crypto & Identity",
    "security": "Security, Crypto & Identity",
    "codesign": "Security, Crypto & Identity",
    "spctl": "Security, Crypto & Identity",
    "csrutil": "Security, Crypto & Identity",
    "fdesetup": "Security, Crypto & Identity",
    "sudo": "Security, Crypto & Identity",
    "su": "Security, Crypto & Identity",
    "doas": "Security, Crypto & Identity",
    "passwd": "Security, Crypto & Identity",
    "chmod": "Security, Crypto & Identity",
    "chown": "Security, Crypto & Identity",
    "chgrp": "Security, Crypto & Identity",
    "chflags": "Security, Crypto & Identity",
    "umask": "Security, Crypto & Identity",
    "shasum": "Security, Crypto & Identity",
    "sha256sum": "Security, Crypto & Identity",
    "sha512sum": "Security, Crypto & Identity",
    "sha1sum": "Security, Crypto & Identity",
    "md5": "Security, Crypto & Identity",
    "md5sum": "Security, Crypto & Identity",
    "b2sum": "Security, Crypto & Identity",
    "cksum": "Security, Crypto & Identity",
    # Media, Graphics & Mobile/GIS
    "ffmpeg": "Media, Graphics & Mobile/GIS",
    "ffprobe": "Media, Graphics & Mobile/GIS",
    "ffplay": "Media, Graphics & Mobile/GIS",
    "magick": "Media, Graphics & Mobile/GIS",
    "convert": "Media, Graphics & Mobile/GIS",
    "mogrify": "Media, Graphics & Mobile/GIS",
    "identify": "Media, Graphics & Mobile/GIS",
    "composite": "Media, Graphics & Mobile/GIS",
    "montage": "Media, Graphics & Mobile/GIS",
    "sips": "Media, Graphics & Mobile/GIS",
    "screencapture": "Media, Graphics & Mobile/GIS",
    "afplay": "Media, Graphics & Mobile/GIS",
    "afinfo": "Media, Graphics & Mobile/GIS",
    "afconvert": "Media, Graphics & Mobile/GIS",
    "say": "Media, Graphics & Mobile/GIS",
    "adb": "Media, Graphics & Mobile/GIS",
    "fastboot": "Media, Graphics & Mobile/GIS",
    "emulator": "Media, Graphics & Mobile/GIS",
    "maestro": "Media, Graphics & Mobile/GIS",
    "qgis": "Media, Graphics & Mobile/GIS",
    "blender": "Media, Graphics & Mobile/GIS",
    # Processes, Hardware & OS Administration
    "ps": "Processes, Hardware & OS Administration",
    "top": "Processes, Hardware & OS Administration",
    "htop": "Processes, Hardware & OS Administration",
    "btop": "Processes, Hardware & OS Administration",
    "kill": "Processes, Hardware & OS Administration",
    "killall": "Processes, Hardware & OS Administration",
    "pkill": "Processes, Hardware & OS Administration",
    "pgrep": "Processes, Hardware & OS Administration",
    "nice": "Processes, Hardware & OS Administration",
    "renice": "Processes, Hardware & OS Administration",
    "nohup": "Processes, Hardware & OS Administration",
    "watch": "Processes, Hardware & OS Administration",
    "timeout": "Processes, Hardware & OS Administration",
    "caffeinate": "Processes, Hardware & OS Administration",
    "df": "Processes, Hardware & OS Administration",
    "du": "Processes, Hardware & OS Administration",
    "mount": "Processes, Hardware & OS Administration",
    "umount": "Processes, Hardware & OS Administration",
    "diskutil": "Processes, Hardware & OS Administration",
    "hdiutil": "Processes, Hardware & OS Administration",
    "launchctl": "Processes, Hardware & OS Administration",
    "systemctl": "Processes, Hardware & OS Administration",
    "journalctl": "Processes, Hardware & OS Administration",
    "service": "Processes, Hardware & OS Administration",
    "defaults": "Processes, Hardware & OS Administration",
    "plutil": "Processes, Hardware & OS Administration",
    "osascript": "Processes, Hardware & OS Administration",
    "osacompile": "Processes, Hardware & OS Administration",
    "open": "Processes, Hardware & OS Administration",
    "pbcopy": "Processes, Hardware & OS Administration",
    "pbpaste": "Processes, Hardware & OS Administration",
    "xdg-open": "Processes, Hardware & OS Administration",
    "pmset": "Processes, Hardware & OS Administration",
    "sysctl": "Processes, Hardware & OS Administration",
    "uname": "Processes, Hardware & OS Administration",
    "sw_vers": "Processes, Hardware & OS Administration",
    "system_profiler": "Processes, Hardware & OS Administration",
    "ioreg": "Processes, Hardware & OS Administration",
    "iostat": "Processes, Hardware & OS Administration",
    "vm_stat": "Processes, Hardware & OS Administration",
    "vmstat": "Processes, Hardware & OS Administration",
    "uptime": "Processes, Hardware & OS Administration",
    "dmesg": "Processes, Hardware & OS Administration",
    "lsusb": "Processes, Hardware & OS Administration",
    "lspci": "Processes, Hardware & OS Administration",
    "wslpath": "Processes, Hardware & OS Administration",
    "wslinfo": "Processes, Hardware & OS Administration",
    # Data, Databases & Messaging
    "sqlite3": "Data, Databases & Messaging",
    "psql": "Data, Databases & Messaging",
    "pg_dump": "Data, Databases & Messaging",
    "pg_restore": "Data, Databases & Messaging",
    "pg_isready": "Data, Databases & Messaging",
    "createdb": "Data, Databases & Messaging",
    "dropdb": "Data, Databases & Messaging",
    "redis-cli": "Data, Databases & Messaging",
    "redis-server": "Data, Databases & Messaging",
    "duckdb": "Data, Databases & Messaging",
    "mysql": "Data, Databases & Messaging",
    "mysqldump": "Data, Databases & Messaging",
}

PREFIX_THEME_RULES: tuple[tuple[tuple[str, ...], str], ...] = (
    (("mlx-", "mlx_", "contextforge", "mcp-", "ava-mcp", "drive-mcp", "blender-mcp"), "AI Agents & Orchestration"),
    (("git-", "gh-", "svn", "cvs"), "Version Control & Code Review"),
    (("zsh", "bash", "tmux", "starship", "fzf"), "Shell, Terminal & Multiplexing"),
    (("zstd", "xz", "lz4", "bz", "gz", "zip", "unzip", "bsdtar", "gtar"), "Files, Search & Text Processing"),
    (("nvim", "vim", "pdf", "groff", "roff", "mandoc", "tex", "qpdf"), "Editors & Document Tooling"),
    (("nix-", "darwin-", "home-manager", "brew", "apt-", "dpkg-"), "Nix & Package Management"),
    (
        (
            "python",
            "pip",
            "pydoc",
            "cargo-",
            "rust-",
            "rustup",
            "go-",
            "npm",
            "node",
            "ruby",
            "gem",
            "bundle",
            "clang",
            "gcc-",
            "g++-",
            "llvm-",
            "lldb-",
            "cmake",
            "perl",
            "javac",
            "java-",
            "jcmd",
            "jmap",
            "jstack",
            "jstat",
            "keytool",
            "swift-",
            "aarch64-",
            "x86_64-",
            "arm64-",
        ),
        "Compilers, Runtimes & Build Tools",
    ),
    (("aws", "gcloud", "docker", "podman", "kube", "helm", "tofu", "terraform", "cf2tf"), "Cloud, Containers & Infrastructure"),
    (("ssh-", "sftp", "scp", "curl", "wget", "net", "ip6", "ping", "trace", "dns", "ncat"), "Networking, HTTP & Remote Access"),
    (("gpg", "pkcs", "ykman", "yubico", "openssl", "krb", "kinit", "klist", "kdestroy", "pam_"), "Security, Crypto & Identity"),
    (("ffmpeg", "ffprobe", "magick", "ppm", "pnm", "pam", "pbm", "pgm", "jpeg", "png", "tiff", "webp", "adb", "qgis", "gdal", "ogr"), "Media, Graphics & Mobile/GIS"),
    (("launchd", "launchctl", "systemd", "systemctl", "disk", "fsck", "mount_", "newfs_", "wsl"), "Processes, Hardware & OS Administration"),
    (("pg_", "postgres", "psql", "sqlite", "mysql", "mariadb", "redis", "mongo"), "Data, Databases & Messaging"),
)

PACKAGE_THEME_HINTS: tuple[tuple[tuple[str, ...], str], ...] = (
    (("agy", "claude", "codex", "opencode", "contextforge", "mcp", "savior", "agent-mux", "hold-up", "whip-it", "niro", "harness2", "hunyuan"), "AI Agents & Orchestration"),
    (("git", "gh", "worktrunk", "act"), "Version Control & Code Review"),
    (("zsh", "bash", "tmux", "alacritty", "starship", "fzf", "zoxide", "direnv"), "Shell, Terminal & Multiplexing"),
    (("coreutils", "findutils", "ripgrep", "fd", "gnused", "gawk", "gnugrep", "jq", "tree", "rsync", "less", "gnutar", "gzip", "xz", "zstd"), "Files, Search & Text Processing"),
    (("neovim", "vim", "vscode", "poppler", "qpdf", "groff", "man-db", "mandoc"), "Editors & Document Tooling"),
    (("nix", "cachix", "nixfmt", "mise", "homebrew"), "Nix & Package Management"),
    (("python", "rust", "cargo", "go", "nodejs", "ruby", "elixir", "erlang", "openjdk", "jdk", "temurin", "gcc", "clang", "llvm", "cmake", "gnumake", "pkg-config", "just", "protobuf"), "Compilers, Runtimes & Build Tools"),
    (("awscli", "aws-vault", "google-cloud-sdk", "opentofu", "terraform", "cf2tf", "docker", "kubectl", "kubernetes", "helm"), "Cloud, Containers & Infrastructure"),
    (("curl", "wget", "openssh", "socat", "bind", "dnsutils", "lsof", "iproute", "inetutils"), "Networking, HTTP & Remote Access"),
    (("gnupg", "pass", "openssl", "trufflehog", "yubikey", "opensc", "pcsclite", "libfido2"), "Security, Crypto & Identity"),
    (("ffmpeg", "imagemagick", "netpbm", "android", "maestro", "qgis", "gdal", "blender"), "Media, Graphics & Mobile/GIS"),
    (("procps", "psmisc", "util-linux", "watch", "xdg-utils"), "Processes, Hardware & OS Administration"),
    (("postgresql", "sqlite", "redis", "duckdb", "mysql"), "Data, Databases & Messaging"),
)

PURPOSE_KEYWORD_THEMES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b(git|pull request|commit|repository|subversion|vcs)\b", re.I), "Version Control & Code Review"),
    (re.compile(r"\b(llm|mcp|coding agent|language model)\b", re.I), "AI Agents & Orchestration"),
    (re.compile(r"\b(terminal|zsh|bash|tmux|prompt|fuzzy finder)\b", re.I), "Shell, Terminal & Multiplexing"),
    (re.compile(r"\b(pdf|editor|neovim|roff|typeset|manual page)\b", re.I), "Editors & Document Tooling"),
    (re.compile(r"\b(nix|derivation|flake|homebrew|package manager)\b", re.I), "Nix & Package Management"),
    (re.compile(r"\b(compiler|linker|debugger|assembler|bytecode|java|python|ruby|perl|rust|cargo|golang)\b", re.I), "Compilers, Runtimes & Build Tools"),
    (re.compile(r"\b(aws|cloud|kubernetes|container|docker|terraform|opentofu)\b", re.I), "Cloud, Containers & Infrastructure"),
    (re.compile(r"\b(socket|http|tcp|udp|dns|ip4|ip6|ipv4|ipv6|ssh|network|packet|interface|url)\b", re.I), "Networking, HTTP & Remote Access"),
    (re.compile(r"\b(crypt|cipher|certificate|x\.?509|pgp|gpg|keychain|smartcard|yubikey|checksum|digest|authentication|privilege)\b", re.I), "Security, Crypto & Identity"),
    (re.compile(r"\b(image|audio|video|bitmap|pixel|raster|font|media|android|gis)\b", re.I), "Media, Graphics & Mobile/GIS"),
    (re.compile(r"\b(sql|database|postgres|sqlite|redis)\b", re.I), "Data, Databases & Messaging"),
    (re.compile(r"\b(process|daemon|kernel|filesystem|mount|disk|hardware|power|clipboard|plist|service)\b", re.I), "Processes, Hardware & OS Administration"),
    (re.compile(r"\b(archive|compress|directory|regex|pattern|json|yaml|csv|line|stream|file)\b", re.I), "Files, Search & Text Processing"),
)

NIX_STORE_RE = re.compile(r"^/nix/store/[a-z0-9]{32}-([^/]+)")
NIX_PKG_VERSION_RE = re.compile(r"^(.+?)-(\d.*)$")
NIX_OUT_SUFFIX_RE = re.compile(r"-(bin|out|dev|lib|man|doc|tools)$")
BREW_CELLAR_RE = re.compile(r"^/(?:opt/homebrew|usr/local)/Cellar/([^/]+)/")
BREW_OPT_RE = re.compile(r"^/(?:opt/homebrew|usr/local)/opt/([^/]+)/")
NIX_WRAPPER_TARGET_RE = re.compile(
    r"""exec(?:\s+-a\s+(?:"\$0"|'\$0'|\$0|\S+))?\s+["']?(/nix/store/[^\s"']+)["']?"""
)
ENV_VAR_TOKEN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
ROFF_ESCAPE_RE = re.compile(r"\\f(?:\([A-Za-z0-9]{2}|\[[^\]]*\]|[A-Za-z0-9])|\\&|\\e")
SO_INCLUDE_RE = re.compile(r"^\.so\s+(\S+)", re.M)
MDOC_ND_RE = re.compile(r"^\.Nd\s+(.+)$", re.M)
ROFF_SH_NAME_RE = re.compile(
    r'^\.(?:SH|Sh)\s+"?NAME"?\s*\n+((?:(?!^\.(?:SH|Sh|SS|Ss)\b).+\n?){1,6})',
    re.M,
)
PY_DOCSTRING_RE = re.compile(
    r'^(?:\s*#[^\n]*\n|\s*\n)*(?:"""(.*?)"""|\'\'\'(.*?)\'\'\')',
    re.S,
)
SKIP_COMMENT_RE = re.compile(
    r"^(?:!|\s*-\*-|\s*coding[:=]|\s*shellcheck\b|\s*vim:|\s*eslint|\s*copyright\b|\s*spdx-license|\s*license\b|\s*author\b|\s*set\s+-)",
    re.I,
)


DEFAULT_TOP_PERCENT: float = 35.0
ZSH_EXT_HIST_RE = re.compile(r"^:\s*\d+:\d+;(.*)$")
BASH_TS_HIST_RE = re.compile(r"^#\d{9,11}$")
HIST_CMD_SPLIT_RE = re.compile(r"(?:&&|\|\||;|\||\n)")
VALID_HIST_CMD_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.@+-]*$")
HIST_SKIP_KEYWORDS: frozenset[str] = frozenset(
    {"if", "then", "elif", "else", "do", "while", "until", "!", "{"}
)


@dataclasses.dataclass
class CommandEntry:
    id: str
    name: str
    kind: str
    subkind: str
    theme: str
    origin: str
    purpose: str
    package: str = ""
    path: str = ""
    realpath: str = ""
    target: str = ""
    shadows: str = ""
    is_shadowed: bool = False
    hits: int = 0
    score: float = 0.0

    def to_dict(self) -> dict[str, object]:
        return dataclasses.asdict(self)


class Ansi:
    RESET = "\033[0m"
    BOLD = "\033[1m"
    DIM = "\033[2m"
    CYAN = "\033[36m"
    BLUE = "\033[34m"
    GREEN = "\033[32m"
    YELLOW = "\033[33m"
    MAGENTA = "\033[35m"
    RED = "\033[31m"
    GRAY = "\033[90m"


KIND_COLORS: dict[str, str] = {
    "binary": Ansi.GREEN,
    "nix-wrapper": Ansi.CYAN,
    "shell-script": Ansi.YELLOW,
    "script": Ansi.MAGENTA,
    "alias": Ansi.BLUE,
    "function": Ansi.BLUE,
    "executable": Ansi.GRAY,
}


def inspect_file_structure(path: str, realpath: str, _depth: int = 0) -> tuple[str, str, str]:
    """Classify an executable file into (kind, subkind, wrapper_target) from header bytes."""
    try:
        with open(realpath, "rb") as fh:
            head = fh.read(2048)
    except OSError:
        if realpath.lower().endswith(".exe"):
            return ("binary", "pe/windows", "")
        return ("executable", "unreadable", "")

    if len(head) >= 4:
        magic4 = head[:4]
        if magic4 == b"\xcf\xfa\xed\xfe":
            cputype = int.from_bytes(head[4:8], "little") if len(head) >= 8 else 0
            if cputype == 0x0100000C:
                return ("binary", "mach-o arm64", "")
            if cputype == 0x01000007:
                return ("binary", "mach-o x86_64", "")
            return ("binary", "mach-o 64-bit", "")
        if magic4 == b"\xce\xfa\xed\xfe":
            return ("binary", "mach-o 32-bit", "")
        if magic4 in (b"\xfe\xed\xfa\xcf", b"\xfe\xed\xfa\xce"):
            return ("binary", "mach-o", "")
        if magic4 in (b"\xca\xfe\xba\xbe", b"\xca\xfe\xba\xbf", b"\xbe\xba\xfe\xca"):
            narch = int.from_bytes(head[4:8], "big") if len(head) >= 8 else 0
            if 1 <= narch <= 16:
                return ("binary", "mach-o universal", "")
            return ("executable", "java-class", "")
        if magic4 == b"\x7fELF":
            elf_cls = head[4] if len(head) >= 5 else 0
            if elf_cls == 2:
                return ("binary", "elf 64-bit", "")
            if elf_cls == 1:
                return ("binary", "elf 32-bit", "")
            return ("binary", "elf", "")

    if head.startswith(b"MZ"):
        return ("binary", "pe/windows", "")

    if head.startswith(b"#!"):
        lines = head.splitlines()
        shebang = lines[0][2:].decode("utf-8", errors="replace").strip()
        interp = _parse_shebang_interpreter(shebang)

        if _depth == 0 and realpath.startswith("/nix/store/") and interp in SHELL_INTERPRETERS:
            text = head.decode("utf-8", errors="replace")
            wrapped = _detect_nix_wrapper_target(text)
            if wrapped:
                if os.path.exists(wrapped):
                    w_kind, w_sub, _ = inspect_file_structure(wrapped, os.path.realpath(wrapped), _depth=1)
                    wrapped_label = w_kind if w_kind == "binary" else w_sub
                else:
                    wrapped_label = "wrapped"
                return ("nix-wrapper", wrapped_label, wrapped)

        if interp in SHELL_INTERPRETERS:
            return ("shell-script", interp, "")
        return ("script", interp or "script", "")

    if realpath.lower().endswith(".exe"):
        return ("binary", "pe/windows", "")
    if realpath.lower().endswith(".ps1"):
        return ("script", "pwsh", "")
    if realpath.lower().endswith(".sh"):
        return ("shell-script", "sh", "")

    # Text file without shebang that has +x behaves as POSIX shell script via execvp fallback.
    if head and b"\x00" not in head[:512]:
        return ("shell-script", "sh (no-shebang)", "")

    return ("executable", "executable", "")


def _parse_shebang_interpreter(shebang: str) -> str:
    if not shebang:
        return ""
    tokens = shebang.split()
    if not tokens:
        return ""
    prog = os.path.basename(tokens[0])
    idx = 1
    if prog == "env":
        while idx < len(tokens):
            tok = tokens[idx]
            if tok in ("-S", "--split-string", "-i", "--ignore-environment", "-0"):
                idx += 1
                continue
            if tok in ("-u", "--unset", "-C", "--chdir", "-P"):
                idx += 2
                continue
            if tok.startswith("-") or ENV_VAR_TOKEN_RE.match(tok):
                idx += 1
                continue
            prog = os.path.basename(tok)
            break
        else:
            return "env"

    prog_clean = re.sub(r"(\d+(?:\.\d+)*)$", "", prog).rstrip("-.")
    if not prog_clean:
        prog_clean = prog
    if prog in INTERPRETER_ALIASES:
        return INTERPRETER_ALIASES[prog]
    if prog_clean in INTERPRETER_ALIASES:
        return INTERPRETER_ALIASES[prog_clean]
    return prog_clean.lower()


def _detect_nix_wrapper_target(script_text: str) -> str:
    for match in NIX_WRAPPER_TARGET_RE.finditer(script_text):
        candidate = match.group(1)
        base = os.path.basename(candidate)
        if (base.startswith(".") and ("wrapped" in base)) or "NIX_PROFILES" in script_text:
            return candidate
    return ""


def resolve_origin_and_package(path: str, realpath: str, home_str: str) -> tuple[str, str]:
    """Determine (origin, package_name) from both entry path and resolved realpath."""
    for candidate in (realpath, path):
        if not candidate:
            continue
        m_nix = NIX_STORE_RE.match(candidate)
        if m_nix:
            drv_name = m_nix.group(1)
            drv_name = NIX_OUT_SUFFIX_RE.sub("", drv_name)
            m_ver = NIX_PKG_VERSION_RE.match(drv_name)
            pkg = m_ver.group(1) if m_ver else drv_name
            return ("nix", pkg)

        m_cellar = BREW_CELLAR_RE.match(candidate)
        if m_cellar:
            return ("homebrew", m_cellar.group(1))
        m_opt = BREW_OPT_RE.match(candidate)
        if m_opt:
            return ("homebrew", m_opt.group(1))

    if path.startswith(("/opt/homebrew/", "/usr/local/Homebrew/")):
        return ("homebrew", "")

    for candidate in (realpath, path):
        if candidate.startswith("/mnt/") and len(candidate) > 6 and candidate[5].isalpha() and candidate[6] == "/":
            return ("wsl-win", "windows-interop")

    if home_str and (path.startswith(home_str + "/") or realpath.startswith(home_str + "/")):
        pkg = _infer_local_package(path, realpath, home_str)
        return ("local", pkg)

    if path.startswith(("/usr/local/", "/opt/")):
        return ("local", "")

    return ("system", "")


def _infer_local_package(path: str, realpath: str, home_str: str) -> str:
    for candidate in (path, realpath):
        if not candidate.startswith(home_str + "/"):
            continue
        rel = candidate[len(home_str) + 1 :]
        if rel.startswith("google-cloud-sdk/"):
            return "google-cloud-sdk"
        if "Android/sdk/" in rel or "Android/Sdk/" in rel:
            return "android-sdk"
        if rel.startswith(".config/zsh/plugins/"):
            parts = rel.split("/")
            if len(parts) >= 4:
                return parts[3]
        if rel.startswith((".cargo/bin/", ".local/share/cargo/bin/")):
            return "cargo"
        if rel.startswith("go/bin/"):
            return "go"
        if rel.startswith(".local/share/npm/bin/"):
            return "npm"
        if rel.startswith(".local/share/mise/"):
            return "mise"
        if rel.startswith(".pyenv/"):
            return "pyenv"
        if rel.startswith(".rbenv/"):
            return "rbenv"
        if rel.startswith(".mix/"):
            return "mix"
        if rel.startswith(".gemini/antigravity-cli/"):
            return "antigravity-cli"
    return ""


def parse_shell_state(raw: bytes) -> tuple[dict[str, tuple[str, str]], dict[str, tuple[str, str]]]:
    """Parse NUL-delimited shell dump into aliases and functions maps.

    Record layout:
      alias\\0<name>\\0<subtype>\\0<expansion>\\0
      function\\0<name>\\0<source_path>\\0<first_line>\\0
    """
    aliases: dict[str, tuple[str, str]] = {}
    functions: dict[str, tuple[str, str]] = {}
    if not raw:
        return aliases, functions

    tokens = raw.split(b"\x00")
    idx = 0
    limit = len(tokens)
    while idx + 3 < limit:
        rec_type = tokens[idx].decode("utf-8", errors="replace")
        if not rec_type:
            idx += 1
            continue
        name = tokens[idx + 1].decode("utf-8", errors="replace")
        meta = tokens[idx + 2].decode("utf-8", errors="replace")
        val = tokens[idx + 3].decode("utf-8", errors="replace")
        idx += 4
        if not name:
            continue
        if rec_type == "alias":
            aliases[name] = (meta or "alias", val)
        elif rec_type == "function":
            functions[name] = (meta, val)
    return aliases, functions


def build_man_index(extra_roots: Iterable[Path] | None = None) -> dict[str, Path]:
    """Index man1, man8, and man6 manual page files by command name."""
    roots: list[Path] = []
    seen_roots: set[Path] = set()

    def _add_root(p: Path) -> None:
        if p not in seen_roots and p.is_dir():
            seen_roots.add(p)
            roots.append(p)

    if extra_roots:
        for r in extra_roots:
            _add_root(r)

    manpath_env = os.environ.get("MANPATH", "")
    for seg in manpath_env.split(":"):
        if seg:
            _add_root(Path(seg))

    home = Path.home()
    user = os.environ.get("USER") or getpass.getuser()
    for default_root in (
        home / ".nix-profile/share/man",
        Path(f"/etc/profiles/per-user/{user}/share/man"),
        Path("/run/current-system/sw/share/man"),
        Path("/nix/var/nix/profiles/default/share/man"),
        Path("/opt/homebrew/share/man"),
        Path("/usr/local/share/man"),
        Path("/usr/share/man"),
    ):
        _add_root(default_root)

    index: dict[str, Path] = {}
    for root in roots:
        for sec in ("man1", "man8", "man6"):
            sec_dir = root / sec
            if not sec_dir.is_dir():
                continue
            try:
                entries = os.scandir(sec_dir)
            except OSError:
                continue
            with entries:
                for entry in entries:
                    fname = entry.name
                    if fname.endswith(".gz"):
                        fname = fname[:-3]
                    dot = fname.rfind(".")
                    if dot <= 0:
                        continue
                    cmd = fname[:dot]
                    if cmd not in index:
                        index[cmd] = Path(entry.path)
    return index


def find_store_manpage(cmd: str, realpath: str) -> Path | None:
    """Locate a manpage adjacent to a Nix store or Homebrew Cellar binary."""
    if not realpath:
        return None
    bin_dir = Path(realpath).parent
    if bin_dir.name not in ("bin", "sbin"):
        return None
    prefix = bin_dir.parent
    candidates = [prefix / "share/man"]
    prefix_str = str(prefix)
    if prefix_str.startswith("/nix/store/") and prefix_str.endswith("-bin"):
        candidates.append(Path(prefix_str[:-4] + "-man") / "share/man")

    for man_root in candidates:
        if not man_root.is_dir():
            continue
        for sec_num in ("1", "8", "6"):
            sec_dir = man_root / f"man{sec_num}"
            for suffix in (f"{cmd}.{sec_num}", f"{cmd}.{sec_num}.gz"):
                cand = sec_dir / suffix
                if cand.is_file():
                    return cand
    return None


def parse_manpage_summary(man_path: Path, _depth: int = 0) -> str:
    """Extract the one-line summary from a roff or mdoc manual page."""
    if _depth > 2:
        return ""
    try:
        if man_path.name.endswith(".gz"):
            with gzip.open(man_path, "rt", encoding="utf-8", errors="replace") as fh:
                text = fh.read(8192)
        else:
            with open(man_path, "r", encoding="utf-8", errors="replace") as fh:
                text = fh.read(8192)
    except OSError:
        return ""

    m_so = SO_INCLUDE_RE.search(text)
    if m_so and len(text.strip().splitlines()) <= 5:
        target_rel = m_so.group(1).strip()
        man_root = man_path.parent.parent
        for cand in (man_root / target_rel, man_root / (target_rel + ".gz"), man_path.parent / Path(target_rel).name):
            if cand.is_file():
                return parse_manpage_summary(cand, _depth=_depth + 1)

    m_nd = MDOC_ND_RE.search(text)
    if m_nd:
        cleaned = _clean_roff_text(m_nd.group(1)).strip().strip('"')
        if cleaned:
            return _capitalize_first(cleaned)

    m_sh = ROFF_SH_NAME_RE.search(text)
    if m_sh:
        lines: list[str] = []
        for raw_line in m_sh.group(1).splitlines():
            stripped = raw_line.strip()
            if not stripped or stripped == "." or stripped.startswith(('.\\"', "'\\\"", ".PP", ".LP", ".sp", ".br", ".PD")):
                continue
            if stripped.startswith("."):
                # Macro lines such as `.B foo \- bar` inside NAME
                stripped = re.sub(r"^\.[A-Za-z]{1,3}\s+", "", stripped)
            lines.append(stripped)
        block = _clean_roff_text(" ".join(lines))
        for sep in (" - ", " -- ", " — ", " – "):
            if sep in block:
                desc = block.split(sep, 1)[1].strip()
                if desc:
                    return _capitalize_first(desc)
    return ""


def _clean_roff_text(text: str) -> str:
    out = ROFF_ESCAPE_RE.sub("", text)
    out = (
        out.replace("\\-", "-")
        .replace("\\(em", "-")
        .replace("\\(en", "-")
        .replace("\\(aq", "'")
        .replace("\\(dq", '"')
        .replace("\\ ", " ")
        .replace("\\~", " ")
    )
    out = re.sub(r"\s+", " ", out).strip()
    return out


def extract_script_purpose(realpath: str, kind: str, subkind: str) -> str:
    """Extract a module docstring or top-of-file descriptive comment from a script."""
    if kind not in ("shell-script", "script") or not realpath:
        return ""
    try:
        with open(realpath, "rb") as fh:
            chunk = fh.read(4096)
    except OSError:
        return ""
    if b"\x00" in chunk[:512]:
        return ""
    text = chunk.decode("utf-8", errors="replace")

    if subkind == "python":
        m_doc = PY_DOCSTRING_RE.match(text)
        if m_doc:
            doc = (m_doc.group(1) or m_doc.group(2) or "").strip()
            first_para = doc.split("\n\n", 1)[0]
            first_line = " ".join(line.strip() for line in first_para.splitlines() if line.strip())
            if first_line:
                return _capitalize_first(first_line.rstrip("."))

    comment_lines: list[str] = []
    started = False
    for line in text.splitlines()[:35]:
        stripped = line.strip()
        if not stripped:
            if started:
                break
            continue
        if stripped.startswith("#!"):
            continue
        if stripped.startswith("#"):
            body = stripped.lstrip("#").strip()
            if not body or SKIP_COMMENT_RE.match(body):
                continue
            if re.fullmatch(r"[-=*#~_]{3,}", body):
                continue
            # Handle explicit `Description: ...` or `Synopsis: ...` tags cleanly
            body = re.sub(r"^(?:description|purpose|summary)\s*:\s*", "", body, flags=re.I)
            if len(body) >= 8:
                comment_lines.append(body)
                started = True
                if len(comment_lines) >= 1:
                    break
        elif stripped.startswith("//") and subkind in ("node", "deno", "bun", "swift", "dtrace"):
            body = stripped[2:].strip()
            if len(body) >= 8 and not SKIP_COMMENT_RE.match(body):
                comment_lines.append(body)
                break
        else:
            # Allow skipping `export PATH=...` / `set -euo pipefail` preamble generated by writeShellApplication
            if stripped.startswith(("set ", "export PATH=", "PATH=")):
                continue
            break

    if comment_lines:
        return _capitalize_first(comment_lines[0].rstrip("."))
    return ""


def extract_primary_command(snippet: str) -> str:
    """Extract the underlying target command name from an alias or short shell snippet."""
    if not snippet:
        return ""
    first_stmt = re.split(r"(?:&&|\|\||;|\||\n)", snippet, maxsplit=1)[0].strip()
    if not first_stmt:
        return ""
    try:
        tokens = shlex.split(first_stmt, comments=False)
    except ValueError:
        tokens = first_stmt.split()

    idx = 0
    while idx < len(tokens):
        tok = tokens[idx]
        if ENV_VAR_TOKEN_RE.match(tok):
            idx += 1
            continue
        base = os.path.basename(tok)
        if base in TRANSPARENT_WRAPPERS:
            idx += 1
            while idx < len(tokens) and tokens[idx].startswith("-"):
                idx += 1
            continue
        if base in ("source", ".") and idx + 1 < len(tokens):
            # Look after `source ... && cmd`
            rest = re.split(r"(?:&&|;)", snippet, maxsplit=1)
            if len(rest) > 1:
                return extract_primary_command(rest[1])
        return base
    return ""


def classify_theme(
    name: str,
    kind: str,
    subkind: str,
    origin: str,
    package: str,
    purpose: str,
    target_cmd: str = "",
) -> str:
    """Assign one of the 14 canonical thematic categories."""
    if name in EXACT_THEMES:
        return EXACT_THEMES[name]

    # Strip leading dot/underscore wrapper conventions for secondary check
    clean_name = name.lstrip("_.")
    if clean_name in EXACT_THEMES:
        return EXACT_THEMES[clean_name]

    if target_cmd and target_cmd != name:
        if target_cmd in EXACT_THEMES:
            return EXACT_THEMES[target_cmd]
        lower_target = target_cmd.lower()
        for prefixes, theme in PREFIX_THEME_RULES:
            if any(lower_target.startswith(p) for p in prefixes):
                return theme

    lower_name = name.lower()
    for prefixes, theme in PREFIX_THEME_RULES:
        if any(lower_name.startswith(p) for p in prefixes):
            return theme

    if package:
        lower_pkg = package.lower()
        for pkg_keys, theme in PACKAGE_THEME_HINTS:
            if any(k in lower_pkg for k in pkg_keys):
                return theme

    if subkind == "dtrace":
        return "Compilers, Runtimes & Build Tools"

    if purpose:
        for pattern, theme in PURPOSE_KEYWORD_THEMES:
            if pattern.search(purpose):
                return theme

    if kind == "function" and name.startswith("_"):
        return "Shell, Terminal & Multiplexing"

    return "System & General Utilities"


def fallback_purpose(
    name: str,
    kind: str,
    subkind: str,
    origin: str,
    package: str,
    path: str,
) -> str:
    """Produce a grounded fallback description when no manpage or header exists."""
    if package == "git-extra-commands" or name.startswith("git-"):
        sub = name[4:].replace("-", " ") if name.startswith("git-") else name
        return f"Git helper command ({sub})"
    if package == "google-cloud-sdk":
        return "Google Cloud SDK command-line utility"
    if package == "android-sdk":
        return "Android SDK platform/emulator tool"
    if package:
        return f"Executable provided by {package} ({origin})"
    if origin == "wsl-win":
        return "Windows interop executable exposed on WSL PATH"
    if origin == "homebrew":
        return "Homebrew-installed CLI executable"
    if origin == "nix":
        return "Nix-packaged executable"
    if origin == "local":
        if kind in ("shell-script", "script"):
            return f"User-local {subkind} script ({_short_path(path)})"
        return f"User-local executable ({_short_path(path)})"
    if kind in ("shell-script", "script"):
        return f"System {subkind} script"
    return "System command-line executable"


def _decode_zsh_metafied(raw: bytes) -> str:
    """Decode Zsh metafied byte sequences (0x83 followed by byte ^ 0x20)."""
    if b"\x83" not in raw:
        return raw.decode("utf-8", errors="replace")
    out = bytearray()
    idx = 0
    limit = len(raw)
    while idx < limit:
        b = raw[idx]
        if b == 0x83 and idx + 1 < limit:
            out.append(raw[idx + 1] ^ 0x20)
            idx += 2
        else:
            out.append(b)
            idx += 1
    return out.decode("utf-8", errors="replace")


def _record_history_command(command_line: str, counts: Counter[str]) -> None:
    if not command_line:
        return
    for seg in HIST_CMD_SPLIT_RE.split(command_line):
        seg = seg.strip()
        if not seg or seg.startswith("#"):
            continue
        tokens = seg.split()
        idx = 0
        n = len(tokens)
        while idx < n:
            tok = tokens[idx]
            if ENV_VAR_TOKEN_RE.match(tok):
                idx += 1
                continue
            if tok in HIST_SKIP_KEYWORDS:
                idx += 1
                continue
            if tok.startswith(("-", "$", "<", ">", "'", '"', "(", ")", "{", "}")):
                break
            base = os.path.basename(tok)
            if not base or not VALID_HIST_CMD_RE.match(base):
                break
            counts[base] += 1
            if base in TRANSPARENT_WRAPPERS:
                idx += 1
                if base == "aws-vault" and idx < n and tokens[idx] == "exec":
                    while idx < n and tokens[idx] != "--":
                        idx += 1
                    if idx < n and tokens[idx] == "--":
                        idx += 1
                    continue
                while idx < n and (tokens[idx].startswith("-") or ENV_VAR_TOKEN_RE.match(tokens[idx])):
                    idx += 1
                continue
            if base == "git":
                j = idx + 1
                while j < n and tokens[j].startswith("-"):
                    j += 2 if tokens[j] in ("-C", "-c", "--git-dir", "--work-tree") else 1
                if j < n:
                    sub = os.path.basename(tokens[j])
                    if sub and VALID_HIST_CMD_RE.match(sub):
                        counts[f"git-{sub}"] += 1
            break


def collect_usage_counts(
    home_dir: Path | None = None,
    histfile_env: str | None = None,
) -> Counter[str]:
    """Scan local shell histories (zsh, bash, fish, atuin) read-only for command hit counts."""
    counts: Counter[str] = Counter()
    home = (home_dir or Path.home()).resolve()
    candidates: list[tuple[str, Path]] = []
    seen: set[Path] = set()

    def _add(kind: str, path: Path) -> None:
        try:
            resolved = path.resolve()
        except OSError:
            resolved = path
        if resolved not in seen and path.is_file():
            seen.add(resolved)
            candidates.append((kind, path))

    raw_histfile = histfile_env if histfile_env is not None else (os.environ.get("HISTFILE", "") if home_dir is None else "")
    if raw_histfile:
        _add("zsh", Path(raw_histfile))

    if home_dir is None and os.environ.get("ZDOTDIR"):
        zd = Path(os.environ["ZDOTDIR"])
        _add("zsh", zd / ".zsh_history")
        _add("zsh", zd / "history")

    _add("zsh", home / ".config/zsh/.zsh_history")
    _add("zsh", home / ".config/zsh/history")
    _add("zsh", home / ".local/share/zsh/history")
    _add("zsh", home / ".zsh_history")
    _add("zsh", home / ".zhistory")
    _add("bash", home / ".bash_history")
    _add("bash", home / ".local/share/bash/history")
    _add("fish", home / ".local/share/fish/fish_history")
    _add("atuin", home / ".local/share/atuin/history.db")

    for kind, path in candidates:
        if kind == "zsh":
            try:
                text = _decode_zsh_metafied(path.read_bytes())
            except OSError:
                continue
            buf: list[str] = []
            for raw_line in text.splitlines():
                m = ZSH_EXT_HIST_RE.match(raw_line)
                if m and not buf:
                    body = m.group(1)
                else:
                    body = raw_line
                if body.endswith("\\"):
                    buf.append(body[:-1])
                else:
                    buf.append(body)
                    _record_history_command("\n".join(buf).strip(), counts)
                    buf = []
            if buf:
                _record_history_command("\n".join(buf).strip(), counts)
        elif kind == "bash":
            try:
                text = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            for raw_line in text.splitlines():
                stripped = raw_line.strip()
                if stripped and not BASH_TS_HIST_RE.match(stripped):
                    _record_history_command(stripped, counts)
        elif kind == "fish":
            try:
                text = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            for raw_line in text.splitlines():
                if raw_line.startswith("- cmd:"):
                    _record_history_command(raw_line[6:].strip().replace("\\n", "\n"), counts)
        elif kind == "atuin":
            try:
                conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
                cur = conn.cursor()
                cur.execute("SELECT command FROM history WHERE deleted_at IS NULL")
                for (cmd_str,) in cur.fetchall():
                    if cmd_str:
                        _record_history_command(str(cmd_str), counts)
                conn.close()
            except (sqlite3.Error, OSError):
                continue

    return counts


def compute_signal_score(entry: CommandEntry, has_doc_purpose: bool = False) -> float:
    """Score a command entry by empirical history usage, shell surface, curation, and package role."""
    score = 0.0
    if entry.hits > 0:
        score += 1000.0 + 100.0 * math.log1p(entry.hits)

    if entry.kind == "alias":
        score += 500.0
    elif entry.kind == "function":
        if entry.name.startswith("_"):
            score -= 100.0
        elif not entry.path or ("/oh-my-zsh/" not in entry.path and "/share/zsh/" not in entry.path):
            score += 500.0
        else:
            score += 80.0

    if entry.name in CURATED_PURPOSES:
        score += 300.0
    elif entry.name in EXACT_THEMES:
        score += 180.0
    elif has_doc_purpose and entry.origin in ("local", "nix"):
        score += 220.0 if entry.origin == "local" else 150.0

    pkg = entry.package.lower()
    name_l = entry.name.lower()
    if pkg and (name_l == pkg or pkg.startswith(name_l) or name_l in pkg):
        score += 140.0

    origin_bonus = {
        "shell": 90.0,
        "nix": 70.0,
        "local": 55.0,
        "homebrew": 30.0,
        "wsl-win": 25.0,
        "system": 0.0,
    }
    score += origin_bonus.get(entry.origin, 0.0)

    if "/sbin/" in entry.path:
        score -= 25.0
    if entry.is_shadowed:
        score -= 200.0
    return round(score, 2)


def select_top_entries(
    entries: list[CommandEntry],
    top_percent: float | None,
) -> list[CommandEntry]:
    """Retain the top `top_percent`% highest-signal entries while preserving display order."""
    if top_percent is None or top_percent >= 100.0 or not entries:
        return list(entries)
    pct = max(1.0, min(100.0, float(top_percent)))
    keep_count = max(1, round(len(entries) * pct / 100.0))
    if keep_count >= len(entries):
        return list(entries)
    ranked = sorted(
        entries,
        key=lambda e: (-e.score, -e.hits, THEME_ORDER.get(e.theme, 99), e.name.lower(), e.id),
    )
    retained_ids = {e.id for e in ranked[:keep_count]}
    return [e for e in entries if e.id in retained_ids]


def collect_catalog(
    environ_path: str | None = None,
    shell_state_bytes: bytes = b"",
    include_all: bool = False,
    include_shadowed: bool = False,
    extra_man_roots: Iterable[Path] | None = None,
    home_dir: Path | None = None,
    usage_counts: Counter[str] | None = None,
) -> list[CommandEntry]:
    """Scan PATH and optional shell state to build the full classified command catalog."""
    raw_path = os.environ.get("PATH", "") if environ_path is None else environ_path
    home_str = str((home_dir or Path.home()).resolve())
    hits_map = usage_counts if usage_counts is not None else Counter()
    aliases, functions = parse_shell_state(shell_state_bytes)
    man_index = build_man_index(extra_man_roots)
    man_cache: dict[Path, str] = {}

    def _get_man_desc(cmd_name: str, realpath: str) -> str:
        mp = man_index.get(cmd_name)
        if mp is None and realpath:
            mp = find_store_manpage(cmd_name, realpath)
        if mp is None:
            return ""
        if mp not in man_cache:
            man_cache[mp] = parse_manpage_summary(mp)
        return man_cache[mp]

    # 1. Enumerate PATH directories in precedence order, deduplicating repeated dirs/realpaths per name.
    primary_path_by_name: dict[str, tuple[str, str]] = {}
    shadowed_paths: list[tuple[str, str, str, str]] = []  # (name, path, realpath, primary_path)
    seen_realpaths_by_name: dict[str, set[str]] = defaultdict(set)
    visited_dirs: set[str] = set()

    for seg in raw_path.split(":"):
        if not seg:
            continue
        norm_dir = os.path.normpath(seg)
        if norm_dir in visited_dirs or not os.path.isdir(norm_dir):
            continue
        visited_dirs.add(norm_dir)
        try:
            dir_iter = os.scandir(norm_dir)
        except OSError:
            continue
        with dir_iter:
            dir_entries = sorted(dir_iter, key=lambda e: e.name)
            for dent in dir_entries:
                cmd_name = dent.name
                if cmd_name.startswith(".") and not include_all:
                    continue
                full_path = os.path.join(norm_dir, cmd_name)
                try:
                    if not dent.is_file() or not os.access(full_path, os.X_OK):
                        continue
                except OSError:
                    continue
                real = os.path.realpath(full_path)
                if real in seen_realpaths_by_name[cmd_name]:
                    continue
                seen_realpaths_by_name[cmd_name].add(real)
                if cmd_name not in primary_path_by_name:
                    primary_path_by_name[cmd_name] = (full_path, real)
                else:
                    shadowed_paths.append(
                        (cmd_name, full_path, real, primary_path_by_name[cmd_name][0])
                    )

    entries: list[CommandEntry] = []

    # 2. Materialize active shell aliases
    for name in sorted(aliases):
        sub, expansion = aliases[name]
        target_cmd = extract_primary_command(expansion)
        one_line_exp = " ".join(expansion.splitlines()).strip()
        purpose = CURATED_PURPOSES.get(name) or f"Alias for `{_truncate(one_line_exp, 88)}`"
        shadows_bin = primary_path_by_name[name][0] if name in primary_path_by_name else ""
        theme = classify_theme(
            name=name,
            kind="alias",
            subkind=sub,
            origin="shell",
            package="",
            purpose=purpose,
            target_cmd=target_cmd,
        )
        alias_entry = CommandEntry(
            id=f"alias:{name}",
            name=name,
            kind="alias",
            subkind=sub,
            theme=theme,
            origin="shell",
            purpose=purpose,
            target=expansion,
            shadows=shadows_bin,
            hits=hits_map.get(name, 0),
        )
        alias_entry.score = compute_signal_score(alias_entry)
        entries.append(alias_entry)

    # 3. Materialize active shell functions (hiding _* completion/widget internals unless --all)
    for name in sorted(functions):
        if name.startswith("_") and not include_all:
            continue
        source_file, first_line = functions[name]
        target_cmd = extract_primary_command(first_line)
        clean_first = " ".join(first_line.splitlines()).strip()
        if name in CURATED_PURPOSES:
            purpose = CURATED_PURPOSES[name]
        elif clean_first.startswith("#") and len(clean_first.lstrip("#").strip()) >= 6:
            purpose = _capitalize_first(clean_first.lstrip("#").strip())
        elif name.startswith("_"):
            purpose = "Shell completion or widget helper function"
        elif target_cmd:
            purpose = f"Shell function invoking `{target_cmd}`"
        elif source_file:
            purpose = f"Shell function defined in {_short_path(source_file, home_str)}"
        else:
            purpose = "Interactive shell function"

        shadows_bin = primary_path_by_name[name][0] if name in primary_path_by_name else ""
        theme = classify_theme(
            name=name,
            kind="function",
            subkind="shell function",
            origin="shell",
            package="",
            purpose=purpose,
            target_cmd=target_cmd,
        )
        fn_entry = CommandEntry(
            id=f"function:{name}",
            name=name,
            kind="function",
            subkind="shell function",
            theme=theme,
            origin="shell",
            purpose=purpose,
            path=source_file,
            target=clean_first,
            shadows=shadows_bin,
            hits=hits_map.get(name, 0),
        )
        fn_entry.score = compute_signal_score(fn_entry)
        entries.append(fn_entry)

    # 4. Materialize primary PATH executables
    def _build_path_entry(
        cmd_name: str,
        full_path: str,
        real: str,
        is_shadowed_flag: bool,
        shadowed_by: str = "",
    ) -> CommandEntry:
        kind, subkind, wrapped_target = inspect_file_structure(full_path, real)
        origin, package = resolve_origin_and_package(full_path, real, home_str)
        script_doc = extract_script_purpose(real, kind, subkind) or (
            extract_script_purpose(wrapped_target, "script", subkind) if wrapped_target else ""
        )
        purpose = (
            CURATED_PURPOSES.get(cmd_name)
            or _get_man_desc(cmd_name, real)
            or script_doc
            or fallback_purpose(cmd_name, kind, subkind, origin, package, full_path)
        )
        theme = classify_theme(
            name=cmd_name,
            kind=kind,
            subkind=subkind,
            origin=origin,
            package=package,
            purpose=purpose,
        )
        path_entry = CommandEntry(
            id=f"path:{cmd_name}:{full_path}",
            name=cmd_name,
            kind=kind,
            subkind=subkind,
            theme=theme,
            origin=origin,
            package=package,
            purpose=purpose,
            path=full_path,
            realpath=real if real != full_path else "",
            target=wrapped_target,
            shadows=shadowed_by,
            is_shadowed=is_shadowed_flag,
            hits=hits_map.get(cmd_name, 0),
        )
        path_entry.score = compute_signal_score(path_entry, has_doc_purpose=bool(script_doc))
        return path_entry

    for cmd_name in sorted(primary_path_by_name):
        full_path, real = primary_path_by_name[cmd_name]
        overridden_by = ""
        if cmd_name in aliases:
            overridden_by = f"alias:{cmd_name}"
        elif cmd_name in functions and (include_all or not cmd_name.startswith("_")):
            overridden_by = f"function:{cmd_name}"
        entries.append(
            _build_path_entry(
                cmd_name,
                full_path,
                real,
                is_shadowed_flag=False,
                shadowed_by=overridden_by,
            )
        )

    if include_all or include_shadowed:
        for cmd_name, full_path, real, primary_path in shadowed_paths:
            entries.append(
                _build_path_entry(
                    cmd_name,
                    full_path,
                    real,
                    is_shadowed_flag=True,
                    shadowed_by=primary_path,
                )
            )

    entries.sort(key=lambda e: (THEME_ORDER.get(e.theme, 99), e.name.lower(), KINDS.index(e.kind) if e.kind in KINDS else 99, e.is_shadowed))
    return entries


def filter_entries(
    entries: Iterable[CommandEntry],
    queries: list[str] | None = None,
    kinds: list[str] | None = None,
    themes: list[str] | None = None,
    origins: list[str] | None = None,
    only_shadowed: bool = False,
) -> list[CommandEntry]:
    """Filter catalog entries across query terms, structural kind, theme, and origin."""
    kind_set = {k.strip().lower() for raw in (kinds or []) for k in raw.split(",") if k.strip()}
    origin_set = {o.strip().lower() for raw in (origins or []) for o in raw.split(",") if o.strip()}
    theme_terms = [t.strip().lower() for raw in (themes or []) for t in raw.split(",") if t.strip()]
    query_terms = [q.lower() for q in (queries or []) if q.strip()]

    matched: list[CommandEntry] = []
    for entry in entries:
        if only_shadowed and not (entry.is_shadowed or entry.shadows.startswith(("alias:", "function:"))):
            continue
        if kind_set and entry.kind.lower() not in kind_set and entry.subkind.lower() not in kind_set:
            continue
        if origin_set and entry.origin.lower() not in origin_set:
            continue
        if theme_terms and not any(t in entry.theme.lower() for t in theme_terms):
            continue
        if query_terms:
            haystack = " ".join(
                (
                    entry.name,
                    entry.kind,
                    entry.subkind,
                    entry.theme,
                    entry.origin,
                    entry.package,
                    entry.purpose,
                    entry.target,
                )
            ).lower()
            if not all(q in haystack for q in query_terms):
                continue
        matched.append(entry)
    return matched


def summarize_catalog(entries: list[CommandEntry]) -> dict[str, dict[str, int]]:
    by_kind = Counter(e.kind for e in entries)
    by_origin = Counter(e.origin for e in entries)
    by_theme = Counter(e.theme for e in entries)
    return {
        "kind": {k: by_kind[k] for k in KINDS if by_kind[k]},
        "origin": {o: by_origin[o] for o in ORIGINS if by_origin[o]},
        "theme": {t: by_theme[t] for t in THEMES if by_theme[t]},
    }


def _kind_badge(entry: CommandEntry) -> str:
    if entry.kind == "script":
        return f"script:{entry.subkind}"
    if entry.kind == "shell-script":
        base = entry.subkind.split()[0]
        return f"shell:{base}"
    if entry.kind == "nix-wrapper":
        return f"wrapper->{entry.subkind}"
    if entry.kind == "binary":
        if "arm64" in entry.subkind:
            return "binary:arm64"
        if "x86_64" in entry.subkind:
            return "binary:x86_64"
        if "universal" in entry.subkind:
            return "binary:univ"
        if "elf" in entry.subkind:
            return "binary:elf"
        if "pe/" in entry.subkind:
            return "binary:pe"
    return entry.kind


def _format_catalog_title(
    shown_count: int,
    total_available: int | None = None,
    top_percent: float | None = None,
) -> str:
    if total_available is not None and total_available > shown_count:
        pct_str = (
            f"{int(top_percent)}"
            if top_percent is not None and float(top_percent).is_integer()
            else f"{top_percent:.1f}" if top_percent is not None else ""
        )
        suffix = f", top {pct_str}%" if pct_str else ""
        return f"PATH & Shell Command Catalog ({shown_count} of {total_available} entries{suffix})"
    return f"PATH & Shell Command Catalog ({shown_count} entries)"


def render_pretty(
    entries: list[CommandEntry],
    group_by: str = "theme",
    stats_only: bool = False,
    color: bool = True,
    term_width: int | None = None,
    total_available: int | None = None,
    top_percent: float | None = None,
) -> str:
    """Render an ANSI-styled or plain grouped terminal catalog."""
    if term_width is not None:
        width = term_width
    elif sys.stdout.isatty():
        width = shutil.get_terminal_size((120, 40)).columns
    else:
        width = 120
    width = max(width, 78)

    def c(code: str, text: str) -> str:
        return f"{code}{text}{Ansi.RESET}" if color else text

    summary = summarize_catalog(entries)
    out: list[str] = []
    out.append(c(Ansi.BOLD, _format_catalog_title(len(entries), total_available, top_percent)))
    out.append(c(Ansi.DIM, "─" * min(width, 100)))

    kind_parts = [
        f"{c(KIND_COLORS.get(k, ''), k)}={v}" for k, v in summary["kind"].items()
    ]
    origin_parts = [f"{o}={v}" for o, v in summary["origin"].items()]
    out.append("Structure : " + ("  ".join(kind_parts) if kind_parts else "none"))
    out.append("Origins   : " + ("  ".join(origin_parts) if origin_parts else "none"))
    out.append("")

    if stats_only:
        out.append(c(Ansi.BOLD, "Thematic Distribution"))
        for theme_name, count in summary["theme"].items():
            out.append(f"  {count:4d}  {theme_name}")
        return "\n".join(out) + "\n"

    if not entries:
        out.append("No matching commands found.")
        return "\n".join(out) + "\n"

    groups = _group_entries(entries, group_by)
    name_w = min(max((len(e.name) for e in entries), default=12), 26)
    badge_w = min(max((len(_kind_badge(e)) + 2 for e in entries), default=12), 20)
    origin_w = min(
        max((len(e.origin) + (1 if e.is_shadowed else 0) for e in entries), default=6),
        10,
    )
    fixed_cols = 2 + name_w + 2 + badge_w + 2 + origin_w + 2
    desc_w = max(width - fixed_cols, 28)

    for group_title, items in groups:
        out.append(f"{c(Ansi.BOLD + Ansi.CYAN, f'■ {group_title}')} {c(Ansi.DIM, f'({len(items)})')}")
        for entry in items:
            raw_name = _truncate(entry.name, name_w)
            padded_name = raw_name.ljust(name_w)
            badge_txt = f"[{_truncate(_kind_badge(entry), badge_w - 2)}]".ljust(badge_w)
            badge_col = KIND_COLORS.get(entry.kind, "")
            origin_label = entry.origin
            if entry.is_shadowed:
                origin_label = f"{entry.origin}*"
            padded_origin = _truncate(origin_label, origin_w).ljust(origin_w)
            purpose_txt = _truncate(entry.purpose, desc_w)

            line = (
                f"  {c(Ansi.BOLD, padded_name)}  "
                f"{c(badge_col, badge_txt)}  "
                f"{c(Ansi.DIM, padded_origin)}  "
                f"{purpose_txt}"
            )
            out.append(line)
        out.append("")

    return "\n".join(out).rstrip() + "\n"


def render_markdown(
    entries: list[CommandEntry],
    group_by: str = "theme",
    stats_only: bool = False,
    total_available: int | None = None,
    top_percent: float | None = None,
) -> str:
    summary = summarize_catalog(entries)
    title = _format_catalog_title(len(entries), total_available, top_percent)
    out: list[str] = [f"# {title}", ""]
    out.append("## Summary")
    out.append("")
    out.append(
        "- **Structural kinds**: "
        + (", ".join(f"`{k}` ({v})" for k, v in summary["kind"].items()) or "none")
    )
    out.append(
        "- **Origins**: "
        + (", ".join(f"`{o}` ({v})" for o, v in summary["origin"].items()) or "none")
    )
    out.append("")

    if stats_only:
        out.append("## Thematic Distribution")
        out.append("")
        out.append("| Theme | Count |")
        out.append("|---|---:|")
        for theme_name, count in summary["theme"].items():
            out.append(f"| {theme_name} | {count} |")
        return "\n".join(out) + "\n"

    for group_title, items in _group_entries(entries, group_by):
        out.append(f"## {group_title} ({len(items)})")
        out.append("")
        out.append("| Command | Kind | Subkind | Origin | Purpose |")
        out.append("|---|---|---|---|---|")
        for e in items:
            purpose_esc = e.purpose.replace("|", "\\|")
            name_esc = e.name.replace("|", "\\|")
            out.append(
                f"| `{name_esc}` | `{e.kind}` | `{e.subkind}` | `{e.origin}` | {purpose_esc} |"
            )
        out.append("")
    return "\n".join(out)


def render_json(
    entries: list[CommandEntry],
    stats_only: bool = False,
    total_available: int | None = None,
    top_percent: float | None = None,
) -> str:
    payload: dict[str, object] = {
        "total": len(entries),
        "total_available": total_available if total_available is not None else len(entries),
        "top_percent": top_percent,
        "summary": summarize_catalog(entries),
    }
    if not stats_only:
        payload["commands"] = [e.to_dict() for e in entries]
    return json.dumps(payload, indent=2, sort_keys=False) + "\n"


def render_csv(entries: list[CommandEntry]) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "name",
            "kind",
            "subkind",
            "theme",
            "origin",
            "package",
            "purpose",
            "path",
            "realpath",
            "target",
            "shadows",
            "is_shadowed",
            "hits",
            "score",
        ]
    )
    for e in entries:
        writer.writerow(
            [
                e.name,
                e.kind,
                e.subkind,
                e.theme,
                e.origin,
                e.package,
                e.purpose,
                e.path,
                e.realpath,
                e.target,
                e.shadows,
                e.is_shadowed,
                e.hits,
                e.score,
            ]
        )
    return buf.getvalue()


def render_inspect_card(entry: dict[str, object], color: bool = True) -> str:
    def c(code: str, text: str) -> str:
        return f"{code}{text}{Ansi.RESET}" if color else text

    kind = str(entry.get("kind", ""))
    lines = [
        c(Ansi.BOLD + Ansi.CYAN, str(entry.get("name", ""))),
        c(Ansi.DIM, "─" * 56),
        f"{c(Ansi.BOLD, 'Theme    :')} {entry.get('theme', '')}",
        f"{c(Ansi.BOLD, 'Structure:')} {c(KIND_COLORS.get(kind, ''), kind)} ({entry.get('subkind', '')})",
        f"{c(Ansi.BOLD, 'Origin   :')} {entry.get('origin', '')}",
    ]
    if entry.get("package"):
        lines.append(f"{c(Ansi.BOLD, 'Package  :')} {entry['package']}")
    if entry.get("path"):
        lines.append(f"{c(Ansi.BOLD, 'Path     :')} {entry['path']}")
    if entry.get("realpath"):
        lines.append(f"{c(Ansi.BOLD, 'Resolved :')} {entry['realpath']}")
    if entry.get("target"):
        lines.append(f"{c(Ansi.BOLD, 'Target   :')} {entry['target']}")
    if entry.get("shadows"):
        label = "Shadowed :" if entry.get("is_shadowed") else "Overrides:"
        lines.append(f"{c(Ansi.BOLD, label)} {entry['shadows']}")
    if entry.get("hits"):
        lines.append(f"{c(Ansi.BOLD, 'History  :')} {entry['hits']} shell invocations")
    lines.append("")
    lines.append(c(Ansi.BOLD, "Purpose"))
    lines.append(f"  {entry.get('purpose', '')}")
    return "\n".join(lines) + "\n"


def _group_entries(
    entries: list[CommandEntry], group_by: str
) -> list[tuple[str, list[CommandEntry]]]:
    buckets: dict[str, list[CommandEntry]] = defaultdict(list)
    for e in entries:
        if group_by == "kind":
            key = e.kind
        elif group_by == "origin":
            key = e.origin
        else:
            key = e.theme
        buckets[key].append(e)

    if group_by == "kind":
        order = list(KINDS)
    elif group_by == "origin":
        order = list(ORIGINS)
    else:
        order = list(THEMES)

    result: list[tuple[str, list[CommandEntry]]] = []
    for k in order:
        if buckets.get(k):
            items = sorted(buckets[k], key=lambda x: (x.name.lower(), x.is_shadowed))
            result.append((k, items))
    for extra in sorted(set(buckets) - set(order)):
        items = sorted(buckets[extra], key=lambda x: (x.name.lower(), x.is_shadowed))
        result.append((extra, items))
    return result


def run_fzf_browser(entries: list[CommandEntry]) -> int:
    fzf_bin = shutil.which("fzf")
    if not fzf_bin:
        print("error: fzf is not installed or not on PATH", file=sys.stderr)
        return 1
    if not entries:
        print("No matching commands found.")
        return 0

    cache_payload = {str(idx): e.to_dict() for idx, e in enumerate(entries)}
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", prefix="path-commands-", suffix=".json", delete=False
    ) as tf:
        os.chmod(tf.name, 0o600)
        json.dump(cache_payload, tf)
        cache_path = tf.name

    try:
        lines: list[str] = []
        for idx, e in enumerate(entries):
            badge = f"[{_kind_badge(e)}]"
            col = KIND_COLORS.get(e.kind, "")
            display = (
                f"{Ansi.BOLD}{e.name:<24}{Ansi.RESET} "
                f"{col}{badge:<16}{Ansi.RESET} "
                f"{Ansi.CYAN}{_truncate(e.theme, 26):<26}{Ansi.RESET} "
                f"{Ansi.DIM}{e.origin:<8}{Ansi.RESET} "
                f"{_truncate(e.purpose, 70)}"
            )
            lines.append(f"{idx}\t{display}")

        preview_cmd = (
            f"{shlex.quote(sys.executable)} {shlex.quote(os.path.abspath(__file__))} "
            f"--preview-cache {shlex.quote(cache_path)} --inspect {{1}}"
        )
        proc = subprocess.run(
            [
                fzf_bin,
                "--ansi",
                "--delimiter=\t",
                "--with-nth=2",
                "--header=Command                  Structure        Theme                      Origin   Purpose",
                f"--preview={preview_cmd}",
                "--preview-window=right:45%:wrap",
            ],
            input="\n".join(lines),
            text=True,
            stdout=subprocess.PIPE,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            selected_idx = proc.stdout.split("\t", 1)[0].strip()
            item = cache_payload.get(selected_idx)
            if item:
                sys.stdout.write(render_inspect_card(item, color=sys.stdout.isatty()))
        return 0 if proc.returncode in (0, 130) else proc.returncode
    finally:
        try:
            os.unlink(cache_path)
        except OSError:
            pass


def emit_output(text: str, use_pager: bool) -> None:
    if use_pager and sys.stdout.isatty():
        pager_env = os.environ.get("PAGER", "").strip()
        pager_cmd = shlex.split(pager_env) if pager_env else []
        less_bin = shutil.which("less")
        if not pager_cmd and less_bin:
            pager_cmd = [less_bin, "-FRSXM"]
        elif pager_cmd and os.path.basename(pager_cmd[0]) == "less" and len(pager_cmd) == 1:
            pager_cmd = [pager_cmd[0], "-FRSXM"]

        if pager_cmd:
            try:
                subprocess.run(pager_cmd, input=text, text=True, check=False)
                return
            except OSError:
                pass
    try:
        sys.stdout.write(text)
    except BrokenPipeError:
        pass


def _short_path(path: str, home_str: str | None = None) -> str:
    if not path:
        return ""
    home = home_str or str(Path.home())
    if home and path.startswith(home + "/"):
        return "~/" + path[len(home) + 1 :]
    return path


def _truncate(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    if limit <= 1:
        return text[:limit]
    return text[: limit - 1] + "…"


def _capitalize_first(text: str) -> str:
    if not text:
        return ""
    return text[0].upper() + text[1:]


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="cmds",
        description="List and categorize every program on PATH alongside active shell aliases and functions.",
    )
    p.add_argument(
        "query",
        nargs="*",
        help="Case-insensitive filter terms matched against name, purpose, structure, theme, or package",
    )
    p.add_argument(
        "-k",
        "--kind",
        action="append",
        default=[],
        help="Filter by structural kind: binary, nix-wrapper, shell-script, script, alias, function, executable",
    )
    p.add_argument(
        "-t",
        "--theme",
        action="append",
        default=[],
        help="Filter by thematic category substring (e.g. git, cloud, security, agents)",
    )
    p.add_argument(
        "-o",
        "--origin",
        action="append",
        default=[],
        help="Filter by origin: shell, local, nix, homebrew, wsl-win, system",
    )
    p.add_argument(
        "-g",
        "--group-by",
        choices=("theme", "kind", "origin"),
        default="theme",
        help="Primary grouping axis for report output (default: theme)",
    )
    p.add_argument(
        "-i",
        "--fzf",
        action="store_true",
        help="Browse matching commands interactively in fzf with a metadata preview pane",
    )
    p.add_argument(
        "-a",
        "--all",
        action="store_true",
        help="Include all 100%% of PATH executables, _* shell functions, and shadowed duplicates",
    )
    p.add_argument(
        "--top",
        type=float,
        default=None,
        metavar="PCT",
        help=(
            f"Retain only the top PCT%% (1-100) highest-signal commands by usage and curation "
            f"(default: {int(DEFAULT_TOP_PERCENT)}%% when browsing; 100%% with --all or search query)"
        ),
    )
    p.add_argument(
        "--no-history",
        action="store_true",
        help="Skip scanning local shell history files when scoring commands",
    )
    p.add_argument(
        "--shadowed",
        action="store_true",
        help="Include (or when combined with no other filters, highlight) shadowed PATH entries",
    )
    p.add_argument(
        "--only-shadowed",
        action="store_true",
        help="Show only executables shadowed or overridden by aliases, functions, or earlier PATH entries",
    )
    p.add_argument(
        "--stats",
        action="store_true",
        help="Show only structural, origin, and thematic summary counts",
    )
    p.add_argument(
        "--format",
        choices=("pretty", "plain", "markdown", "json", "csv"),
        default="pretty",
        help="Output rendering format (default: pretty)",
    )
    p.add_argument(
        "--json",
        action="store_true",
        help="Shorthand for --format json",
    )
    p.add_argument(
        "--no-pager",
        action="store_true",
        help="Write directly to stdout without invoking $PAGER",
    )
    p.add_argument(
        "--shell-state",
        type=str,
        default=None,
        help=argparse.SUPPRESS,
    )
    p.add_argument(
        "--preview-cache",
        type=Path,
        default=None,
        help=argparse.SUPPRESS,
    )
    p.add_argument(
        "--inspect",
        type=str,
        default=None,
        help=argparse.SUPPRESS,
    )
    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    if args.preview_cache and args.inspect is not None:
        try:
            cache_data = json.loads(args.preview_cache.read_text(encoding="utf-8"))
        except OSError:
            return 1
        item = cache_data.get(args.inspect)
        if item:
            sys.stdout.write(render_inspect_card(item, color=True))
        return 0

    if args.top is not None and not (0.0 < args.top <= 100.0):
        parser.error("--top must be between 1 and 100")

    shell_bytes = b""
    if args.shell_state:
        try:
            with open(args.shell_state, "rb") as sf:
                shell_bytes = sf.read()
        except OSError:
            shell_bytes = b""

    usage = Counter() if args.no_history else collect_usage_counts()
    entries = collect_catalog(
        shell_state_bytes=shell_bytes,
        include_all=args.all,
        include_shadowed=args.shadowed or args.only_shadowed,
        usage_counts=usage,
    )
    filtered = filter_entries(
        entries,
        queries=args.query,
        kinds=args.kind,
        themes=args.theme,
        origins=args.origin,
        only_shadowed=args.only_shadowed,
    )
    total_available = len(filtered)

    if args.top is not None:
        effective_top: float | None = args.top
    elif args.all or args.only_shadowed or args.query or args.kind:
        effective_top = None
    else:
        effective_top = DEFAULT_TOP_PERCENT

    selected = select_top_entries(filtered, effective_top)

    if args.fzf:
        return run_fzf_browser(selected)

    fmt = "json" if args.json else args.format
    no_color_env = bool(os.environ.get("NO_COLOR"))

    if fmt == "json":
        text = render_json(
            selected,
            stats_only=args.stats,
            total_available=total_available,
            top_percent=effective_top,
        )
        emit_output(text, use_pager=False)
    elif fmt == "csv":
        text = render_csv(selected)
        emit_output(text, use_pager=False)
    elif fmt == "markdown":
        text = render_markdown(
            selected,
            group_by=args.group_by,
            stats_only=args.stats,
            total_available=total_available,
            top_percent=effective_top,
        )
        emit_output(text, use_pager=not args.no_pager)
    elif fmt == "plain":
        text = render_pretty(
            selected,
            group_by=args.group_by,
            stats_only=args.stats,
            color=False,
            total_available=total_available,
            top_percent=effective_top,
        )
        emit_output(text, use_pager=not args.no_pager)
    else:
        use_color = sys.stdout.isatty() and not no_color_env
        text = render_pretty(
            selected,
            group_by=args.group_by,
            stats_only=args.stats,
            color=use_color,
            total_available=total_available,
            top_percent=effective_top,
        )
        emit_output(text, use_pager=not args.no_pager and not args.stats)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
