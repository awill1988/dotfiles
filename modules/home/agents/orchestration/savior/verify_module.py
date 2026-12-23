import json
import os
from pathlib import Path
import shlex
import subprocess
import sys


contract = json.loads(Path(sys.argv[1]).read_text())
assert contract["enabled"]
assert set(contract["activation"]["after"]) == {"writeBoundary", "linkGeneration"}
assert f'run {contract["package"]}/bin/savior refresh' in contract["activation"]["data"]
assert contract["state_dir"].startswith(contract["home_dir"] + "/")
assert contract["replacement_strategy"] == "omit"
assert contract["replacement"] is None

claude = Path(contract["claude"]).read_text()
execution = next(line.strip() for line in claude.splitlines() if "exec " in line and "profile-router" in line)
assert shlex.split(execution)[2:4] == [contract["package"] + "/bin/savior", "launch"]
secondary = Path(contract["secondary"]).read_text()
assert "export DEVELOPER_PROFILE=" not in secondary
assert "profile-router --show-profile" in secondary
rejected = subprocess.run(
    [contract["secondary"]], cwd=Path.home(),
    env={**os.environ, "DEVELOPER_PROFILE": "work"},
    stderr=subprocess.PIPE, text=True, timeout=5,
)
assert rejected.returncode == 1 and "requires a work directory" in rejected.stderr
assert 'claude-secondary"' in secondary
assert f'exec "{contract["claude"]}" "$@"' in secondary

launcher = Path(contract["package"], "bin/savior").read_text()
if contract["system"].endswith("darwin"):
    assert "export RUSTFLAGS=" not in launcher
    refresh_execution = next(line.strip() for line in launcher.splitlines()
                             if "exec " in line and "/bin/savior-refresh" in line)
    refresh = Path(shlex.split(refresh_execution)[1]).read_text()
    assert "export RUSTFLAGS=" in refresh and "libiconv" in refresh
else:
    assert "export LD_LIBRARY_PATH=" in launcher
print("savior: module, activation, and routed wrapper contracts passed")
