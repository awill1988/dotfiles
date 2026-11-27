{ lib }:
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
    };

    "wsl-debian-personal" = {
      username = "adam";
      system = "x86_64-linux";
      homeDirectory = "/home/adam";
      primaryProfile = "personal";
    };
  };

  # Layer 2: Developer Profiles Matrix
  profiles = {
    personal = {
      isPrimary = true;
      pathPrefixes = [
        "~/projects/personal"
        "~/projects/awill1988"
      ];
    };

    work = {
      identity.email = "adam@arrofinance.com";
      pathPrefixes = [ "~/projects/arro" ];
      # read by the arro claude plugin; $HOME rather than ~ so it expands on every shell
      sessionEnv = {
        ARRO_ENGINEERING_PATH = "$HOME/projects/arro/arro-engineering";
        ARRO_REPOS_PATH = "$HOME/projects/arro";
      };
      aws = {
        profile = "arro-staging";
        region = "us-west-2";
      };
      agents.code = "claude";
      agents.codex.enable = false;
      agents.continuousLoop.allowedModels = [ "claude-secondary" ];
      agents.claude = {
        configDir = "~/.config/claude-secondary";
        enableOrganizationalMcp = true;
        excludeMcpServers = [ "blender" ];
        mcpServers = {
          atlassian = {
            command = "mcp-remote-wrapper";
            args = [
              "https://mcp.atlassian.com/v2/mcp"
              "43012"
            ];
          };
          linear = {
            command = "mcp-remote-wrapper";
            args = [
              "https://mcp.linear.app/mcp"
              "43013"
            ];
          };
          vanta = {
            command = "npx";
            args = [
              "-y"
              "@vantasdk/vanta-mcp-server"
            ];
            env = {
              VANTA_ENV_FILE = "\${VANTA_ENV_FILE}";
            };
          };
          figma = {
            command = "npx";
            args = [
              "-y"
              "figma-developer-mcp@latest"
              "--stdio"
            ];
            env = {
              FIGMA_API_KEY = "\${FIGMA_API_KEY}";
            };
          };
          google-docs = {
            command = "npx";
            args = [
              "-y"
              "google-docs-mcp"
            ];
            env = {
              GOOGLE_CLIENT_ID = "\${GOOGLE_CLIENT_ID}";
              GOOGLE_CLIENT_SECRET = "\${GOOGLE_CLIENT_SECRET}";
            };
          };
          posthog = {
            command = "mcp-remote-wrapper";
            args = [
              "https://mcp.posthog.com/mcp"
              "43014"
            ];
          };
          sentry = {
            command = "mcp-remote-wrapper";
            args = [
              "https://mcp.sentry.dev/mcp"
              "43015"
            ];
          };
          # official customer.io server (us region, streamable http). per-user
          # oauth only: an account admin enables mcp under workspace settings,
          # then /mcp in claude authenticates with your own customer.io login.
          customerio = {
            command = "mcp-remote-wrapper";
            args = [
              "https://mcp.customer.io/mcp"
              "43016"
            ];
          };
          grafana = {
            command = "uvx";
            args = [ "mcp-grafana" ];
            env = {
              GRAFANA_URL = "https://grafana.monitoring.arrofinance.io";
              GRAFANA_SERVICE_ACCOUNT_TOKEN = "\${GRAFANA_SERVICE_ACCOUNT_TOKEN}";
            };
          };
          snowflake = {
            command = "uvx";
            args = [
              "snowflake-labs-mcp"
              "--service-config-file"
              "~/.config/mcp/snowflake-mcp-config.yaml"
            ];
            env = {
              SNOWFLAKE_ACCOUNT = "\${SNOWFLAKE_ACCOUNT}";
              SNOWFLAKE_USER = "\${SNOWFLAKE_USER}";
              SNOWFLAKE_PASSWORD = "\${SNOWFLAKE_PASSWORD}";
              SNOWFLAKE_WAREHOUSE = "\${SNOWFLAKE_WAREHOUSE}";
              SNOWFLAKE_ROLE = "\${SNOWFLAKE_ROLE}";
            };
          };
          postgres = {
            command = "contextforge-postgres-mcp";
            env = {
              AWS_PROFILE = "arro-production";
              AWS_REGION = "us-west-2";
            };
          };
        };
      };
      agents.opencode = {
        configDir = "~/.config/opencode-work";
        provider = "anthropic";
        model = "anthropic/claude-3-7-sonnet";
        apiKeyEnvVar = "WORK_ANTHROPIC_API_KEY";
      };
    };

    yourmoodai = {
      identity.email = "founder@yourmood.ai";
      pathPrefixes = [
        "~/projects/yourmood.ai"
        "~/projects/yourmood-ai"
        "~/projects/yourmood"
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
