#!/usr/bin/env python3
"""Unit and contract tests for modules/home/terminal/shell/cmds.py."""

from __future__ import annotations

import gzip
import io
import json
import os
import stat
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cmds  # noqa: E402


def _make_executable(path: Path, data: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


class TestStructuralInspection(unittest.TestCase):
    def test_mach_o_arm64_and_universal_and_java_class(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            arm64 = _make_executable(
                root / "arm64-bin",
                b"\xcf\xfa\xed\xfe" + (0x0100000C).to_bytes(4, "little") + b"\x00" * 24,
            )
            x64 = _make_executable(
                root / "x64-bin",
                b"\xcf\xfa\xed\xfe" + (0x01000007).to_bytes(4, "little") + b"\x00" * 24,
            )
            univ = _make_executable(
                root / "univ-bin",
                b"\xca\xfe\xba\xbe" + (2).to_bytes(4, "big") + b"\x00" * 24,
            )
            java_cls = _make_executable(
                root / "java-cls",
                b"\xca\xfe\xba\xbe" + (65).to_bytes(4, "big") + b"\x00" * 24,
            )

            self.assertEqual(cmds.inspect_file_structure(str(arm64), str(arm64)), ("binary", "mach-o arm64", ""))
            self.assertEqual(cmds.inspect_file_structure(str(x64), str(x64)), ("binary", "mach-o x86_64", ""))
            self.assertEqual(cmds.inspect_file_structure(str(univ), str(univ)), ("binary", "mach-o universal", ""))
            self.assertEqual(cmds.inspect_file_structure(str(java_cls), str(java_cls)), ("executable", "java-class", ""))

    def test_elf_and_pe_binaries(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            elf64 = _make_executable(root / "elf64", b"\x7fELF\x02\x01\x01" + b"\x00" * 16)
            pe = _make_executable(root / "notepad.exe", b"MZ\x90\x00" + b"\x00" * 32)

            self.assertEqual(cmds.inspect_file_structure(str(elf64), str(elf64)), ("binary", "elf 64-bit", ""))
            self.assertEqual(cmds.inspect_file_structure(str(pe), str(pe)), ("binary", "pe/windows", ""))

    def test_shebang_scripts_and_env_flags(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            sh_script = _make_executable(root / "run-sh", b"#!/bin/sh\necho hi\n")
            bash_env = _make_executable(root / "run-bash", b"#!/usr/bin/env bash\necho hi\n")
            py_env_s = _make_executable(
                root / "run-py",
                b"#!/usr/bin/env -S PYTHONDONTWRITEBYTECODE=1 python3.12 -u\n\"\"\"Sync local widgets.\"\"\"\nprint(1)\n",
            )
            dtrace = _make_executable(root / "io-trace", b"#!/usr/sbin/dtrace -s\n")

            self.assertEqual(
                cmds.inspect_file_structure(str(sh_script), str(sh_script)),
                ("shell-script", "sh", ""),
            )
            self.assertEqual(
                cmds.inspect_file_structure(str(bash_env), str(bash_env)),
                ("shell-script", "bash", ""),
            )
            self.assertEqual(
                cmds.inspect_file_structure(str(py_env_s), str(py_env_s)),
                ("script", "python", ""),
            )
            self.assertEqual(
                cmds.inspect_file_structure(str(dtrace), str(dtrace)),
                ("script", "dtrace", ""),
            )
            self.assertEqual(
                cmds.extract_script_purpose(str(py_env_s), "script", "python"),
                "Sync local widgets",
            )

    def test_nix_wrapper_detection(self) -> None:
        fake_store_target = "/nix/store/00000000000000000000000000000000-demo-1.0/bin/.demo-wrapped"
        wrapper_body = (
            "#! /nix/store/9pdb06dd20llf44530wxr1a6wa759z8h-bash-5.3p3/bin/bash -e\n"
            f'exec -a "$0" "{fake_store_target}" "$@"\n'
        )
        self.assertEqual(cmds._detect_nix_wrapper_target(wrapper_body), fake_store_target)


class TestManpagesAndShellState(unittest.TestCase):
    def test_manpage_roff_mdoc_gzip_and_so_redirect(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            man_root = Path(td) / "share/man"
            man1 = man_root / "man1"
            man1.mkdir(parents=True)

            (man1 / "alpha.1").write_text(
                '.TH ALPHA 1\n.SH NAME\nalpha \\- fast widget compiler\n.SH SYNOPSIS\n',
                encoding="utf-8",
            )
            (man1 / "alpha-alias.1").write_text(".so man1/alpha.1\n", encoding="utf-8")
            with gzip.open(man1 / "beta.1.gz", "wt", encoding="utf-8") as gz:
                gz.write('.Dd May 1, 2026\n.Dt BETA 1\n.Sh NAME\n.Nm beta\n.Nd "inspect encrypted archives"\n')

            idx = cmds.build_man_index([man_root])
            self.assertEqual(cmds.parse_manpage_summary(idx["alpha"]), "Fast widget compiler")
            self.assertEqual(cmds.parse_manpage_summary(idx["alpha-alias"]), "Fast widget compiler")
            self.assertEqual(cmds.parse_manpage_summary(idx["beta"]), "Inspect encrypted archives")

    def test_catalog_integrates_path_aliases_functions_shadowing_and_filters(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            home = root / "home"
            local_bin = home / ".local/bin"
            sys_bin = root / "usr/bin"
            man_root = root / "man"
            (man_root / "man1").mkdir(parents=True)

            # Primary binary in ~/.local/bin shadowing /usr/bin duplicate, plus hidden .wrapped artifact
            _make_executable(
                local_bin / ".demo-tool-wrapped",
                b"\x7fELF\x02\x01\x01" + b"\x00" * 16,
            )
            _make_executable(
                local_bin / "demo-tool",
                b"#!/usr/bin/env bash\n# Description: Deploy local demo stack\necho ok\n",
            )
            _make_executable(
                sys_bin / "demo-tool",
                b"\x7fELF\x02\x01\x01" + b"\x00" * 16,
            )
            _make_executable(
                sys_bin / "curl",
                b"\x7fELF\x02\x01\x01" + b"\x00" * 16,
            )
            (man_root / "man1/curl.1").write_text(
                ".TH CURL 1\n.SH NAME\ncurl - transfer a URL\n",
                encoding="utf-8",
            )

            # NUL-delimited shell state with quote/newline-bearing alias + user and _internal functions
            shell_dump = (
                b"alias\x00gst\x00alias\x00git status --short\x00"
                b"alias\x00myip\x00alias\x00dig @resolver4.opendns.com\n+short\x00"
                b"function\x00deploy_box\x00"
                + str(home / ".config/zsh/.zshrc").encode()
                + b"\x00aws s3 sync . s3://bucket\x00"
                b"function\x00_git_comp_helper\x00/nix/store/zsh/comp\x00_arguments '*:file:_files'\x00"
            )

            # Duplicate local_bin segment in PATH must be deduplicated rather than marked shadowed
            env_path = f"{local_bin}:{local_bin}:{sys_bin}"

            default_entries = cmds.collect_catalog(
                environ_path=env_path,
                shell_state_bytes=shell_dump,
                include_all=False,
                extra_man_roots=[man_root],
                home_dir=home,
            )
            by_id = {e.id: e for e in default_entries}
            names = [e.name for e in default_entries]

            self.assertIn("gst", names)
            self.assertIn("myip", names)
            self.assertIn("deploy_box", names)
            self.assertNotIn("_git_comp_helper", names)
            self.assertNotIn(".demo-tool-wrapped", names)

            # Alias inherits theme from target command (`git` -> Version Control, `dig` -> Networking)
            self.assertEqual(by_id["alias:gst"].theme, "Version Control & Code Review")
            self.assertEqual(by_id["alias:myip"].theme, "Networking, HTTP & Remote Access")
            self.assertEqual(by_id["function:deploy_box"].theme, "Cloud, Containers & Infrastructure")

            demo_entry = by_id[f"path:demo-tool:{local_bin / 'demo-tool'}"]
            self.assertEqual(demo_entry.kind, "shell-script")
            self.assertEqual(demo_entry.subkind, "bash")
            self.assertEqual(demo_entry.origin, "local")
            self.assertEqual(demo_entry.purpose, "Deploy local demo stack")

            curl_entry = by_id[f"path:curl:{sys_bin / 'curl'}"]
            self.assertEqual(curl_entry.kind, "binary")
            self.assertEqual(curl_entry.purpose, "Transfer a URL")
            self.assertEqual(curl_entry.theme, "Networking, HTTP & Remote Access")

            # With include_all=True, both _git_comp_helper and shadowed /usr/bin/demo-tool appear
            all_entries = cmds.collect_catalog(
                environ_path=env_path,
                shell_state_bytes=shell_dump,
                include_all=True,
                extra_man_roots=[man_root],
                home_dir=home,
            )
            all_ids = {e.id for e in all_entries}
            self.assertIn("function:_git_comp_helper", all_ids)
            self.assertIn(f"path:.demo-tool-wrapped:{local_bin / '.demo-tool-wrapped'}", all_ids)
            self.assertIn(f"path:demo-tool:{sys_bin / 'demo-tool'}", all_ids)
            shadowed_only = cmds.filter_entries(all_entries, only_shadowed=True)
            self.assertEqual([e.path for e in shadowed_only], [str(sys_bin / "demo-tool")])

            # Verify CLI main JSON & Markdown outputs
            state_file = root / "state.bin"
            state_file.write_bytes(shell_dump)
            old_path = os.environ.get("PATH", "")
            try:
                os.environ["PATH"] = env_path
                buf = io.StringIO()
                with redirect_stdout(buf):
                    rc = cmds.main(["--shell-state", str(state_file), "--json", "--kind", "alias"])
                self.assertEqual(rc, 0)
                parsed = json.loads(buf.getvalue())
                self.assertEqual(parsed["total"], 2)

                md_buf = io.StringIO()
                with redirect_stdout(md_buf):
                    rc_md = cmds.main(
                        ["--shell-state", str(state_file), "--format", "markdown", "--no-pager", "deploy"]
                    )
                self.assertEqual(rc_md, 0)
                self.assertIn("`deploy_box`", md_buf.getvalue())
                self.assertIn("`demo-tool`", md_buf.getvalue())
            finally:
                os.environ["PATH"] = old_path


class TestUsageScoringAndTopTiering(unittest.TestCase):
    def test_zsh_and_bash_history_usage_scoring_and_top_slicing(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            home = root / "home"
            zsh_dir = home / ".config/zsh"
            zsh_dir.mkdir(parents=True)
            sys_bin = root / "usr/bin"
            sys_sbin = root / "usr/sbin"
            local_bin = home / ".local/bin"

            # Populate Zsh extended + metafied history and Bash history
            (zsh_dir / ".zsh_history").write_bytes(
                b": 1765000000:0;sudo used-sys-tool --flag | used-local\n"
                b": 1765000010:0;aws-vault exec prod -- tofu plan && git shamend\n"
                b": 1765000020:0;used-sys-tool --again\n"
            )
            (home / ".bash_history").write_text(
                "#1765001000\nused-sys-tool --third\n",
                encoding="utf-8",
            )

            counts = cmds.collect_usage_counts(home_dir=home)
            self.assertEqual(counts["used-sys-tool"], 3)
            self.assertEqual(counts["used-local"], 1)
            self.assertEqual(counts["tofu"], 1)
            self.assertEqual(counts["git-shamend"], 1)

            # Build synthetic PATH with 10 entries: 2 used, 1 documented local script, 7 unused system daemons
            _make_executable(sys_bin / "used-sys-tool", b"\x7fELF\x02\x01\x01" + b"\x00" * 16)
            _make_executable(local_bin / "used-local", b"#!/bin/sh\necho ok\n")
            _make_executable(
                local_bin / "doc-helper",
                b"#!/bin/sh\n# Reconcile local cluster certificates\necho ok\n",
            )
            for idx in range(7):
                _make_executable(sys_sbin / f"obscure-daemon-{idx}", b"\x7fELF\x02\x01\x01" + b"\x00" * 16)

            shell_dump = b"alias\x00ll\x00alias\x00ls -lh\x00"
            env_path = f"{local_bin}:{sys_bin}:{sys_sbin}"

            entries = cmds.collect_catalog(
                environ_path=env_path,
                shell_state_bytes=shell_dump,
                home_dir=home,
                usage_counts=counts,
            )
            self.assertEqual(len(entries), 11)

            top_35 = cmds.select_top_entries(entries, 35.0)
            self.assertEqual(len(top_35), 4)
            retained_names = {e.name for e in top_35}
            self.assertEqual(retained_names, {"ll", "used-sys-tool", "used-local", "doc-helper"})

            # CLI integration: default browsing slices to top 35%, explicit query searches 100%, --all returns 100%
            state_file = root / "state.bin"
            state_file.write_bytes(shell_dump)
            old_path = os.environ.get("PATH", "")
            old_hist = os.environ.get("HISTFILE")
            try:
                os.environ["PATH"] = env_path
                os.environ["HISTFILE"] = str(zsh_dir / ".zsh_history")

                default_buf = io.StringIO()
                with redirect_stdout(default_buf):
                    self.assertEqual(cmds.main(["--shell-state", str(state_file), "--json"]), 0)
                default_json = json.loads(default_buf.getvalue())
                self.assertEqual(default_json["total"], 4)
                self.assertEqual(default_json["total_available"], 11)
                self.assertEqual(default_json["top_percent"], 35.0)

                query_buf = io.StringIO()
                with redirect_stdout(query_buf):
                    self.assertEqual(
                        cmds.main(["--shell-state", str(state_file), "--json", "obscure-daemon-6"]),
                        0,
                    )
                query_json = json.loads(query_buf.getvalue())
                self.assertEqual(query_json["total"], 1)
                self.assertEqual(query_json["commands"][0]["name"], "obscure-daemon-6")

                all_buf = io.StringIO()
                with redirect_stdout(all_buf):
                    self.assertEqual(cmds.main(["--shell-state", str(state_file), "--all", "--json"]), 0)
                all_json = json.loads(all_buf.getvalue())
                self.assertEqual(all_json["total"], 11)
            finally:
                os.environ["PATH"] = old_path
                if old_hist is None:
                    os.environ.pop("HISTFILE", None)
                else:
                    os.environ["HISTFILE"] = old_hist


if __name__ == "__main__":
    unittest.main()
