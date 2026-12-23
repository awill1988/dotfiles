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
      };
      agents.code = "claude-secondary";
      agents.codex.enable = false;
      agents.continuousLoop.allowedModels = [ "claude-secondary" ];
      agents.claude = {
        configDir = "~/.config/claude-secondary";
        enableOrganizationalMcp = true;
        excludeMcpServers = [ "blender" ];
        mcpServers = {
          atlassian = {
            type = "http";
            url = "https://mcp.atlassian.com/v2/mcp";
          };
          linear = {
            type = "http";
            url = "https://mcp.linear.app/mcp";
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
            type = "http";
            url = "https://mcp.posthog.com/mcp";
          };
          sentry = {
            type = "http";
            url = "https://mcp.sentry.dev/mcp";
          };
          # official customer.io server (us region, streamable http). per-user
          # oauth only: an account admin enables mcp under workspace settings,
          # then /mcp in claude authenticates with your own customer.io login.
          customerio = {
            type = "http";
            url = "https://mcp.customer.io/mcp";
          };
          grafana = {
            command = "ava-mcp";
            args = [
              "exec"
              "--perimeter"
              "https://staff.arrofinance.io"
              "--probe-path"
              "/ops/grafana/api/health"
              "--firefox-profile"
              "arrofinance.com"
              "--cookie-env"
              "GRAFANA_EXTRA_HEADERS"
              "--cookie-format"
              "json-header"
              "--unset-env"
              "GRAFANA_SERVICE_ACCOUNT_TOKEN"
              "--unset-env"
              "GRAFANA_API_KEY"
              "--unset-env"
              "GRAFANA_USERNAME"
              "--unset-env"
              "GRAFANA_PASSWORD"
              "--"
              "uvx"
              "mcp-grafana@2.2.0"
              "-disable-write"
              "-disable-admin"
              "-disable-provisioning"
              "-disable-annotations"
              "-disable-incident"
              "-disable-oncall"
              "-disable-asserts"
              "-disable-assistant"
              "-disable-agento11y"
              "-disable-api"
              "-disable-config"
              "-disable-plugin"
              "-disable-snapshot"
              "-disable-rendering"
              "-disable-examples"
              "-disable-cloudwatch"
              "-disable-cloudlogging"
              "-disable-elasticsearch"
              "-disable-graphite"
              "-disable-influxdb"
              "-disable-quickwit"
              "-disable-pyroscope"
              "-disable-sql"
            ];
            env = {
              GRAFANA_URL = "https://staff.arrofinance.io/ops/grafana";
              GRAFANA_USAGE_STATS = "disabled";
              DO_NOT_TRACK = "1";
            };
          };
          langfuse-staging = {
            type = "http";
            url = "https://staff.arrofinance.io/ops/langfuse/api/public/mcp?project=staging";
            headersHelper = "ava-mcp headers --perimeter https://staff.arrofinance.io --probe-path /ops/langfuse/api/public/health --firefox-profile arrofinance.com --basic-file ~/.config/arro-observability/langfuse-staging.basic";
          };
          langfuse-production = {
            type = "http";
            url = "https://staff.arrofinance.io/ops/langfuse/api/public/mcp?project=production";
            headersHelper = "ava-mcp headers --perimeter https://staff.arrofinance.io --probe-path /ops/langfuse/api/public/health --firefox-profile arrofinance.com --basic-file ~/.config/arro-observability/langfuse-production.basic";
          };
          temporal = {
            command = "temporal-mcp-ssm";
            env = {
              AWS_PROFILE = "arro-observability";
              AWS_REGION = "us-west-2";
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
        mcp.extraAllow = [
          "atlassian/*"
          "aws-docs/*"
          "figma/*"
          "google-docs/*"
          "grafana/*"
          "langfuse-production/*"
          "langfuse-staging/*"
          "linear/*"
          "postgres/*"
          "posthog/*"
          "sentry/*"
          "snowflake/*"
          "temporal/*"
          "vanta/*"
        ];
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
