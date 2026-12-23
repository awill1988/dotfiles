#!/usr/bin/env python3
"""Contract and headless tmux layout tests for agent-mux."""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import unittest


def build_rendered_agent_mux(dest: Path, nvim_stub: Path, shell_stub: Path) -> Path:
    src = (Path(__file__).resolve().parent / "agent_mux.sh").read_text(encoding="utf-8")
    rendered = (
        src.replace("@DEFAULT_MODE@", "mux")
        .replace("@NVIM_SPLIT_PERCENT@", "60")
        .replace("@SHELL_SPLIT_PERCENT@", "25")
        .replace("@SHELL_BIN@", str(shell_stub))
        .replace("@NVIM_BIN@", str(nvim_stub))
    )
    out = dest / "agent-mux"
    out.write_text("#!/usr/bin/env bash\nset -euo pipefail\n" + rendered, encoding="utf-8")
    out.chmod(0o755)
    return out


class AgentMuxTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.root = Path(self.tmpdir.name)
        default_tmp = tempfile.gettempdir()
        sock_base = "/tmp" if (len(default_tmp) > 55 and os.access("/tmp", os.W_OK)) else None
        self.sock_tmpdir = tempfile.TemporaryDirectory(dir=sock_base, prefix="amx-")
        self.tmux_tmpdir = Path(self.sock_tmpdir.name)
        self.socket = "s"

        self.nvim_stub = self.root / "fake-nvim"
        self.nvim_stub.write_text("#!/bin/sh\nexec sleep 120\n", encoding="utf-8")
        self.nvim_stub.chmod(0o755)

        self.shell_stub = self.root / "fake-zsh"
        self.shell_stub.write_text("#!/bin/sh\nexec sleep 120\n", encoding="utf-8")
        self.shell_stub.chmod(0o755)

        self.echo_agent = self.root / "echo-agent"
        self.echo_agent.write_text(
            '#!/bin/sh\nprintf "DIRECT:%s\\n" "$*"\nexit "${FAKE_EXIT:-0}"\n',
            encoding="utf-8",
        )
        self.echo_agent.chmod(0o755)

        self.live_agent = self.root / "live-agent"
        self.live_agent.write_text("#!/bin/sh\nexec sleep 120\n", encoding="utf-8")
        self.live_agent.chmod(0o755)

        self.agent_mux = build_rendered_agent_mux(self.root, self.nvim_stub, self.shell_stub)
        self.project_dir = self.root / "demo-repo"
        self.project_dir.mkdir()

    def tearDown(self) -> None:
        if shutil.which("tmux"):
            subprocess.run(
                ["tmux", "-L", self.socket, "kill-server"],
                env={**os.environ, "TMUX_TMPDIR": str(self.tmux_tmpdir)},
                capture_output=True,
                check=False,
            )
        self.sock_tmpdir.cleanup()
        self.tmpdir.cleanup()

    def _base_env(self) -> dict[str, str]:
        env = os.environ.copy()
        env.pop("TMUX", None)
        env.pop("CI", None)
        env.pop("AGENT_LAUNCH_MODE", None)
        env["TERM"] = "xterm-256color"
        env["TMUX_TMPDIR"] = str(self.tmux_tmpdir)
        env["AGENT_MUX_TMUX_SOCKET"] = self.socket
        return env

    def _tmux(self, *args: str) -> str:
        proc = subprocess.run(
            ["tmux", "-L", self.socket, "-f", "/dev/null", *args],
            env=self._base_env(),
            capture_output=True,
            text=True,
            check=True,
        )
        return proc.stdout.strip()

    def test_non_tty_and_oneshot_flags_always_exec_directly(self) -> None:
        # 1. Non-TTY pipe execution bypasses tmux even without flags.
        proc = subprocess.run(
            [str(self.agent_mux), "exec", "--name", "claude", "--", str(self.echo_agent), "hello"],
            cwd=str(self.project_dir),
            env=self._base_env(),
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertEqual(proc.stdout.strip(), "DIRECT:hello")

        # 2. Even with simulated TTY, one-shot flags & subcommands (including after --settings) bypass tmux.
        tty_env = {
            **self._base_env(),
            "AGENT_MUX_TTY_POLICY": "allow_headless_test",
            "AGENT_MUX_ATTACH_POLICY": "detached",
        }
        oneshot_cases = [
            ["--version"],
            ["--help"],
            ["-p", "summarize diff"],
            ["--settings", '{"theme":"dark-ansi"}', "mcp", "list"],
            ["--settings", '{"theme":"dark-ansi"}', "plugin", "validate", "."],
            ["exec", "run task"],
            ["--no-mux"],
        ]
        for args in oneshot_cases:
            res = subprocess.run(
                [str(self.agent_mux), "exec", "--name", "claude", "--", str(self.echo_agent), *args],
                cwd=str(self.project_dir),
                env=tty_env,
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertTrue(res.stdout.startswith("DIRECT:"), f"failed direct bypass for {args}: {res.stdout}")

        # Verify exit codes propagate untouched.
        fail_res = subprocess.run(
            [str(self.agent_mux), "exec", "--name", "claude", "--", str(self.echo_agent), "--version"],
            cwd=str(self.project_dir),
            env={**tty_env, "FAKE_EXIT": "17"},
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(fail_res.returncode, 17)

    def test_attach_executes_tmux_with_socket_routing(self) -> None:
        fake_bin = self.root / "bin"
        fake_bin.mkdir()
        fake_tmux = fake_bin / "tmux"
        fake_tmux.write_text(
            '#!/bin/sh\n'
            'printf "%s\\n" "$@" > "$ATTACH_ARGS"\n'
            'if [ "${1:-}" = "-L" ]; then shift 4; fi\n'
            'case "$1" in\n'
            '  has-session) exit 1 ;;\n'
            '  new-session) printf "%%0\\n" ;;\n'
            '  attach-session) printf "%s\\n" "$$"; exit 17 ;;\n'
            'esac\n',
            encoding="utf-8",
        )
        fake_tmux.chmod(0o755)
        cases = [
            ({}, []),
            ({"AGENT_MUX_TMUX_SOCKET": "test-socket"}, ["-L", "test-socket", "-f", "/dev/null"]),
            (
                {"AGENT_MUX_TMUX_SOCKET": "test-socket", "AGENT_MUX_TMUX_CONF": "/tmp/custom conf"},
                ["-L", "test-socket", "-f", "/tmp/custom conf"],
            ),
        ]
        for routing, prefix in cases:
            with self.subTest(routing=routing):
                env = self._base_env()
                for key in ("AGENT_MUX_TMUX_SOCKET", "AGENT_MUX_TMUX_CONF"):
                    env.pop(key, None)
                args_file = self.root / "attach-args"
                env.update({
                    "PATH": str(fake_bin) + os.pathsep + env["PATH"],
                    "AGENT_MUX_TTY_POLICY": "allow_headless_test",
                    "AGENT_MUX_ATTACH_POLICY": "attach",
                    "ATTACH_ARGS": str(args_file),
                    **routing,
                })
                with subprocess.Popen(
                    [str(self.agent_mux), "exec", "--name", "codex", "--mode", "mux", "--", str(self.live_agent)],
                    cwd=str(self.project_dir),
                    env=env,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                ) as proc:
                    stdout, stderr = proc.communicate(timeout=10)
                    self.assertEqual(proc.returncode, 17, stderr)
                    self.assertEqual(stdout.strip(), str(proc.pid))
                self.assertEqual(
                    args_file.read_text(encoding="utf-8").splitlines(),
                    [*prefix, "attach-session", "-t", "ws-demo-repo-codex"],
                )

    @unittest.skipUnless(shutil.which("tmux"), "tmux binary required for layout tests")
    def test_mux_breakout_toggles_and_preserves_live_agent_pid(self) -> None:
        tty_env = {
            **self._base_env(),
            "AGENT_MUX_TTY_POLICY": "allow_headless_test",
            "AGENT_MUX_ATTACH_POLICY": "detached",
        }
        launch = subprocess.run(
            [str(self.agent_mux), "exec", "--name", "agy", "--", str(self.live_agent)],
            cwd=str(self.project_dir),
            env=tty_env,
            capture_output=True,
            text=True,
            check=True,
        )
        session = launch.stdout.strip()
        self.assertEqual(session, "ws-demo-repo-agy")

        # Wait briefly for pane process startup
        time.sleep(0.15)
        self.assertEqual(self._tmux("show-option", "-qv", "-t", session, "@project-dir"), str(self.project_dir.resolve()))

        initial_panes = self._tmux(
            "list-panes", "-t", f"{session}:0", "-F", "#{pane_id}|#{pane_pid}|#{@agent-harness}"
        ).splitlines()
        self.assertEqual(len(initial_panes), 1)
        agent_pane_id, agent_pid, harness_tag = initial_panes[0].split("|")
        self.assertEqual(harness_tag, "agy")

        # 1. Breakout into Neovim workspace split (1 pane -> 2 panes)
        subprocess.run(
            [str(self.agent_mux), "toggle-nvim", f"{session}:0", agent_pane_id],
            env=tty_env,
            check=True,
        )
        panes_after_nvim = self._tmux(
            "list-panes", "-t", f"{session}:0", "-F", "#{pane_id}|#{pane_pid}|#{@agent-drawer}|#{@agent-harness}"
        ).splitlines()
        self.assertEqual(len(panes_after_nvim), 2)
        self.assertTrue(any(f"|{agent_pid}||agy" in line for line in panes_after_nvim))
        self.assertTrue(any("|nvim|" in line for line in panes_after_nvim))

        # 2. Second toggle-nvim zooms back to full-screen agent without killing nvim
        subprocess.run(
            [str(self.agent_mux), "toggle-nvim", f"{session}:0", agent_pane_id],
            env=tty_env,
            check=True,
        )
        self.assertEqual(self._tmux("display-message", "-p", "-t", f"{session}:0", "#{window_zoomed_flag}"), "1")
        self.assertEqual(len(self._tmux("list-panes", "-t", f"{session}:0").splitlines()), 2)

        # 3. Third toggle-nvim unzooms back to the 2-pane split
        subprocess.run(
            [str(self.agent_mux), "toggle-nvim", f"{session}:0", agent_pane_id],
            env=tty_env,
            check=True,
        )
        self.assertEqual(self._tmux("display-message", "-p", "-t", f"{session}:0", "#{window_zoomed_flag}"), "0")

        # 4. Breakout shell drawer adds 3rd bottom pane while keeping agent PID alive
        subprocess.run(
            [str(self.agent_mux), "toggle-shell", f"{session}:0", agent_pane_id],
            env=tty_env,
            check=True,
        )
        panes_after_shell = self._tmux(
            "list-panes", "-t", f"{session}:0", "-F", "#{pane_pid}|#{@agent-drawer}|#{@agent-harness}"
        ).splitlines()
        self.assertEqual(len(panes_after_shell), 3)
        self.assertIn(f"{agent_pid}||agy", panes_after_shell)
        self.assertTrue(any("|shell|" in line for line in panes_after_shell))

        # 5. Concurrent launch in same directory allocates ws-demo-repo-agy-2 cleanly
        launch2 = subprocess.run(
            [str(self.agent_mux), "exec", "--name", "agy", "--", str(self.live_agent)],
            cwd=str(self.project_dir),
            env=tty_env,
            capture_output=True,
            text=True,
            check=True,
        )
        session2 = launch2.stdout.strip()
        self.assertEqual(session2, "ws-demo-repo-agy-2")

        # 6. promote-ide converts 1-pane session2 directly into 3-pane IDE layout preserving PID
        s2_pane, s2_pid = self._tmux(
            "list-panes", "-t", f"{session2}:0", "-F", "#{pane_id}|#{pane_pid}"
        ).split("|")
        subprocess.run(
            [str(self.agent_mux), "promote-ide", f"{session2}:0", s2_pane],
            env=tty_env,
            check=True,
        )
        s2_panes = self._tmux(
            "list-panes", "-t", f"{session2}:0", "-F", "#{pane_pid}|#{@agent-drawer}|#{@agent-harness}"
        ).splitlines()
        self.assertEqual(len(s2_panes), 3)
        self.assertIn(f"{s2_pid}||agy", s2_panes)

    @unittest.skipUnless(shutil.which("tmux"), "tmux binary required for layout tests")
    def test_shell_drawer_closes_on_sigint_exit_130_and_reaps_dead_drawers(self) -> None:
        exit_130_shell = self.root / "exit-130-zsh"
        exit_130_shell.write_text("#!/bin/sh\nsleep 0.2\nexit 130\n", encoding="utf-8")
        exit_130_shell.chmod(0o755)
        mux130_dir = self.root / "mux130_dir"
        mux130_dir.mkdir()
        mux_130 = build_rendered_agent_mux(mux130_dir, self.nvim_stub, exit_130_shell)

        tty_env = {
            **self._base_env(),
            "AGENT_MUX_TTY_POLICY": "allow_headless_test",
            "AGENT_MUX_ATTACH_POLICY": "detached",
        }
        # Pre-seed an existing tmux window with remain-on-exit=failed to simulate un-reloaded server state.
        anchor_pane = self._tmux(
            "new-session", "-d", "-s", "legacy-win", "-c", str(self.project_dir), "-P", "-F", "#{pane_id}", str(self.nvim_stub)
        )
        self._tmux("set-window-option", "-t", "legacy-win:0", "remain-on-exit", "failed")

        # 1. Spawning toggle-shell sets remain-on-exit=off on the shell pane so exit 130 closes it cleanly.
        subprocess.run(
            [str(mux_130), "toggle-shell", "legacy-win:0", anchor_pane],
            env=tty_env,
            check=True,
        )
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            panes = self._tmux("list-panes", "-t", "legacy-win:0", "-F", "#{pane_id}|#{@agent-drawer}|#{pane_dead}").splitlines()
            if len(panes) == 1:
                break
            time.sleep(0.05)
        panes = self._tmux("list-panes", "-t", "legacy-win:0", "-F", "#{pane_id}|#{@agent-drawer}|#{pane_dead}").splitlines()
        self.assertEqual(panes, [f"{anchor_pane}||0"])

        # 2. If a drawer pane was forcibly left dead (remain-on-exit=on), toggle-shell reaps it and spawns a live shell.
        dead_pane = self._tmux(
            "split-window", "-v", "-t", "legacy-win:0", "-P", "-F", "#{pane_id}", "sh -c 'sleep 0.1; exit 130'"
        )
        self._tmux("set-option", "-p", "-t", dead_pane, "remain-on-exit", "on")
        self._tmux("set-option", "-p", "-t", dead_pane, "@agent-drawer", "shell")
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            state = self._tmux("display-message", "-p", "-t", dead_pane, "#{pane_dead}")
            if state == "1":
                break
            time.sleep(0.05)
        self.assertEqual(self._tmux("display-message", "-p", "-t", dead_pane, "#{pane_dead}"), "1")

        subprocess.run(
            [str(self.agent_mux), "toggle-shell", "legacy-win:0", anchor_pane],
            env=tty_env,
            check=True,
        )
        live_panes = self._tmux(
            "list-panes", "-t", "legacy-win:0", "-F", "#{pane_id}|#{@agent-drawer}|#{pane_dead}"
        ).splitlines()
        self.assertEqual(len(live_panes), 2)
        self.assertTrue(all(not line.startswith(f"{dead_pane}|") for line in live_panes))
        self.assertTrue(any(line.endswith("|shell|0") for line in live_panes))


if __name__ == "__main__":
    unittest.main()
