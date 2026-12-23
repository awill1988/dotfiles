#!/usr/bin/env python3
import argparse
import datetime
import json
import os
import stat
import sys
from pathlib import Path

NOISE_NAMES = {".DS_Store", ".Trash", ".zcompdump", ".bash_sessions", ".zsh_sessions"}
CRED_PREFIXES = (
    ".arro-",
    ".aws",
    ".certs",
    ".emulator_console_auth_token",
    ".env",
    ".gnupg",
    ".netrc",
    ".pgpass",
    ".ssh",
)
BACKUP_SUFFIXES = (".bak", ".backup", "-backup")
HISTORY_NAMES = {".lesshst", ".viminfo", ".wget-hsts", ".zcompdump"}


def classify(name: str, target: str) -> str:
    if target.startswith("/nix/store/") or name in {".nix-profile", ".nix-defexpr"}:
        return "nix"
    if name.endswith(BACKUP_SUFFIXES) or name.startswith(".artie-grpc-conv-"):
        return "backups"
    if name.startswith(CRED_PREFIXES):
        return "credentials"
    if name.endswith(("_history", "_sessions")) or name in HISTORY_NAMES:
        return "history"
    return "other"


def entry_type(mode: int) -> str:
    if stat.S_ISLNK(mode):
        return "symlink"
    if stat.S_ISDIR(mode):
        return "dir"
    if stat.S_ISREG(mode):
        return "file"
    return "other"


def human_size(num: int) -> str:
    for unit in ("B", "K", "M", "G", "T"):
        if num < 1024 or unit == "T":
            return f"{num}{unit}" if unit == "B" else f"{num:.1f}{unit}"
        num /= 1024
    return f"{num:.1f}T"


def scan(root: Path, max_depth: int, kind: str, exclude_noise: bool) -> list[dict]:
    items: list[dict] = []

    def walk(directory: Path, depth: int) -> None:
        try:
            with os.scandir(directory) as it:
                for entry in it:
                    name = entry.name
                    if depth == 1 and not name.startswith("."):
                        continue
                    if exclude_noise and name in NOISE_NAMES:
                        continue
                    try:
                        st = entry.stat(follow_symlinks=False)
                    except OSError:
                        continue
                    etype = entry_type(st.st_mode)
                    target = ""
                    if etype == "symlink":
                        try:
                            target = os.readlink(entry.path)
                        except OSError:
                            target = "<unreadable>"
                    if kind == "all" or etype == kind:
                        rel = os.path.relpath(entry.path, root)
                        items.append(
                            {
                                "mtime": int(st.st_mtime),
                                "modified": datetime.datetime.fromtimestamp(
                                    st.st_mtime
                                ).strftime("%Y-%m-%d %H:%M:%S"),
                                "type": etype,
                                "size": st.st_size,
                                "category": classify(name, target),
                                "path": entry.path,
                                "rel": rel,
                                "target": target,
                            }
                        )
                    if etype == "dir" and depth < max_depth:
                        walk(Path(entry.path), depth + 1)
        except OSError:
            return

    walk(root, 1)
    items.sort(key=lambda r: (-r["mtime"], r["rel"]))
    return items


def print_table(items: list[dict]) -> None:
    for r in items:
        suffix = f" -> {r['target']}" if r["target"] else ""
        print(
            f"{r['modified']}  {r['type']:<7}  {human_size(r['size']):>7}  {r['rel']}{suffix}"
        )


def main() -> int:
    parser = argparse.ArgumentParser(
        description="List dotfiles sorted by last modified date descending."
    )
    parser.add_argument(
        "--dir",
        default=os.path.expanduser("~"),
        help="Base directory (default: $HOME)",
    )
    parser.add_argument(
        "--max-depth",
        type=int,
        default=1,
        help="Traversal depth (default: 1)",
    )
    parser.add_argument(
        "--type",
        choices=("all", "file", "dir", "symlink"),
        default="all",
    )
    parser.add_argument(
        "--grouped",
        action="store_true",
        help="Group output by category",
    )
    parser.add_argument(
        "--exclude-noise",
        action="store_true",
        help="Exclude OS/runtime noise entries",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Output JSON",
    )
    args = parser.parse_args()

    items = scan(Path(args.dir), args.max_depth, args.type, args.exclude_noise)
    if args.json:
        json.dump(items, sys.stdout, indent=2)
        sys.stdout.write("\n")
        return 0
    if args.grouped:
        order = ("nix", "credentials", "backups", "history", "other")
        for cat in order:
            group = [r for r in items if r["category"] == cat]
            if not group:
                continue
            print(f"[{cat}] ({len(group)})")
            print_table(group)
            print()
        return 0
    print_table(items)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
