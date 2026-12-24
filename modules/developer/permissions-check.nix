{ pkgs }:
let
  inherit (pkgs) lib;
  permsLib = import ./permissions.nix { inherit lib; };

  agyJson = pkgs.writeText "agy-permissions-test.json" (
    builtins.toJSON (permsLib.toAgyPermissions permsLib.defaultPermissions)
  );
  claudeJson = pkgs.writeText "claude-permissions-test.json" (
    builtins.toJSON (permsLib.toClaudePermissions permsLib.defaultPermissions)
  );
  codexRules = pkgs.writeText "codex-rules-test.rules" (
    permsLib.toCodexRules permsLib.defaultPermissions
  );
  opencodeJson = pkgs.writeText "opencode-permissions-test.json" (
    permsLib.toOpencodePermissionsJson permsLib.defaultPermissions
  );

  claudeWorkJson = pkgs.writeText "claude-work-permissions-test.json" (
    builtins.toJSON (
      permsLib.toClaudePermissions {
        commands = {
          extraAllow = [ "galileo-connect *" ];
          allowedEnvPrefixes = permsLib.defaultPermissions.commands.allowedEnvPrefixes // {
            aws = [
              "AWS_PROFILE=work-staging"
              "AWS_PROFILE=work-production"
              "AWS_PROFILE=work-staging AWS_REGION=us-west-2"
            ];
            tofu = [
              "AWS_PROFILE=work-staging"
              "AWS_PROFILE=work-staging AWS_REGION=us-west-2"
            ];
            galileo-connect = [ "AWS_PROFILE=work-staging" ];
          };
        };
        mcp = {
          extraAllow = [ "linear/*" ];
        };
        filesystem = {
          additionalDirectories = [ "~/.config/work" ];
        };
      }
    )
  );
  wildcardRejected = !(builtins.tryEval (permsLib.validateExactEnvPrefix "AWS_PROFILE=*")).success;
  hijackRejected = !(builtins.tryEval (permsLib.validateExactEnvPrefix "PYTHONPATH=/tmp/x")).success;
  injectionRejected =
    !(builtins.tryEval (permsLib.validateExactEnvPrefix "AWS_PROFILE=x sh -c evil")).success;

  verifyScript = pkgs.writeText "verify-agent-permissions.py" ''
    import ast
    import fnmatch
    import json
    import pathlib
    import re
    import sys

    agy = json.loads(pathlib.Path(sys.argv[1]).read_text())
    claude = json.loads(pathlib.Path(sys.argv[2]).read_text())
    codex_text = pathlib.Path(sys.argv[3]).read_text()
    opencode_pairs = json.loads(
        pathlib.Path(sys.argv[4]).read_text(),
        object_pairs_hook=list,
    )
    claude_work = json.loads(pathlib.Path(sys.argv[5]).read_text())

    # 1. AGY invariants & simulated engine (deny > ask > allow)
    for tier in ("allow", "ask", "deny"):
        assert tier in agy and len(agy[tier]) > 0, f"AGY missing {tier}"
        for entry in agy[tier]:
            assert " *)" not in entry, f"AGY literal trailing wildcard bug: {entry}"
            for bad in ("*.key/*", "*.pem/*", "*.pfx/*", "*.p12/*", "/etc/shadow/*", "id_rsa/*"):
                assert bad not in entry, f"AGY malformed sensitive glob {bad} in {entry}"
            if entry.startswith("command(regex:") and entry.endswith(")"):
                pat = entry[len("command(regex:") : -1]
                for unsupported in ("(?=", "(?!", "(?<=", "(?<!"):
                    assert unsupported not in pat, f"Non-RE2 lookaround in {entry}"
                re.compile(pat)

    for expected in (
        "command(git)",
        "command(tofu)",
        "command(aws)",
        "command(uv)",
        "command(pdftotext)",
        "command(brew info)",
    ):
        assert expected in agy["allow"], f"AGY missing {expected}"

    def agy_matches(rule: str, cmd: str) -> bool:
        if not (rule.startswith("command(") and rule.endswith(")")):
            return False
        inner = rule[len("command(") : -1]
        if inner.startswith("regex:"):
            return re.search(inner[len("regex:") :], cmd) is not None
        rule_tokens = inner.split()
        cmd_tokens = cmd.split()
        return len(cmd_tokens) >= len(rule_tokens) and cmd_tokens[: len(rule_tokens)] == rule_tokens

    def agy_eval(cmd: str) -> str:
        for r in agy["deny"]:
            if agy_matches(r, cmd):
                return "deny"
        for r in agy["ask"]:
            if agy_matches(r, cmd):
                return "ask"
        for r in agy["allow"]:
            if agy_matches(r, cmd):
                return "allow"
        return "ask"

    for safe_cmd in (
        "git status",
        "git -C /tmp/repo diff",
        "tofu plan -no-color",
        "aws sts get-caller-identity",
        "aws ec2 describe-instances --filters Name=tag:Action,Values=delete-me",
        "uv run pytest",
        "brew info jq",
        "pdftotext sample.pdf -",
    ):
        assert agy_eval(safe_cmd) == "allow", f"AGY expected allow for {safe_cmd!r}, got {agy_eval(safe_cmd)}"

    for ask_cmd in (
        "git push --force origin main",
        "git push origin main --force",
        "git reset --hard HEAD~1",
        "tofu apply",
        "tofu -chdir=infra destroy",
        "aws ec2 terminate-instances --instance-ids i-123",
        "aws --profile work-staging iam delete-role --role-name foo",
        "aws s3 rb s3://my-bucket",
        "gh repo delete awill1988/demo",
        "docker system prune -af",
        "kubectl delete pod api-0",
        "find . -name '*.tmp' -delete",
        "pass show personal/token",
    ):
        assert agy_eval(ask_cmd) == "ask", f"AGY expected ask for {ask_cmd!r}, got {agy_eval(ask_cmd)}"

    for deny_cmd in (
        "rm -rf /",
        "rm -rf ~",
        "dd if=/dev/zero of=/dev/disk0",
        "cat ~/.ssh/id_ed25519",
        "cat /Users/adam/.aws/credentials",
    ):
        assert agy_eval(deny_cmd) == "deny", f"AGY expected deny for {deny_cmd!r}, got {agy_eval(deny_cmd)}"

    # 2. Claude invariants, v2.1.353 validator checks & simulated engine (deny > ask > allow)
    for tier in ("allow", "ask", "deny"):
        assert tier in claude and len(claude[tier]) > 0, f"Claude missing {tier}"

    for expected in (
        "Bash(git)",
        "Bash(git *)",
        "Bash(tofu)",
        "Bash(tofu *)",
        "Bash(brew outdated)",
        "Bash(brew outdated *)",
        "Bash(MIX_ENV=test mix)",
        "Bash(MIX_ENV=test mix *)",
        "Bash(RAILS_ENV=test rspec *)",
        "Read(//nix/store/**)",
        "Read(//tmp/**)",
        "mcp__contextforge__*",
    ):
        assert expected in claude["allow"], f"Claude allow missing {expected}"

    assert claude_work.get("additionalDirectories") == ["~/.config/work"]
    assert "mcp__linear__*" in claude_work["allow"]
    assert "mcp__contextforge__*" in claude_work["allow"]
    assert "Bash(AWS_PROFILE=work-staging aws *)" in claude_work["allow"]
    assert "Bash(AWS_PROFILE=work-staging galileo-connect *)" in claude_work["allow"]

    # Validate Claude Code v2.1.353 startup warning invariants across allow/ask/deny
    env_assign_re = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)=(.*)$")
    for profile_label, doc in (("default", claude), ("work", claude_work)):
        for tier in ("allow", "ask", "deny"):
            for entry in doc[tier]:
                assert ":*" not in entry, f"Legacy :* rule in {profile_label}.{tier}: {entry}"
                if entry.startswith("Bash(") and entry.endswith(")"):
                    inner = entry[len("Bash(") : -1]
                    toks = inner.split(" ")
                    idx = 0
                    while idx < len(toks):
                        m = env_assign_re.match(toks[idx])
                        if not m:
                            break
                        assert "*" not in m.group(2), (
                            f"Wildcard in env value ({profile_label}.{tier}) triggers Claude v2.1.353 warning: {entry}"
                        )
                        idx += 1
                    if tier == "allow":
                        rest = " ".join(toks[idx:])
                        stripped = rest[:-2] if rest.endswith(" *") else (rest[:-1] if rest.endswith("*") else rest)
                        assert "*" not in stripped, (
                            f"Mid-command wildcard in allow rule ({profile_label}): {entry}"
                        )

    for expected_deny in (
        "Read(~/.ssh/**)",
        "Read(//etc/shadow)",
        "Read(**/*.key)",
        "mcp__fivetran__pause_connector",
    ):
        assert expected_deny in claude["deny"], f"Claude deny missing {expected_deny}"

    for entry in claude["deny"]:
        assert "*.key/*" not in entry and "*.pem/*" not in entry, f"Claude malformed glob: {entry}"

    # Claude Code strips known-safe runtime env vars on allow rules, and strips ALL leading
    # assignments on deny/ask rules.
    CLAUDE_SAFE_ALLOW_ENV = {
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

    def strip_leading_env(cmd: str, only_safe: bool) -> str:
        toks = cmd.split(" ")
        idx = 0
        while idx < len(toks):
            m = env_assign_re.match(toks[idx])
            if not m:
                break
            if only_safe and m.group(1) not in CLAUDE_SAFE_ALLOW_ENV:
                break
            idx += 1
        return " ".join(toks[idx:]) if idx < len(toks) else cmd

    def claude_bash_eval(cmd: str, doc=claude) -> str:
        stripped_any = strip_leading_env(cmd, only_safe=False)
        stripped_safe = strip_leading_env(cmd, only_safe=True)
        for tier in ("deny", "ask", "allow"):
            candidates = {cmd, stripped_safe} if tier == "allow" else {cmd, stripped_any}
            for r in doc[tier]:
                if r.startswith("Bash(") and r.endswith(")"):
                    pat = r[len("Bash(") : -1]
                    if any(fnmatch.fnmatchcase(c, pat) for c in candidates):
                        return tier
        return "ask"

    assert claude_bash_eval('git commit -m "make tests pass now"') == "allow"
    assert claude_bash_eval("NODE_ENV=test pnpm test") == "allow"
    assert claude_bash_eval("RUST_LOG=debug cargo test") == "allow"
    assert claude_bash_eval("MIX_ENV=test mix test") == "allow"
    assert claude_bash_eval("MIX_ENV=prod mix test") == "ask"
    assert claude_bash_eval("MIX_ENV=prod mix ecto.drop") == "ask"
    assert claude_bash_eval("PYTHONPATH=/tmp/evil pytest") == "ask"
    assert claude_bash_eval("FOO=bar rm -rf /") == "deny"
    assert claude_bash_eval("cat ~/.ssh/id_ed25519") == "deny"

    # Work profile exact env prefixes approve intended commands while rejecting command injection
    assert claude_bash_eval("AWS_PROFILE=work-staging AWS_REGION=us-west-2 tofu plan", claude_work) == "allow"
    assert claude_bash_eval("AWS_PROFILE=work-staging AWS_REGION=us-west-2 tofu apply", claude_work) == "ask"
    assert claude_bash_eval("AWS_PROFILE=work-production aws ec2 terminate-instances --instance-ids i-1", claude_work) == "ask"
    assert claude_bash_eval("AWS_PROFILE=unlisted-profile aws sts get-caller-identity", claude_work) == "ask"
    assert claude_bash_eval("AWS_PROFILE=work-staging sh -c evil aws", claude_work) == "ask"

    # 3. Codex Starlark syntax, deduplication & simulated engine (forbidden > prompt > allow)
    tree = ast.parse(codex_text)
    codex_rules = []
    seen_codex = set()
    for node in tree.body:
        assert isinstance(node, ast.Expr) and isinstance(node.value, ast.Call)
        assert isinstance(node.value.func, ast.Name) and node.value.func.id == "prefix_rule"
        kw = {k.arg: ast.literal_eval(k.value) for k in node.value.keywords}
        pattern = kw["pattern"]
        decision = kw["decision"]
        assert decision in ("allow", "prompt", "forbidden")
        for tok in pattern:
            if isinstance(tok, str):
                assert "*" not in tok, f"Codex wildcard token not allowed: {pattern}"
            elif isinstance(tok, list):
                assert len(tok) > 0
                for sub in tok:
                    assert isinstance(sub, str) and "*" not in sub, f"Codex wildcard in union: {sub}"
            else:
                raise AssertionError(f"Unexpected token type in {pattern}")
        sig = (decision, repr(pattern))
        assert sig not in seen_codex, f"Duplicate Codex rule: {sig}"
        seen_codex.add(sig)
        codex_rules.append((decision, pattern))

    decisions_present = {d for d, _ in codex_rules}
    assert decisions_present == {"allow", "prompt", "forbidden"}, f"Missing tiers: {decisions_present}"

    def codex_match(pattern, argv):
        if len(argv) < len(pattern):
            return False
        for expected, actual in zip(pattern, argv):
            if isinstance(expected, list):
                if actual not in expected:
                    return False
            elif expected != actual:
                return False
        return True

    def codex_eval(argv):
        matched = {d for d, pat in codex_rules if codex_match(pat, argv)}
        for tier in ("forbidden", "prompt", "allow"):
            if tier in matched:
                return tier
        return "prompt"

    assert codex_eval(["git", "status"]) == "allow"
    assert codex_eval(["tofu", "plan"]) == "allow"
    assert codex_eval(["tofu", "destroy"]) == "prompt"
    assert codex_eval(["aws", "sts", "get-caller-identity"]) == "allow"
    assert codex_eval(["aws", "ec2", "terminate-instances", "--instance-ids", "i-1"]) == "prompt"
    assert codex_eval(["git", "push", "origin", "--force"]) == "prompt"
    assert codex_eval(["rm", "-rf", "/"]) == "forbidden"
    assert codex_eval(["cat", "~/.ssh/id_ed25519"]) == "forbidden"

    # 4. OpenCode key ordering & last-matching-rule-wins evaluation
    top_dict = dict(opencode_pairs)
    bash_pairs = top_dict["bash"]
    keys = [k for k, _ in bash_pairs]
    assert len(keys) == len(set(keys)), "Duplicate keys in OpenCode permission.bash"
    assert bash_pairs[0] == ("*", "ask"), f"First OpenCode rule must be *=ask, got {bash_pairs[0]}"

    phase_order = {"allow": 1, "ask": 2, "deny": 3}
    highest_phase = 0
    for k, v in bash_pairs[1:]:
        p = phase_order[v]
        assert p >= highest_phase, f"OpenCode ordering violated at {k!r}={v!r} after phase {highest_phase}"
        highest_phase = p

    def opencode_eval(cmd: str) -> str:
        result = "ask"
        for pat, dec in bash_pairs:
            if fnmatch.fnmatchcase(cmd, pat):
                result = dec
        return result

    assert opencode_eval("git status") == "allow"
    assert opencode_eval("git push --force origin main") == "ask"
    assert opencode_eval("aws sts get-caller-identity") == "allow"
    assert opencode_eval("aws ec2 terminate-instances --instance-ids i-1") == "ask"
    assert opencode_eval("rm foo.txt") == "ask"
    assert opencode_eval("rm -rf /") == "deny"
    assert opencode_eval("cat ~/.ssh/id_ed25519") == "deny"

    print("All cross-agent permission invariants verified.")
  '';
in
assert wildcardRejected;
assert hijackRejected;
assert injectionRejected;
pkgs.runCommand "agent-permissions-contracts"
  {
    nativeBuildInputs = [ pkgs.python3 ];
  }
  ''
    export PYTHONDONTWRITEBYTECODE=1
    python3 "${verifyScript}" "${agyJson}" "${claudeJson}" "${codexRules}" "${opencodeJson}" "${claudeWorkJson}"
    touch "$out"
  ''
