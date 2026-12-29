{
  config,
  lib,
  pkgs,
  ...
}:
with lib;
let
  permsLib = import ./permissions.nix { inherit lib; };
  mcp_oauth_type = types.submodule {
    options = {
      clientId = mkOption {
        type = types.nullOr types.str;
        default = null;
        description = "OAuth client ID for HTTP or SSE MCP servers";
      };
      callbackPort = mkOption {
        type = types.nullOr types.port;
        default = null;
        description = "Fixed OAuth callback port for pre-registered redirect URIs";
      };
      authServerMetadataUrl = mkOption {
        type = types.nullOr types.str;
        default = null;
        description = "Override OAuth authorization server metadata HTTPS URL";
      };
      scopes = mkOption {
        type = types.nullOr types.str;
        default = null;
        description = "Space-delimited OAuth scopes";
      };
    };
  };

  mcp_server_type = types.submodule {
    options = {
      type = mkOption {
        type = types.nullOr (
          types.enum [
            "stdio"
            "http"
            "sse"
          ]
        );
        default = null;
        description = "MCP transport type (stdio, http, or sse)";
      };
      command = mkOption {
        type = types.nullOr types.str;
        default = null;
        description = "Command to run a stdio MCP server";
      };
      args = mkOption {
        type = types.listOf types.str;
        default = [ ];
        description = "Arguments for the stdio MCP server command";
      };
      env = mkOption {
        type = types.attrsOf types.str;
        default = { };
        description = "Environment variables for the stdio MCP server";
      };
      url = mkOption {
        type = types.nullOr types.str;
        default = null;
        description = "Endpoint URL for an HTTP or SSE MCP server";
      };
      headers = mkOption {
        type = types.attrsOf types.str;
        default = { };
        description = "HTTP headers for an HTTP or SSE MCP server";
      };
      headersHelper = mkOption {
        type = types.nullOr types.str;
        default = null;
        description = "Shell command that emits dynamic JSON HTTP headers for an HTTP or SSE MCP server";
      };
      oauth = mkOption {
        type = types.nullOr mcp_oauth_type;
        default = null;
        description = "Optional OAuth settings for an HTTP or SSE MCP server";
      };
      disabledTools = mkOption {
        type = types.listOf types.str;
        default = [ ];
        description = "List of tool names to disable for this MCP server";
      };
    };
  };

  profile_options = {
    identity = {
      fullName = mkOption {
        type = types.nullOr types.str;
        default = null;
        description = "Full name for git/vcs commits";
      };
      email = mkOption {
        type = types.nullOr types.str;
        default = null;
        description = "Primary email address for git/vcs commits";
      };
      github = mkOption {
        type = types.nullOr types.str;
        default = null;
        description = "GitHub handle";
      };
      signingKey = mkOption {
        type = types.nullOr types.str;
        default = null;
        description = "GPG/SSH signing key fingerprint or file path";
      };
      signingFormat = mkOption {
        type = types.nullOr (
          types.enum [
            "openpgp"
            "ssh"
          ]
        );
        default = null;
        description = "Commit signing format";
      };
    };

    aws = {
      profile = mkOption {
        type = types.nullOr types.str;
        default = null;
        description = "AWS profile name";
      };
      region = mkOption {
        type = types.nullOr types.str;
        default = null;
        description = "Default AWS region";
      };
      roleArn = mkOption {
        type = types.nullOr types.str;
        default = null;
        description = "AWS IAM Role ARN";
      };
      configFile = mkOption {
        type = types.nullOr types.str;
        default = null;
        description = "Path to AWS config file (sets AWS_CONFIG_FILE when this profile is active)";
      };
      configSource = mkOption {
        type = types.nullOr types.str;
        default = null;
        description = ''
          Private file outside this repository that configFile links to. Keeps
          organizational account details out of the published configuration
          while Home Manager still owns the link at configFile.
        '';
      };
    };

    drive = {
      account = mkOption {
        type = types.nullOr types.str;
        default = null;
        description = "Google Drive email for this profile (defaults to identity.email when null)";
      };
    };

    git = {
      extraConfig = mkOption {
        type = types.attrs;
        default = { };
        description = "Custom gitconfig keys/sections";
      };
    };

    env = mkOption {
      type = types.attrsOf types.str;
      default = { };
      description = "Environment variables";
    };

    sessionEnv = mkOption {
      type = types.attrsOf types.str;
      default = { };
      description = "Shell variables exported while this profile is active";
    };

    agents = {
      code = mkOption {
        type = types.nullOr types.str;
        default = null;
        description = "Agent CLI program launched when 'code' is activated (e.g. agy, claude, codex)";
      };
      continuousLoop = {
        enable = mkOption {
          type = types.nullOr types.bool;
          default = null;
          description = "Enable continuous agent loop for this profile";
        };
        allowedModels = mkOption {
          type = types.nullOr (types.listOf types.str);
          default = null;
          description = "Models permitted for continuous agent loops in this profile";
        };
      };

      claude = {
        enable = mkOption {
          type = types.nullOr types.bool;
          default = null;
          description = "Enable Claude configuration";
        };
        configDir = mkOption {
          type = types.nullOr types.str;
          default = null;
          description = "Explicit custom config directory path for Claude (e.g. ~/.config/claude-secondary)";
        };
        mcpServers = mkOption {
          type = types.attrsOf mcp_server_type;
          default = { };
          description = "Profile-specific MCP servers";
        };
        excludeMcpServers = mkOption {
          type = types.listOf types.str;
          default = [ ];
          description = "Global MCP servers to exclude";
        };
        effortLevel = mkOption {
          type = types.nullOr types.str;
          default = null;
          description = "Claude effort level";
        };
        enableOrganizationalMcp = mkOption {
          type = types.nullOr types.bool;
          default = null;
          description = "Enable Claude.ai organizational MCP servers";
        };
        disableAutoMode = mkOption {
          type = types.nullOr types.bool;
          default = null;
          description = "Completely disable auto-mode in Claude Code CLI";
        };
      };
      codex = {
        enable = mkOption {
          type = types.nullOr types.bool;
          default = null;
          description = "Enable Codex configuration";
        };
        configDir = mkOption {
          type = types.nullOr types.str;
          default = null;
          description = "Explicit custom config directory path for Codex (e.g. ~/.config/codex-secondary)";
        };
        config = mkOption {
          type = types.attrs;
          default = { };
          description = "Codex settings";
        };
      };
      agy = {
        enable = mkOption {
          type = types.nullOr types.bool;
          default = null;
          description = "Enable AGY configuration";
        };
        configDir = mkOption {
          type = types.nullOr types.str;
          default = null;
          description = "Explicit custom config directory path for AGY";
        };
        settings = mkOption {
          type = types.attrs;
          default = { };
          description = "AGY orchestrator settings";
        };
      };
      opencode = {
        enable = mkOption {
          type = types.nullOr types.bool;
          default = null;
          description = "Enable OpenCode configuration";
        };
        configDir = mkOption {
          type = types.nullOr types.str;
          default = null;
          description = "Explicit custom config directory path for OpenCode";
        };
        provider = mkOption {
          type = types.nullOr types.str;
          default = null;
          description = "LLM provider identifier (e.g. anthropic, local, openai)";
        };
        localEndpoint = mkOption {
          type = types.nullOr types.str;
          default = null;
          description = "Local OpenAI-compatible API endpoint for offline execution";
        };
        model = mkOption {
          type = types.nullOr types.str;
          default = null;
          description = "Default model identifier";
        };
        apiKeyEnvVar = mkOption {
          type = types.nullOr types.str;
          default = null;
          description = "Environment variable name containing API key for provider auth";
        };
        config = mkOption {
          type = types.attrs;
          default = { };
          description = "OpenCode settings";
        };
      };

      permissions = {
        commands = {
          allow = mkOption {
            type = types.nullOr (types.listOf types.str);
            default = null;
            description = "Replacement shell command allowlist (null inherits parent/defaultPermissions)";
          };
          ask = mkOption {
            type = types.nullOr (types.listOf types.str);
            default = null;
            description = "Replacement shell command ask list (null inherits parent/defaultPermissions)";
          };
          deny = mkOption {
            type = types.nullOr (types.listOf types.str);
            default = null;
            description = "Replacement shell command deny list (null inherits parent/defaultPermissions)";
          };
          extraAllow = mkOption {
            type = types.listOf types.str;
            default = [ ];
            description = "Additional allowed shell command patterns merged additively across inherited profiles";
          };
          extraAsk = mkOption {
            type = types.listOf types.str;
            default = [ ];
            description = "Additional ask-tier shell command patterns merged additively across inherited profiles";
          };
          extraDeny = mkOption {
            type = types.listOf types.str;
            default = [ ];
            description = "Additional denied shell command patterns merged additively across inherited profiles";
          };
          allowedEnvPrefixes = mkOption {
            type = types.attrsOf (types.listOf types.str);
            default = { };
            description = "Per-binary exact VAR=VALUE inline environment prefixes permitted in Claude Bash allow rules";
          };
        };
        mcp = {
          allow = mkOption {
            type = types.nullOr (types.listOf types.str);
            default = null;
            description = "Replacement MCP tool allowlist (null inherits parent/defaultPermissions)";
          };
          deny = mkOption {
            type = types.nullOr (types.listOf types.str);
            default = null;
            description = "Replacement MCP tool deny list (null inherits parent/defaultPermissions)";
          };
          extraAllow = mkOption {
            type = types.listOf types.str;
            default = [ ];
            description = "Additional allowed MCP tools (<server>/<tool> or <server>/*) merged additively";
          };
          extraDeny = mkOption {
            type = types.listOf types.str;
            default = [ ];
            description = "Additional denied MCP tools (<server>/<tool> or <server>/*) merged additively";
          };
        };
        filesystem = {
          allowRead = mkOption {
            type = types.nullOr (types.listOf types.str);
            default = null;
            description = "Replacement allowed filesystem read paths (null inherits parent/defaultPermissions)";
          };
          allowWrite = mkOption {
            type = types.nullOr (types.listOf types.str);
            default = null;
            description = "Replacement allowed filesystem write paths (null inherits parent/defaultPermissions)";
          };
          sensitive = mkOption {
            type = types.nullOr (types.listOf types.str);
            default = null;
            description = "Replacement sensitive filesystem paths (null inherits parent/defaultPermissions)";
          };
          additionalDirectories = mkOption {
            type = types.listOf types.str;
            default = [ ];
            description = "Additional directories granted to Claude Code across this profile";
          };
        };
      };
    };
  };

  profile_submodule = types.submodule (
    { name, ... }:
    {
      options = profile_options // {
        name = mkOption {
          type = types.str;
          default = name;
          description = "Profile identifier";
        };
        inherits = mkOption {
          type = types.nullOr types.str;
          default = null;
          description = "Parent profile name to extend (defaults to baseline)";
        };
        pathPrefixes = mkOption {
          type = types.listOf types.str;
          default = [ ];
          description = "Directory path prefixes that trigger this profile";
        };
      };
    }
  );

  host_submodule = types.submodule (
    { name, ... }:
    {
      options = {
        hostName = mkOption {
          type = types.str;
          default = name;
        };
        username = mkOption {
          type = types.str;
          description = "OS username on this machine (e.g. adam or adam.williams)";
        };
        system = mkOption {
          type = types.str;
          description = "Nix system string (e.g. aarch64-darwin or x86_64-linux)";
        };
        homeDirectory = mkOption {
          type = types.str;
          description = "Home directory path";
        };
        availableProfiles = mkOption {
          type = types.listOf types.str;
          default = [ ];
          description = "Developer identities installed on this host.";
        };
        primaryProfile = mkOption {
          type = types.str;
          default = "personal";
          description = "Default fallback profile for this machine";
        };
        profileOverrides = mkOption {
          type = types.attrsOf (
            types.submodule (
              { ... }:
              {
                options = profile_options;
              }
            )
          );
          default = { };
          description = "Machine-level profile overrides";
        };
      };
    }
  );

  folder_override_submodule = types.submodule (
    { name, ... }:
    {
      options = profile_options // {
        path = mkOption {
          type = types.str;
          default = name;
          description = "Directory path for this folder override";
        };
        inherits = mkOption {
          type = types.nullOr types.str;
          default = null;
          description = "Parent profile name to extend";
        };
      };
    }
  );
in
{
  options.developer = {
    unavailableRoots = mkOption {
      type = types.listOf types.str;
      default = [ ];
      description = "Project roots reserved for identities excluded from this machine.";
    };
    defaultProfile = mkOption {
      type = types.str;
      default = config.developer.hosts.${config.developer.hostName}.primaryProfile or "personal";
      description = "Fallback selected by the active host.";
    };
    profileRouter = mkOption {
      type = types.nullOr types.package;
      default = null;
      description = "Constructed profile-router package derivation.";
    };

    hostName = mkOption {
      type = types.str;
      default = "macbook-arm";
      description = "Active machine host identifier.";
    };

    baseline = mkOption {
      type = types.submodule (
        { ... }:
        {
          options = profile_options;
        }
      );
      default = { };
      description = "Global baseline defaults inherited by all profiles.";
    };

    hosts = mkOption {
      type = types.attrsOf host_submodule;
      default = { };
      description = "Machine definitions matrix.";
    };

    profiles = mkOption {
      type = types.attrsOf profile_submodule;
      default = { };
      description = "Developer profiles matrix.";
    };

    folderOverrides = mkOption {
      type = types.attrsOf folder_override_submodule;
      default = { };
      description = "Per-folder overrides extending profiles or baseline.";
    };

    resolvedBaseline = mkOption {
      type = types.nullOr types.anything;
      default = null;
      description = "Fully resolved baseline configuration with concrete defaults and permissions.";
    };

    resolvedProfiles = mkOption {
      type = types.attrsOf types.anything;
      default = { };
      description = "Fully resolved profile matrix after applying inheritance and host overrides.";
    };

    claudeUserConfigs = mkOption {
      type = types.attrsOf types.path;
      default = { };
      description = "Generated Claude user MCP config JSON files keyed by profile name.";
    };
  };
}
