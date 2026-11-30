"""Exercise git-aicommit and git-shamend routing, length refinement, refusal, and provenance."""

import json
import os
from pathlib import Path
import shutil
import sys
import stat
import subprocess
import tempfile
import unittest


class GitAicommitTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.repo = self.root / "repo"
        self.bin_dir = self.root / "bin"
        self.plugin_bin_dir = self.root / "plugin-bin"
        self.hooks_dir = self.root / "hooks"
        self.state_dir = self.root / "state"
        self.repo.mkdir()
        self.bin_dir.mkdir()
        self.plugin_bin_dir.mkdir()
        self.hooks_dir.mkdir()
        self.state_dir.mkdir()

        self.git_aicommit = Path(os.environ["GIT_AICOMMIT"]).resolve(strict=True)
        self.git_shamend = Path(os.environ["GIT_SHAMEND"]).resolve(strict=True)
        self.post_rewrite_hook = Path(os.environ["POST_REWRITE_HOOK"]).resolve(strict=True)

        (self.hooks_dir / "post-rewrite").symlink_to(self.post_rewrite_hook)

        # Mirror production PATH ordering: stubs -> home.packages (git-shamend, git-aicommit) -> zsh plugin git-shamend -> system PATH.
        self.environment = {
            "PATH": ":".join(
                [
                    str(self.bin_dir),
                    str(self.git_shamend.parent),
                    str(self.git_aicommit.parent),
                    str(self.plugin_bin_dir),
                    os.environ["PATH"],
                ]
            ),
            "HOME": str(self.root),
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "TEST_STATE_DIR": str(self.state_dir),
            "TEST_PROFILE": "personal",
            "TEST_RESPONSE": "Feat(Git): Add Headless Commit Helper",
        }

        # Shadowed plugin binary: fails loudly if PATH resolution ever falls through to git-extra-commands.
        plugin_shamend = self.plugin_bin_dir / "git-shamend"
        plugin_shamend.write_text(
            f"#!{shutil.which('sh')}\n"
            'echo "error: shadowed plugin git-shamend should not run" >&2\n'
            "exit 99\n"
        )
        plugin_shamend.chmod(0o755)

        self.install_stub(
            "profile-router",
            """#!/usr/bin/env python3
import os, sys
if sys.argv[1:] == ["--show-profile"]:
    print(os.environ["TEST_PROFILE"])
    raise SystemExit(0)
raise SystemExit(f"unexpected profile-router args: {sys.argv[1:]}")
""",
        )
        self.install_stub(
            "agy",
            """#!/usr/bin/env python3
import json, os, pathlib, sys
args = sys.argv[1:]
prompt = None
i = 0
while i < len(args):
    arg = args[i]
    if arg == "--settings":
        val = args[i + 1]
        if "mcpServers" in val:
            sys.stderr.write('Error: --settings: unknown setting "mcpServers"\\n')
            raise SystemExit(1)
        i += 2
    elif arg.startswith("--settings="):
        if "mcpServers" in arg:
            sys.stderr.write('Error: --settings: unknown setting "mcpServers"\\n')
            raise SystemExit(1)
        i += 1
    elif arg in ("-p", "--print", "--prompt"):
        if i + 1 >= len(args):
            sys.stderr.write("flag needs an argument: -p\\n")
            raise SystemExit(2)
        val = args[i + 1]
        if val.startswith("-"):
            sys.stderr.write(f'Error: -p took "{val}" as its prompt\\n')
            raise SystemExit(1)
        prompt = val
        i += 2
    elif arg.startswith("-p="):
        prompt = arg[len("-p="):]
        i += 1
    elif arg == "--effort":
        i += 2
    elif arg == "--disable-slash-commands":
        i += 1
    else:
        sys.stderr.write(f"unexpected agy arg: {arg}\\n")
        raise SystemExit(1)

if not prompt:
    sys.stderr.write('Error: empty prompt. Usage: agy --print "your prompt here"\\n')
    raise SystemExit(1)

state = pathlib.Path(os.environ["TEST_STATE_DIR"])
calls_path = state / "agy_calls.json"
calls = json.loads(calls_path.read_text()) if calls_path.exists() else []
entry = {
    "args": args,
    "prompt": prompt,
    "stdin": sys.stdin.read(),
}
calls.append(entry)
calls_path.write_text(json.dumps(calls))
(state / "agy.json").write_text(json.dumps(entry))

responses_raw = os.environ.get("TEST_RESPONSES")
if responses_raw:
    responses = json.loads(responses_raw)
    idx = min(len(calls) - 1, len(responses) - 1)
    reply = responses[idx]
else:
    reply = os.environ["TEST_RESPONSE"]
sys.stdout.write(reply + "\\n")
""",
        )
        self.install_stub(
            "claude-secondary",
            """#!/usr/bin/env python3
import json, os, pathlib, sys
args = sys.argv[1:]
state = pathlib.Path(os.environ["TEST_STATE_DIR"])
calls_path = state / "claude-secondary_calls.json"
calls = json.loads(calls_path.read_text()) if calls_path.exists() else []
entry = {
    "args": args,
    "prompt": args[-1] if args else "",
    "stdin": sys.stdin.read(),
}
calls.append(entry)
calls_path.write_text(json.dumps(calls))
(state / "claude-secondary.json").write_text(json.dumps(entry))

responses_raw = os.environ.get("TEST_RESPONSES")
if responses_raw:
    responses = json.loads(responses_raw)
    idx = min(len(calls) - 1, len(responses) - 1)
    reply = responses[idx]
else:
    reply = os.environ["TEST_RESPONSE"]
sys.stdout.write(reply + "\\n")
""",
        )

        self.configure_repo(self.repo)
        (self.repo / "tracked.txt").write_text("initial\n")
        self.git("add", "tracked.txt")
        self.git("commit", "--quiet", "-m", "chore: initial fixture")

    def configure_repo(self, repo_path: Path):
        self.git("init", "--quiet", "--initial-branch=main", cwd=repo_path)
        self.git("config", "user.name", "Commit Test", cwd=repo_path)
        self.git("config", "user.email", "commit@example.invalid", cwd=repo_path)
        self.git("config", "commit.gpgsign", "false", cwd=repo_path)
        self.git("config", "core.hooksPath", str(self.hooks_dir), cwd=repo_path)
        self.git("config", "alias.aicommit", "!git-aicommit", cwd=repo_path)
        self.git("config", "alias.shamend", "!git-shamend", cwd=repo_path)

    def install_stub(self, name, content):
        target = self.bin_dir / name
        target.write_text(content.replace("#!/usr/bin/env python3", f"#!{sys.executable}", 1))
        target.chmod(target.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    def git(self, *args, env_overrides=None, cwd=None):
        env = dict(self.environment)
        if env_overrides:
            env.update(env_overrides)
        return subprocess.run(
            ["git", *args],
            cwd=cwd or self.repo,
            env=env,
            text=True,
            capture_output=True,
        )

    def reset_calls(self):
        for path in self.state_dir.glob("*.json"):
            path.unlink()

    def read_invocation(self, agent):
        record = self.state_dir / f"{agent}.json"
        if not record.exists():
            return None
        return json.loads(record.read_text())

    def read_invocations(self, agent):
        record = self.state_dir / f"{agent}_calls.json"
        if not record.exists():
            return []
        return json.loads(record.read_text())

    def test_personal_profile_invokes_agy_sanitizes_lowercases_and_avoids_duplicate_output(self):
        (self.repo / "feature.txt").write_text("hello world\n")
        self.git("add", "feature.txt")
        trailer = "Co-" + "Authored-By: Bot <bot@example.invalid>"
        result = self.git(
            "aicommit",
            env_overrides={
                "TEST_PROFILE": "personal",
                "TEST_RESPONSE": f"```text\n{trailer}\n  `Feat(Git): Add Headless Helper`  \n```",
            },
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("commit message:", result.stderr)
        self.assertNotIn("commit message:", result.stdout)
        self.assertEqual(result.stdout.count("feat(git): add headless helper"), 1)
        self.assertIsNone(self.read_invocation("claude-secondary"))

        agy_call = self.read_invocation("agy")
        self.assertIsNotNone(agy_call)
        self.assertEqual(
            agy_call["args"][:3],
            ["--effort", "low", "--disable-slash-commands"],
        )
        self.assertEqual(len(agy_call["args"]), 4)
        self.assertTrue(agy_call["args"][3].startswith("-p="))
        self.assertIn("+hello world", agy_call["prompt"])
        self.assertEqual(agy_call["stdin"], "")

        subject = self.git("log", "-1", "--format=%B", "HEAD").stdout.strip()
        self.assertEqual(subject, "feat(git): add headless helper")

    def test_work_profile_routes_to_claude_secondary(self):
        (self.repo / "arro.txt").write_text("corporate change\n")
        self.git("add", "arro.txt")
        result = self.git(
            "aicommit",
            env_overrides={
                "TEST_PROFILE": "work",
                "TEST_RESPONSE": "Fix(Billing): Handle Retry Backoff",
            },
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIsNone(self.read_invocation("agy"))

        claude_call = self.read_invocation("claude-secondary")
        self.assertIsNotNone(claude_call)
        self.assertEqual(
            claude_call["args"][:-1],
            [
                "--effort",
                "low",
                "--tools",
                "",
                "--strict-mcp-config",
                "--disable-slash-commands",
                "--no-session-persistence",
                "-p",
            ],
        )
        self.assertIn("+corporate change", claude_call["args"][-1])
        self.assertEqual(claude_call["stdin"], "")
        subject = self.git("log", "-1", "--format=%B", "HEAD").stdout.strip()
        self.assertEqual(subject, "fix(billing): handle retry backoff")

    def test_empty_staged_changes_exits_before_agent_call(self):
        (self.repo / "tracked.txt").write_text("unstaged modification\n")
        result = self.git("aicommit")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("no staged changes to commit", result.stderr)
        self.assertIsNone(self.read_invocation("agy"))
        self.assertIsNone(self.read_invocation("claude-secondary"))

    def test_stage_all_flag_diffs_and_commits_tracked_changes(self):
        (self.repo / "tracked.txt").write_text("modified without git add\n")
        result = self.git(
            "aicommit",
            "-a",
            env_overrides={"TEST_RESPONSE": "Refactor: Update Tracked Content"},
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        agy_call = self.read_invocation("agy")
        self.assertIn("+modified without git add", agy_call["prompt"])
        subject = self.git("log", "-1", "--format=%B", "HEAD").stdout.strip()
        self.assertEqual(subject, "refactor: update tracked content")

    def test_edit_flag_forwards_to_git_editor(self):
        editor = self.bin_dir / "fake-editor"
        editor.write_text(
            "#!/usr/bin/env python3\n"
            "import pathlib, sys\n"
            "p = pathlib.Path(sys.argv[1])\n"
            "p.write_text(p.read_text().rstrip() + '\\n\\ndetails from editor\\n')\n"
        )
        editor.chmod(0o755)

        (self.repo / "edited.txt").write_text("edit flow\n")
        self.git("add", "edited.txt")
        result = self.git(
            "aicommit",
            "-e",
            env_overrides={
                "GIT_EDITOR": str(editor),
                "TEST_RESPONSE": "Docs: Document Commit Helper",
            },
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        body = self.git("log", "-1", "--format=%B", "HEAD").stdout.strip()
        self.assertEqual(body, "docs: document commit helper\n\ndetails from editor")

    def test_large_diff_truncation_succeeds_under_pipefail(self):
        (self.repo / "large.txt").write_text("line of content for large diff\n" * 4000)
        self.git("add", "large.txt")
        result = self.git(
            "aicommit",
            env_overrides={"TEST_RESPONSE": "Chore: Seed Large Fixture"},
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        agy_call = self.read_invocation("agy")
        self.assertLessEqual(len(agy_call["prompt"]), 36000)
        subject = self.git("log", "-1", "--format=%B", "HEAD").stdout.strip()
        self.assertEqual(subject, "chore: seed large fixture")

    def test_boundary_72_chars_and_trailing_period_succeed_without_refinement(self):
        exact_72 = "feat(git): " + ("a" * 61)
        self.assertEqual(len(exact_72), 72)

        (self.repo / "boundary.txt").write_text("72 boundary\n")
        self.git("add", "boundary.txt")
        result = self.git(
            "aicommit",
            env_overrides={"TEST_RESPONSE": f"{exact_72}."},
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(self.read_invocations("agy")), 1)
        subject = self.git("log", "-1", "--format=%B", "HEAD").stdout.strip()
        self.assertEqual(subject, exact_72)

    def test_preamble_commentary_prefers_conventional_commit_line(self):
        (self.repo / "preamble.txt").write_text("commentary test\n")
        self.git("add", "preamble.txt")
        result = self.git(
            "aicommit",
            env_overrides={
                "TEST_RESPONSE": "Refined commit subject:\nFeat(Git): Enforce `git-aicommit` Cap.",
            },
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        subject = self.git("log", "-1", "--format=%B", "HEAD").stdout.strip()
        self.assertEqual(subject, "feat(git): enforce `git-aicommit` cap")

    def test_over_limit_refines_on_first_pass_for_personal_and_work_profiles(self):
        over_limit = "feat(git): replace legacy commit wrapper with headless profile-routed cli tool"
        self.assertEqual(len(over_limit), 78)
        refined = "feat(git): add profile-routed commit cli"

        for profile, agent in (("personal", "agy"), ("work", "claude-secondary")):
            with self.subTest(profile=profile):
                self.reset_calls()
                (self.repo / f"{profile}.txt").write_text(f"{profile} content\n")
                self.git("add", f"{profile}.txt")
                result = self.git(
                    "aicommit",
                    env_overrides={
                        "TEST_PROFILE": profile,
                        "TEST_RESPONSES": json.dumps([over_limit, refined]),
                    },
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                calls = self.read_invocations(agent)
                self.assertEqual(len(calls), 2)
                self.assertIn("78 characters, 6 over limit", calls[1]["prompt"])
                self.assertIn(over_limit, calls[1]["prompt"])
                self.assertIn(f"{profile}.txt", calls[1]["prompt"])
                subject = self.git("log", "-1", "--format=%B", "HEAD").stdout.strip()
                self.assertEqual(subject, refined)

    def test_over_limit_refines_on_second_pass(self):
        draft_1 = "feat(git): " + ("x" * 74)  # 85 chars
        draft_2 = "feat(git): " + ("y" * 64)  # 75 chars
        draft_3 = "feat(git): enforce 72-character subject limit"

        (self.repo / "two_pass.txt").write_text("two pass\n")
        self.git("add", "two_pass.txt")
        result = self.git(
            "aicommit",
            env_overrides={
                "TEST_RESPONSES": json.dumps([draft_1, draft_2, draft_3]),
            },
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = self.read_invocations("agy")
        self.assertEqual(len(calls), 3)
        self.assertIn("85 characters, 13 over limit", calls[1]["prompt"])
        self.assertIn("75 characters, 3 over limit", calls[2]["prompt"])
        subject = self.git("log", "-1", "--format=%B", "HEAD").stdout.strip()
        self.assertEqual(subject, draft_3)

    def test_over_limit_after_two_refinements_refuses_to_commit(self):
        head_before = self.git("rev-parse", "HEAD").stdout.strip()
        draft_1 = "feat(git): " + ("a" * 74)  # 85 chars
        draft_2 = "feat(git): " + ("b" * 67)  # 78 chars
        draft_3 = "feat(git): " + ("c" * 62)  # 73 chars

        (self.repo / "refuse.txt").write_text("must not commit\n")
        self.git("add", "refuse.txt")
        result = self.git(
            "aicommit",
            env_overrides={
                "TEST_RESPONSES": json.dumps([draft_1, draft_2, draft_3]),
            },
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(len(self.read_invocations("agy")), 3)
        self.assertIn("error: commit message exceeds 72 characters (73):", result.stderr)
        self.assertEqual(self.git("rev-parse", "HEAD").stdout.strip(), head_before)

    def test_shamend_on_aicommit_head_regenerates_across_combined_diff_and_chains(self):
        (self.repo / "alpha.txt").write_text("alpha line\n")
        self.git("add", "alpha.txt")
        first = self.git("aicommit", env_overrides={"TEST_RESPONSE": "feat: add alpha"})
        self.assertEqual(first.returncode, 0, first.stderr)
        first_sha = self.git("rev-parse", "HEAD").stdout.strip()

        self.reset_calls()
        (self.repo / "beta.txt").write_text("beta line\n")
        self.git("add", "beta.txt")
        second = self.git(
            "shamend",
            env_overrides={"TEST_RESPONSE": "feat: add alpha and beta"},
        )
        self.assertEqual(second.returncode, 0, second.stderr)
        second_sha = self.git("rev-parse", "HEAD").stdout.strip()
        self.assertNotEqual(first_sha, second_sha)

        agy_call = self.read_invocation("agy")
        self.assertIsNotNone(agy_call)
        # Combined diff against HEAD^ must contain both original alpha.txt and newly staged beta.txt.
        self.assertIn("+alpha line", agy_call["prompt"])
        self.assertIn("+beta line", agy_call["prompt"])
        # Recent log must come from HEAD^ so the superseded subject does not pollute style context.
        self.assertNotIn("feat: add alpha", agy_call["prompt"])
        self.assertEqual(
            self.git("log", "-1", "--format=%B", "HEAD").stdout.strip(),
            "feat: add alpha and beta",
        )

        # Consecutive shamend (-a) must still recognize the amended SHA as aicommit-created.
        self.reset_calls()
        (self.repo / "beta.txt").write_text("beta v2 line\n")
        third = self.git(
            "shamend",
            "-a",
            env_overrides={"TEST_RESPONSE": "feat: add alpha and updated beta"},
        )
        self.assertEqual(third.returncode, 0, third.stderr)
        agy_call_2 = self.read_invocation("agy")
        self.assertIsNotNone(agy_call_2)
        self.assertIn("+alpha line", agy_call_2["prompt"])
        self.assertIn("+beta v2 line", agy_call_2["prompt"])
        self.assertEqual(
            self.git("log", "-1", "--format=%B", "HEAD").stdout.strip(),
            "feat: add alpha and updated beta",
        )
        # Commit count on branch: initial fixture + single amended feature commit = 2.
        commit_count = int(self.git("rev-list", "--count", "HEAD").stdout.strip())
        self.assertEqual(commit_count, 2)

    def test_shamend_on_normal_git_commit_behaves_normally_without_agent(self):
        (self.repo / "manual.txt").write_text("part 1\n")
        self.git("add", "manual.txt")
        self.git("commit", "-m", "feat: manual commit subject")

        self.reset_calls()
        (self.repo / "manual.txt").write_text("part 1\npart 2\n")
        self.git("add", "manual.txt")
        result = self.git("shamend")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIsNone(self.read_invocation("agy"))
        self.assertIsNone(self.read_invocation("claude-secondary"))
        self.assertEqual(
            self.git("log", "-1", "--format=%B", "HEAD").stdout.strip(),
            "feat: manual commit subject",
        )
        self.assertEqual(
            self.git("show", "HEAD:manual.txt").stdout,
            "part 1\npart 2\n",
        )

    def test_manual_git_commit_amend_clears_aicommit_provenance_for_shamend(self):
        (self.repo / "override.txt").write_text("step 1\n")
        self.git("add", "override.txt")
        res = self.git("aicommit", env_overrides={"TEST_RESPONSE": "feat: initial ai subject"})
        self.assertEqual(res.returncode, 0, res.stderr)

        # User manually rewrites the commit message via git commit --amend.
        manual_amend = self.git("commit", "--amend", "-m", "fix: hand-authored subject")
        self.assertEqual(manual_amend.returncode, 0, manual_amend.stderr)

        self.reset_calls()
        (self.repo / "override.txt").write_text("step 1\nstep 2\n")
        self.git("add", "override.txt")
        shamend_res = self.git("shamend")
        self.assertEqual(shamend_res.returncode, 0, shamend_res.stderr)
        self.assertIsNone(self.read_invocation("agy"))
        self.assertEqual(
            self.git("log", "-1", "--format=%B", "HEAD").stdout.strip(),
            "fix: hand-authored subject",
        )

    def test_shamend_ancestor_commit_respects_per_commit_provenance_and_preserves_head(self):
        (self.repo / "base.txt").write_text("base v1\n")
        self.git("add", "base.txt")
        c1 = self.git("aicommit", env_overrides={"TEST_RESPONSE": "feat: add base v1"})
        self.assertEqual(c1.returncode, 0, c1.stderr)

        (self.repo / "guide.txt").write_text("guide v1\n")
        self.git("add", "guide.txt")
        c2 = self.git("aicommit", env_overrides={"TEST_RESPONSE": "docs: add guide"})
        self.assertEqual(c2.returncode, 0, c2.stderr)

        # Stage a fixup targeting HEAD~1 while keeping an unstaged modification in tracked.txt.
        self.reset_calls()
        (self.repo / "base.txt").write_text("base v1\nbase v2\n")
        self.git("add", "base.txt")
        (self.repo / "tracked.txt").write_text("unstaged work in progress\n")

        res = self.git(
            "shamend",
            "HEAD~1",
            env_overrides={"TEST_RESPONSE": "feat: add base v1 and v2"},
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(len(self.read_invocations("agy")), 1)
        self.assertEqual(
            self.git("log", "-1", "--format=%B", "HEAD~1").stdout.strip(),
            "feat: add base v1 and v2",
        )
        self.assertEqual(
            self.git("log", "-1", "--format=%B", "HEAD").stdout.strip(),
            "docs: add guide",
        )
        self.assertEqual((self.repo / "tracked.txt").read_text(), "unstaged work in progress\n")
        (self.repo / "tracked.txt").write_text("initial\n")

        # post-rewrite remapped C2's SHA on rebase, so shamend on HEAD still uses git-aicommit.
        self.reset_calls()
        (self.repo / "guide.txt").write_text("guide v1\nguide v2\n")
        self.git("add", "guide.txt")
        res_head = self.git(
            "shamend",
            env_overrides={"TEST_RESPONSE": "docs: expand guide"},
        )
        self.assertEqual(res_head.returncode, 0, res_head.stderr)
        self.assertEqual(len(self.read_invocations("agy")), 1)
        self.assertEqual(
            self.git("log", "-1", "--format=%B", "HEAD").stdout.strip(),
            "docs: expand guide",
        )

    def test_shamend_normal_ancestor_commit_rebases_without_agent(self):
        (self.repo / "norm1.txt").write_text("n1\n")
        self.git("add", "norm1.txt")
        self.git("commit", "-m", "feat: normal ancestor")

        (self.repo / "norm2.txt").write_text("n2\n")
        self.git("add", "norm2.txt")
        self.git("commit", "-m", "docs: normal head")

        self.reset_calls()
        (self.repo / "norm1.txt").write_text("n1\nn1b\n")
        self.git("add", "norm1.txt")
        res = self.git("shamend", "HEAD~1")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIsNone(self.read_invocation("agy"))
        self.assertEqual(
            self.git("log", "-1", "--format=%B", "HEAD~1").stdout.strip(),
            "feat: normal ancestor",
        )
        self.assertEqual(
            self.git("show", "HEAD~1:norm1.txt").stdout,
            "n1\nn1b\n",
        )

    def test_shamend_root_aicommit_handles_missing_parent(self):
        fresh = self.root / "fresh-repo"
        fresh.mkdir()
        self.configure_repo(fresh)

        (fresh / "init.txt").write_text("root line\n")
        self.git("add", "init.txt", cwd=fresh)
        r1 = self.git(
            "aicommit",
            cwd=fresh,
            env_overrides={"TEST_RESPONSE": "feat: bootstrap root"},
        )
        self.assertEqual(r1.returncode, 0, r1.stderr)

        self.reset_calls()
        (fresh / "second.txt").write_text("second line\n")
        self.git("add", "second.txt", cwd=fresh)
        r2 = self.git(
            "shamend",
            cwd=fresh,
            env_overrides={"TEST_RESPONSE": "feat: bootstrap root and second"},
        )
        self.assertEqual(r2.returncode, 0, r2.stderr)
        agy_call = self.read_invocation("agy")
        self.assertIn("+root line", agy_call["prompt"])
        self.assertIn("+second line", agy_call["prompt"])
        self.assertEqual(
            self.git("log", "-1", "--format=%B", "HEAD", cwd=fresh).stdout.strip(),
            "feat: bootstrap root and second",
        )


if __name__ == "__main__":
    unittest.main()
