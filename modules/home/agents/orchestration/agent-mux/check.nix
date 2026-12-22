{ pkgs }:
pkgs.runCommand "agent-mux-contracts"
  {
    nativeBuildInputs = [
      pkgs.bash
      pkgs.coreutils
      pkgs.gnused
      pkgs.python3
      pkgs.tmux
    ];
  }
  ''
    python3 ${./.}/test_agent_mux.py -v
    touch "$out"
  ''
