#!/usr/bin/env python3
"""Unit tests for flake_audit.py."""

from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

import flake_audit as fa


class TestHistoryParsers(unittest.TestCase):
    def test_zsh_extended_multiline_and_metafied(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / ".zsh_history"
            # Construct a metafied byte sequence for UTF-8 character 'é' (0xC3 0xA9):
            # metafy encodes bytes >= 0x80 as 0x83 followed by byte ^ 0x20.
            metafied_e = bytes([0x83, 0xC3 ^ 0x20, 0x83, 0xA9 ^ 0x20])
            raw = (
                b": 1765000000:0;git status\n"
                b": 1765000010:2;rg foo \\\n"
                b"  | jq '.a'\n"
                b": 1765000020:0;echo caf" + metafied_e + b"\n"
            )
            p.write_bytes(raw)
            entries = fa.parse_zsh_history(p)
            self.assertEqual(len(entries), 3)
            self.assertEqual(entries[0].timestamp, 1765000000)
            self.assertEqual(entries[0].command, "git status")
            self.assertEqual(entries[1].timestamp, 1765000010)
            self.assertIn("rg foo", entries[1].command)
            self.assertIn("jq '.a'", entries[1].command)
            self.assertEqual(entries[2].command, "echo café")

    def test_bash_history_with_timestamps_and_session_dedup(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            (home / ".bash_history").write_text(
                "#1765001000\npip list\n#1765001010\npython3 -V\nplain_cmd\n",
                encoding="utf-8",
            )
            sess = home / ".bash_sessions"
            sess.mkdir()
            # Duplicate of plain_cmd plus one unique session-only command
            (sess / "ABC.history").write_text("plain_cmd\nsession_only_tool --flag\n", encoding="utf-8")

            entries, counts = fa.collect_all_shell_histories(home)
            cmds = [e.command for e in entries]
            self.assertIn("pip list", cmds)
            self.assertIn("python3 -V", cmds)
            self.assertEqual(cmds.count("plain_cmd"), 1)
            self.assertIn("session_only_tool --flag", cmds)
            ts_by_cmd = {e.command: e.timestamp for e in entries}
            self.assertEqual(ts_by_cmd["pip list"], 1765001000)
            self.assertEqual(counts[str(home / ".bash_history")], 3)

    def test_fish_and_nushell_sqlite_parsers(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            fish = Path(td) / "fish_history"
            fish.write_text("- cmd: fd foo\n  when: 1765002000\n- cmd: bat bar\n  when: 1765002050\n", encoding="utf-8")
            f_entries = fa.parse_fish_history(fish)
            self.assertEqual([(e.command, e.timestamp) for e in f_entries], [("fd foo", 1765002000), ("bat bar", 1765002050)])

            nu_db = Path(td) / "history.sqlite3"
            conn = sqlite3.connect(nu_db)
            conn.execute("CREATE TABLE history (command_line TEXT, start_timestamp INTEGER)")
            conn.execute("INSERT INTO history VALUES (?, ?)", ("tofu plan", 1765003000000))
            conn.commit()
            conn.close()
            n_entries = fa.parse_nushell_history(nu_db)
            self.assertEqual(len(n_entries), 1)
            self.assertEqual(n_entries[0].command, "tofu plan")
            self.assertEqual(n_entries[0].timestamp, 1765003000)


class TestCommandTokenizer(unittest.TestCase):
    def test_pipelines_wrappers_subshells_and_git_subcommands(self) -> None:
        cmds = fa.extract_commands(
            "FOO=1 sudo -u root env BAR=2 /opt/homebrew/bin/rg pat | xargs -n 1 jq -r '.x' && git aicommit"
        )
        self.assertIn("rg", cmds)
        self.assertIn("jq", cmds)
        self.assertIn("git", cmds)
        self.assertIn("git-aicommit", cmds)

    def test_aws_vault_find_exec_and_subshell(self) -> None:
        cmds = fa.extract_commands(
            "aws-vault exec prod -- tofu apply && find . -name '*.nix' -exec nixfmt {} + && echo $(gh pr view)"
        )
        self.assertIn("aws-vault", cmds)
        self.assertIn("tofu", cmds)
        self.assertIn("find", cmds)
        self.assertIn("nixfmt", cmds)
        self.assertIn("gh", cmds)

    def test_unclosed_quote_fallback(self) -> None:
        cmds = fa.extract_commands("rg 'unterminated")
        self.assertEqual(cmds, ["rg"])

    def test_ignores_numeric_and_sgr_escape_noise(self) -> None:
        cmds = fa.extract_commands("95;34M65 && 123 && rg ok")
        self.assertEqual(cmds, ["rg"])


class TestDuplicatesAndRepoScan(unittest.TestCase):
    def test_detects_nix_and_homebrew_duplicates(self) -> None:
        records = [
            fa.PackageRecord(name="nodejs", source="nix-home", binaries=["node", "npm"]),
            fa.PackageRecord(name="node", source="brew", binaries=["node", "npm"]),
            fa.PackageRecord(name="ripgrep", source="nix-home", binaries=["rg"]),
        ]
        dups = fa.find_duplicate_packages(records)
        self.assertEqual(len(dups), 1)
        self.assertEqual(dups[0]["shared_binaries"], ["node", "npm"])

    def test_repo_scan_skips_venv_noise(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            venv_file = repo / "app" / ".venv" / "lib" / "pygments.py"
            venv_file.parent.mkdir(parents=True)
            venv_file.write_text("qemu gradle snowflake", encoding="utf-8")
            real_cfg = repo / "mcp-servers.toml"
            real_cfg.write_text("command = 'inkscape'\n", encoding="utf-8")

            records = [
                fa.PackageRecord(name="qemu", source="nix-home", binaries=["qemu"]),
                fa.PackageRecord(name="inkscape", source="cask", binaries=["inkscape"]),
            ]
            refs = fa.scan_repo_declarations_and_refs(repo, records, repo)
            self.assertNotIn("qemu", refs)
            self.assertEqual(refs["inkscape"], ["mcp-servers.toml"])


class TestAliasesFunctionsAndClassification(unittest.TestCase):
    def test_alias_and_function_expansion(self) -> None:
        init = """
          function tf() {
            if [[ -n "${AWS_PROFILE:-}" ]]; then
              aws-vault exec "${AWS_PROFILE}" -- tofu "$@"
            else
              tofu "$@"
            fi
          }
          function vid2gif() {
            /nix/store/abc-ffmpeg/bin/ffmpeg -i "$1" out.gif
          }
        """
        funcs = fa.parse_shell_functions(init)
        self.assertIn("tofu", funcs["tf"])
        self.assertIn("aws-vault", funcs["tf"])
        self.assertIn("ffmpeg", funcs["vid2gif"])

        expanded = fa.expand_aliases_and_functions(
            {"terraform": "tofu", "g": "agy"},
            funcs,
        )
        self.assertEqual(expanded["terraform"], {"tofu"})
        self.assertEqual(expanded["g"], {"agy"})
        self.assertEqual(expanded["tf"], {"aws-vault", "tofu"})

    def test_aggregator_filter(self) -> None:
        self.assertTrue(fa.is_aggregator_store_path("/nix/store/aaaa-home-manager-path"))
        self.assertTrue(fa.is_aggregator_store_path("/nix/store/bbbb-darwin-system-25.11"))
        self.assertFalse(fa.is_aggregator_store_path("/nix/store/cccc-codex"))

    def test_classification_precedence_and_no_secret_leak(self) -> None:
        now = 1_800_000_000
        old = now - 120 * 86400
        recent = now - 5 * 86400

        records = [
            fa.PackageRecord(name="ripgrep", source="nix-home", binaries=["rg"], closure_bytes=10_000_000),
            fa.PackageRecord(name="oldtool", source="nix-home", binaries=["oldtool"], closure_bytes=5_000_000),
            fa.PackageRecord(
                name="opentofu",
                source="nix-home",
                binaries=["tofu"],
                closure_bytes=80_000_000,
            ),
            fa.PackageRecord(
                name="gawk",
                source="nix-home",
                store_path="/nix/store/0000-gawk",
                binaries=["awk", "gawk"],
                closure_bytes=3_000_000,
            ),
            fa.PackageRecord(
                name="nerd-fonts-fira",
                source="nix-home",
                asset_kind="font",
                closure_bytes=40_000_000,
            ),
            fa.PackageRecord(
                name="vlc",
                source="cask",
                asset_kind="gui",
                gui_last_used=recent,
                gui_use_count=4,
                closure_bytes=150_000_000,
            ),
            fa.PackageRecord(
                name="unused-bloat",
                source="brew",
                binaries=["unused-bloat"],
                closure_bytes=200_000_000,
                declared_in=["system/darwin/homebrew.nix"],
            ),
        ]

        shell_stats: dict[str, fa.CommandStats] = {}
        for cmd, ts in [("rg", recent), ("oldtool", old), ("tf", recent)]:
            st = fa.CommandStats()
            st.record(ts, "zsh")
            shell_stats[cmd] = st

        fa.classify_packages(
            records=records,
            shell_stats=shell_stats,
            agent_stats={},
            alias_func_map={"tf": {"tofu"}},
            nix_referrers={"/nix/store/0000-gawk": ["codex"]},
            brew_rev_deps={},
            config_refs={},
            now_ts=now,
            stale_days=90,
        )

        by_name = {r.name: r for r in records}
        self.assertEqual(by_name["ripgrep"].classification, "DIRECTLY_USED")
        self.assertEqual(by_name["oldtool"].classification, "STALE_USED")
        self.assertEqual(by_name["opentofu"].classification, "INDIRECTLY_USED")
        self.assertEqual(by_name["gawk"].classification, "INDIRECTLY_USED")
        self.assertEqual(by_name["nerd-fonts-fira"].classification, "GUI_OR_SYSTEM")
        self.assertEqual(by_name["vlc"].classification, "GUI_OR_SYSTEM")
        self.assertEqual(by_name["unused-bloat"].classification, "BLOAT_CANDIDATE")

        meta = {"shell_entries": 3, "shells": ["zsh"], "date_range": "2026-01-01 to 2026-12-21", "agent_entries": 0}
        md = fa.render_markdown(records, meta, [])
        self.assertIn("unused-bloat", md)
        self.assertIn("system/darwin/homebrew.nix", md)
        js = json.loads(fa.render_json(records, meta, []))
        self.assertEqual(js["summary"]["BLOAT_CANDIDATE"], 1)
        csv_text = fa.render_csv(records)
        self.assertIn("unused-bloat,brew", csv_text)


if __name__ == "__main__":
    unittest.main()
