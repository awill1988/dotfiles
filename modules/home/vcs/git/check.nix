{ pkgs }:
let
  module = import ./default.nix {
    inherit pkgs;
    inherit (pkgs) lib;
    config = {
      modules.vcs.git.enable = true;
      xdg.configHome = "/tmp/xdg-config";
      developer.defaultProfile = "personal";
      developer.resolvedProfiles = { };
    };
  };
  content = module.config.content;
  hook = content.xdg.configFile."git/hooks/pre-push".source;
  postRewriteHook = content.xdg.configFile."git/hooks/post-rewrite".source;
  gitAicommit =
    pkgs.lib.findSingle (p: (p.pname or p.name or "") == "git-aicommit")
      (throw "git-aicommit missing from home.packages")
      (throw "duplicate git-aicommit in home.packages")
      content.home.packages;
  gitShamend =
    pkgs.lib.findSingle (p: (p.pname or p.name or "") == "git-shamend")
      (throw "git-shamend missing from home.packages")
      (throw "duplicate git-shamend in home.packages")
      content.home.packages;
in
assert content.programs.git.settings.alias.aicommit == "!git-aicommit";
assert content.programs.git.settings.alias.shamend == "!git-shamend";
assert !(content.programs.git.settings.alias ? ccommit);
assert !(content.programs.git.settings.alias ? arro-prs);
assert !((content.home.shellAliases or { }) ? aicommit);
pkgs.runCommand "git-signing-contracts"
  {
    nativeBuildInputs = [
      pkgs.python3
      pkgs.git
      pkgs.openssh
    ];
    PRE_PUSH_HOOK = hook;
    POST_REWRITE_HOOK = postRewriteHook;
    GIT_AICOMMIT = "${gitAicommit}/bin/git-aicommit";
    GIT_SHAMEND = "${gitShamend}/bin/git-shamend";
  }
  ''
    python3 ${./test_pre_push.py}
    python3 ${./test_aicommit.py}
    touch "$out"
  ''
