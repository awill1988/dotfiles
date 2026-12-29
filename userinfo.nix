{ lib }:
let
  workAwsProfiles = [
    "arro-staging"
    "arro-production"
    "arro-observability"
    "arro-audit-role"
  ];
  workAwsEnvPrefixes =
    (map (p: "AWS_PROFILE=${p}") workAwsProfiles)
    ++ [
      "AWS_REGION=us-west-2"
      "AWS_REGION=us-east-1"
    ]
    ++ (map (p: "AWS_PROFILE=${p} AWS_REGION=us-west-2") workAwsProfiles);
in
{
  # Layer 1: Global Baseline Defaults
  baseline = {
    identity = {
      fullName = "Adam Williams";
      github = "awill1988";
      signingKey = "4A0DB07DEDB705FBA45F557B7A0F7A351FABE619";
      signingFormat = "ssh";
      email = "adam@williams.engineer";
    };
    aws = {
      region = "us-east-1";
      profile = "personal";
      configFile = "~/.config/aws/config";
    };
    agents.code = "agy";
    agents.claude.mcpServers = {
      contextforge = {
        command = "mcpgw-wrapper";
      };
    };
  };

  # Layer 3: Machine / Host Definitions
  hosts = {
    "macbook-personal" = {
      username = "adam";
      system = "aarch64-darwin";
      homeDirectory = "/Users/adam";
      primaryProfile = "personal";
      availableProfiles = [
        "personal"
        "work"
        "yourmoodai"
      ];
    };

    "macbook-work" = {
      username = "adam";
      system = "aarch64-darwin";
      homeDirectory = "/Users/adam";
      primaryProfile = "work";
      availableProfiles = [ "work" ];
    };

    "wsl-debian-personal" = {
      username = "adam";
      system = "x86_64-linux";
      homeDirectory = "/home/adam";
      primaryProfile = "personal";
      availableProfiles = [
        "personal"
        "work"
        "yourmoodai"
      ];
    };
  };

  # Layer 2: Developer Profiles Matrix
  profiles = {
    personal = {
      pathPrefixes = [
        "~/projects/personal"
        "~/projects/awill1988"
      ];
    };

    work = {
      identity.email = "adam@arrofinance.com";
      pathPrefixes = [ "~/projects/arro" ];
      env = {
        AVA_MCP_PERIMETER = "https://staff.arrofinance.io";
        AVA_MCP_PROBE_PATH = "/ops/grafana/api/health";
        AVA_MCP_FIREFOX_PROFILE = "arrofinance.com";
      };
      # read by the arro claude plugin; $HOME rather than ~ so it expands on every shell
      sessionEnv = {
        ARRO_ENGINEERING_PATH = "$HOME/projects/arro/arro-engineering";
        ARRO_REPOS_PATH = "$HOME/projects/arro";
      };
      aws = {
        profile = "arro-staging";
        region = "us-west-2";
        configFile = "~/projects/arro/.aws/config";
        # Organizational account ids stay out of this public repository.
        configSource = "~/.config/arro/aws/config";
      };
      agents.code = "claude-secondary";
      agents.codex.enable = false;
      agents.continuousLoop.allowedModels = [ "claude-secondary" ];
      agents.claude = {
        configDir = "~/.config/claude-secondary";
        enableOrganizationalMcp = true;
        # The work host does not inherit the baseline, so restate the gateway.
        mcpServers.contextforge = {
          command = "mcpgw-wrapper";
        };
        excludeMcpServers = [ "blender" ];
      };
      agents.opencode = {
        configDir = "~/.config/opencode-work";
        provider = "anthropic";
        model = "anthropic/claude-3-7-sonnet";
        apiKeyEnvVar = "WORK_ANTHROPIC_API_KEY";
      };
      agents.permissions = {
        filesystem.additionalDirectories = [ "~/.config/arro" ];
        commands.allowedEnvPrefixes = lib.genAttrs [
          "aws"
          "aws-vault"
          "pytest"
          "snow"
          "steampipe"
          "terraform"
          "tofu"
          "trivy"
          "uv"
        ] (_: workAwsEnvPrefixes);
      };
    };

    yourmoodai = {
      identity.email = "founder@yourmood.ai";
      pathPrefixes = [
        "~/projects/yourmood.ai"
      ];
      aws = {
        profile = "yourmood-prod";
        region = "us-east-1";
      };
      agents.code = "codex";
      agents.codex = {
        configDir = "~/.config/codex-secondary";
      };
      agents.opencode = {
        configDir = "~/.config/opencode-yourmoodai";
        provider = "anthropic";
        model = "anthropic/claude-3-5-haiku";
      };
    };
  };

  # Layer 4: Per-Folder Overrides
  folderOverrides = {
    "~/.local/share/linkedin-profile-manager/career/sources/personal" = {
      inherits = "personal";
      drive.account = "adamwt88@gmail.com";
    };
    "~/.local/share/linkedin-profile-manager/career/sources/professional" = {
      inherits = "personal";
      drive.account = "adam@williams.engineer";
    };
    "~/projects/arro/security-audit" = {
      inherits = "work";
      aws.profile = "arro-audit-role";
      env = {
        SECURITY_AUDIT_ACTIVE = "1";
      };
    };
  };
}
