# Savior development launcher

Savior rewrites supported Claude Code prompt submissions locally. This Home
Manager module loads its source plugin through the existing `claude` and
`claude-secondary` wrappers, after profile routing. It preserves each client's
configured account and settings directory.

The module defaults to enabled when `programs.claude.enable` is enabled.
`programs.savior.enable = false` restores the ordinary Claude launch path.
`programs.savior.repository` selects the upstream Git repository; refreshes track
its `main` branch. This explicitly trusts source code from that branch to run
under the current user during setup.
`programs.savior.replacementStrategy` defaults to `omit` (passing
`SAVIOR_REPLACEMENT_STRATEGY=omit` on launch so detected spans are removed rather
than replaced with upstream's demonstration phrase); set it to `fixed_phrase`
with `programs.savior.replacement` for a custom phrase. Explicit
`SAVIOR_REPLACEMENT_STRATEGY` or `SAVIOR_REPLACEMENT` environment variables
override the module defaults.

## Activation

The shared Home Manager activation hook attempts `savior refresh`. On macOS it
runs within nix-darwin's Home Manager activation as the configured user. WSL
uses the standalone Home Manager activation package and builds Linux artifacts
inside WSL. This does not install a plugin into a native Windows `claude.exe`.

Use the repository's [platform activation commands](../../../../../README.md#platform-activation--permissions).
New source files must be included in Git's index before a Git-backed flake sees
them; `path:.` can be used to evaluate an unstaged working tree.

## Refresh and recovery

```sh
savior refresh
savior status
savior doctor
claude-secondary
```

Before activation, run `nix run .#savior -- refresh`,
`nix run .#savior -- status`, or `nix run .#savior -- doctor` from this
repository on either supported platform.

`refresh` resolves the current `main` commit, fetches that exact revision into a
private checkout, installs locked Node dependencies, builds native components,
downloads checksum-verified model files, runs upstream `npm run verify`, and
stages the release binaries (`savior`, `savior-review`, `savior-network`)
directly inside the checkout so `build-cache` eviction cannot break installed
builds. Client compatibility, runtime binary presence, and the local detector's
`doctor` check must pass before the `current` symlink changes. Repeated
activation of an unchanged commit and toolchain reruns the readiness checks
without rebuilding unless staged binaries are missing.

`savior doctor` reruns those offline qualification checks against `current` and
prints a JSON readiness summary. If a prompt submission is dropped with
`local replacement failed; check savior doctor and resubmit` while
`savior doctor` reports `"status": "ready"`, the draft triggered a
protected-span abstention (`protected_span_detected`): a flagged word
overlapped quoted text, `ALL_CAPS`, identifiers, a `>` blockquote, or a 4-space
indented block. Edit or separate the overlapping literal and resubmit.

Setup may access the network. Launching an installed build does not refresh it
or download model files. Ordinary launches recheck client compatibility and local
detector readiness, then pass the resolved checkout through `--plugin-dir`.
Inference remains offline. Open `/savior` in the new session to check plugin
readiness; local setup checks alone do not establish provider receipt.

If a refresh fails, activation reports the failure and retains the preceding
verified checkout. If no usable checkout exists, ordinary launches stop;
management commands such as `claude plugin list` and `claude --version` remain
available. A failed compatibility check also stops ordinary launches.

Builds and `refresh.log` live in `programs.savior.stateDirectory`, defaulting to
`$XDG_STATE_HOME/savior`. The setup log contains build and synthetic-test output;
the launcher does not log prompt arguments. Previous checkouts remain available
to running sessions and are not automatically deleted. Changing the Nix
generation does not roll back this mutable `main` checkout.

## Verification

```sh
python3 -m unittest discover -s modules/home/agents/orchestration/savior -v
nix build path:.#checks.aarch64-darwin.savior --no-link
nix flake check path:. --no-build --all-systems
```

On WSL, select `checks.x86_64-linux.savior`. These checks exercise installation
transactions and launch contracts with synthetic fixtures; runtime replacement
and provider receipt require separate installed-client verification.

The manager is Python and has no separate compiled debug/release modes. Its
upstream native build uses release mode. For manager debugging, run
`python3 -m pdb savior.py /nix/store/...-savior-settings.json refresh` from this
directory, using the settings path in the installed `savior` wrapper. Python
allocation profiling can use `python3 -X tracemalloc` with the same arguments;
it does not measure native inference memory.
