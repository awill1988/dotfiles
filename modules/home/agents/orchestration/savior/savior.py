"""Install verified main revisions without changing client profiles or settings."""

import fcntl
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile


class Savior:
    RUNTIME_BINARIES = ("savior", "savior-review")
    OPTIONAL_BINARIES = ("savior-network",)

    def __init__(self, settings):
        self.settings = settings
        self.state = Path(settings["state_dir"]).resolve()

    def setup_environment(self):
        env = {key: value for key, value in os.environ.items()
               if not key.startswith("SAVIOR_")}
        for key in ("CARGO_TARGET_DIR", "RUSTC_WRAPPER", "RUSTC_WORKSPACE_WRAPPER"):
            env.pop(key, None)
        env.update(GIT_TERMINAL_PROMPT="0", CARGO_TERM_COLOR="never")
        return env

    def run(self, args, directory, env, output):
        subprocess.run(args, cwd=directory, env=env, stdout=output,
                       stderr=subprocess.STDOUT, check=True, timeout=3600)

    def apply_replacement_defaults(self, env):
        env = dict(env)
        if "SAVIOR_REPLACEMENT_STRATEGY" not in env and "SAVIOR_REPLACEMENT" not in env:
            strategy = self.settings.get("replacement_strategy")
            marker = self.settings.get("replacement")
            if strategy is not None:
                env["SAVIOR_REPLACEMENT_STRATEGY"] = strategy
            if marker is not None:
                env["SAVIOR_REPLACEMENT"] = marker
        return env

    def has_runtime_binaries(self, checkout):
        target = checkout / "target"
        return (not target.is_symlink() and
                all((target / "release" / name).is_file() and
                    os.access(target / "release" / name, os.X_OK)
                    for name in self.RUNTIME_BINARIES))

    def stage_binaries(self, checkout, build_cache):
        target = checkout / "target"
        if target.is_symlink():
            target.unlink()
        release = target / "release"
        release.mkdir(parents=True, exist_ok=True)
        for name in (*self.RUNTIME_BINARIES, *self.OPTIONAL_BINARIES):
            source = build_cache / "release" / name
            if source.is_file():
                shutil.copy2(source, release / name)

    def seed_models(self, previous, checkout):
        if previous is None:
            return
        source_root = previous / ".cache/models"
        if not source_root.is_dir():
            return
        for source in source_root.rglob("*"):
            if not source.is_file() or source.is_symlink() or source.name.endswith(".partial"):
                continue
            destination = checkout / ".cache/models" / source.relative_to(source_root)
            destination.parent.mkdir(parents=True, exist_ok=True)
            try:
                os.link(source, destination)
            except OSError:
                shutil.copy2(source, destination)

    def qualify(self, checkout, env, output):
        if not self.has_runtime_binaries(checkout):
            raise ValueError("missing runtime binaries")
        env = self.apply_replacement_defaults(env)
        env = dict(env, SAVIOR_MODEL_DIR=str(checkout / ".cache/models/mudes-en-base"),
                   SAVIOR_CLAUDE_BINARY=self.settings["claude"])
        self.run(["npm", "run", "check:claude"], checkout, env, output)
        self.run(["node", "bridge/cli.mjs", "doctor"], checkout, env, output)

    def current(self):
        checkout = (self.state / "current").resolve(strict=True)
        if checkout.parent != (self.state / "builds").resolve():
            raise ValueError("invalid build location")
        receipt = json.loads((checkout / "savior-install.json").read_text())
        if (receipt["repository"] != self.settings["repository"] or
                receipt.get("verification") != 1 or
                not re.fullmatch(r"[a-f0-9]{64}", receipt["build_id"]) or
                not re.fullmatch(r"[a-f0-9]{40}", receipt["revision"])):
            raise ValueError("build does not match configured repository and toolchain")
        return checkout, receipt

    def refresh(self):
        self.state.mkdir(parents=True, exist_ok=True, mode=0o700)
        with (self.state / "refresh.lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise ValueError("another refresh is running") from error
            self.refresh_locked()

    def refresh_locked(self):
        env = self.setup_environment()
        revision = subprocess.check_output(
            ["git", "ls-remote", "--exit-code", self.settings["repository"], "refs/heads/main"],
            env=env, text=True, timeout=60).split()[0]
        if not re.fullmatch(r"[a-f0-9]{40}", revision):
            raise ValueError("invalid main revision")
        with (self.state / "refresh.log").open("w") as output:
            try:
                previous, receipt = self.current()
            except (OSError, ValueError, KeyError):
                previous, receipt = None, {}
            if (previous is not None and
                    receipt.get("revision") == revision and
                    receipt.get("build_id") == self.settings["build_id"] and
                    self.has_runtime_binaries(previous)):
                self.qualify(previous, env, output)
                print(f"savior: current {revision}")
                return
            builds = self.state / "builds"
            builds.mkdir(exist_ok=True)
            checkout = Path(tempfile.mkdtemp(prefix=revision + "-", dir=builds))
            print(f"savior: preparing {revision}; setup log: {self.state / 'refresh.log'}", flush=True)
            try:
                self.run(["git", "init", "--quiet"], checkout, env, output)
                self.run(["git", "fetch", "--depth=1", self.settings["repository"], revision], checkout, env, output)
                self.run(["git", "checkout", "--detach", "FETCH_HEAD"], checkout, env, output)
                build_cache = self.state / "build-cache" / self.settings["build_id"]
                build_cache.mkdir(parents=True, exist_ok=True)
                (checkout / "target").symlink_to(build_cache, target_is_directory=True)
                # Git's upstream target/ rule ignores directories, but not this symlink.
                with (checkout / ".git/info/exclude").open("a") as excludes:
                    excludes.write("\n/target\n")
                self.run(["npm", "ci", "--no-audit", "--no-fund"], checkout, env, output)
                self.run(["npm", "run", "build"], checkout, env, output)
                self.seed_models(previous, checkout)
                self.run(["npm", "run", "model:fetch"], checkout, env, output)
                verification_env = dict(env, SAVIOR_MODEL_DIR=str(checkout / ".cache/models/mudes-en-base"))
                self.run(["npm", "run", "verify"], checkout, verification_env, output)
                self.stage_binaries(checkout, build_cache)
                self.qualify(checkout, env, output)
                receipt = {"revision": revision, "repository": self.settings["repository"],
                           "build_id": self.settings["build_id"], "verification": 1}
                (checkout / "savior-install.json").write_text(json.dumps(receipt) + "\n")
                # Keep the checkout path stable: native build receipts bind its real path.
                temporary = self.state / "current.next"
                temporary.unlink(missing_ok=True)
                temporary.symlink_to(checkout)
                temporary.replace(self.state / "current")
            except BaseException:
                shutil.rmtree(checkout)
                raise
        print(f"savior: installed {revision}")

    def doctor(self):
        checkout, receipt = self.current()
        env = self.setup_environment()
        for key in ("SAVIOR_REPLACEMENT_STRATEGY", "SAVIOR_REPLACEMENT"):
            if key in os.environ:
                env[key] = os.environ[key]
        with open(os.devnull, "w") as output:
            self.qualify(checkout, env, output)
        effective = self.apply_replacement_defaults(os.environ)
        return dict(
            status="ready",
            revision=receipt["revision"],
            repository=receipt["repository"],
            build_id=receipt["build_id"],
            checkout=str(checkout),
            replacement_strategy=effective.get("SAVIOR_REPLACEMENT_STRATEGY", "fixed_phrase"),
        )

    def launch(self, args):
        # Theme settings are prepended by the existing Claude wrapper.
        command_args = args[2:] if args[:1] == ["--settings"] else args
        management = {"plugin", "plugins", "mcp", "auth", "doctor", "install", "update", "uninstall"}
        if command_args and (command_args[0] in management or
                             command_args in (["--version"], ["-v"], ["--help"], ["-h"])):
            os.execv(self.settings["claude"], [self.settings["claude"], *args])
        checkout, _ = self.current()
        env = self.setup_environment()
        for key in ("SAVIOR_REPLACEMENT_STRATEGY", "SAVIOR_REPLACEMENT"):
            if key in os.environ:
                env[key] = os.environ[key]
        with open(os.devnull, "w") as output:
            self.qualify(checkout, env, output)
        # Preserve the profile router's environment and user replacement preferences.
        env = self.apply_replacement_defaults(os.environ)
        env["SAVIOR_MODEL_DIR"] = str(checkout / ".cache/models/mudes-en-base")
        env.pop("SAVIOR_RUNTIME_DIR", None)
        env.pop("SAVIOR_RELEASE_MANIFEST_SHA256", None)
        os.execve(self.settings["claude"],
                  [self.settings["claude"], "--plugin-dir", str(checkout), *args], env)


def main():
    os.umask(0o077)
    settings = json.loads(Path(sys.argv[1]).read_text())
    application = Savior(settings)
    command, *args = sys.argv[2:] or ["help"]
    if command == "refresh" and not args:
        application.refresh()
    elif command == "status" and not args:
        checkout, receipt = application.current()
        print(json.dumps(dict(receipt, checkout=str(checkout))))
    elif command == "doctor" and not args:
        print(json.dumps(application.doctor()))
    elif command == "launch":
        application.launch(args)
    else:
        print("savior refresh | status | doctor | launch [claude arguments]")
        return 0 if command in ("help", "--help") else 2
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        # Never print launch arguments: they can contain original prompts.
        print(f"savior: {type(error).__name__.lower()}; run savior refresh and inspect refresh.log", file=sys.stderr)
        sys.exit(1)
