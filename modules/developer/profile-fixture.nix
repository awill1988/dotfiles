{
  config,
  lib,
  pkgs,
  ...
}:
{
  # Exercise the real routing module without depending on workstation identities.
  developer = {
    hostName = lib.mkForce "profile-test";
    defaultProfile = lib.mkForce "personal";
    unavailableRoots = lib.mkForce [ ];
    hosts = lib.mkForce {
      profile-test = {
        inherit (config.home) username homeDirectory;
        system = pkgs.stdenv.hostPlatform.system;
        primaryProfile = "personal";
        availableProfiles = [
          "personal"
          "work"
          "yourmoodai"
        ];
      };
    };
    baseline = lib.mkForce {
      identity = {
        fullName = "Test Owner";
        email = "owner@example.org";
      };
      aws = {
        profile = "personal";
        region = "us-east-1";
        configFile = "~/.config/aws/config";
      };
      agents.code = "agy";
    };
    profiles = lib.mkForce {
      personal.pathPrefixes = [ "~/projects/awill1988" ];
      work = {
        identity.email = "adam@work.example";
        pathPrefixes = [ "~/projects/work" ];
        env.WORK_SERVICE_URL = "https://service.example.org";
        sessionEnv.WORK_REPOS_PATH = "$HOME/projects/work";
        aws = {
          profile = "work-staging";
          region = "us-west-2";
          configFile = "~/projects/work/.aws/config";
        };
        agents = {
          code = "claude-secondary";
          codex.enable = false;
          claude.configDir = "~/.config/claude-secondary";
          permissions = {
            commands.allowedEnvPrefixes.aws = [ "AWS_PROFILE=work-staging" ];
            filesystem.additionalDirectories = [ "~/.config/work" ];
          };
        };
      };
      yourmoodai = {
        identity.email = "founder@yourmood.ai";
        pathPrefixes = [ "~/projects/yourmood.ai" ];
        aws.profile = "business-production";
        agents = {
          code = "codex";
          codex.configDir = "~/.config/codex-secondary";
        };
      };
    };
    folderOverrides = lib.mkForce {
      "~/projects/work/security-audit" = {
        inherits = "work";
        aws.profile = "work-audit-role";
        env.SECURITY_AUDIT_ACTIVE = "1";
      };
      "~/.local/share/linkedin-profile-manager/career/sources/personal" = {
        inherits = "personal";
        drive.account = "owner@example.org";
      };
    };
  };
}
