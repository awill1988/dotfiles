# Declarative upgrade metadata and tagging registry for Home Manager modules.
# Modules register entries under `upgrade.targets.<id>` (often inheriting
# package-level provenance from `<pkg>.passthru.upgrade`) so external upgrade
# workflows can resolve any target by ID, package name, or specialized tag.
{ lib, ... }:
let
  inherit (lib) mkOption types;

  ecosystem_type = types.enum [
    "github"
    "pypi"
    "npm"
    "manifest"
    "local"
  ];

  update_strategy_type = types.enum [
    "nix-overlay-github"
    "nix-overlay-npm"
    "uv2nix-pyproject"
    "flake-input"
    "nixpkgs"
    "local-stub"
  ];

  probe_kind_type = types.enum [
    "binary-surface"
    "python-pydantic-settings"
    "cli-help"
    "service-health"
    "none"
  ];

  release_channel_type = types.enum [
    "stable_only"
  ];

  telemetry_policy_type = types.enum [
    "lockdown"
    "preserve"
  ];

  dev_mode_policy_type = types.enum [
    "safe_auto_enable"
    "report_only"
    "disabled"
  ];

  mutable_config_policy_type = types.enum [
    "prune_stale"
    "managed_readonly"
  ];

  upstream_package_submodule = types.submodule {
    options = {
      name = mkOption {
        type = types.str;
        description = "Package name in its upstream ecosystem (e.g. PyPI or npm distribution name).";
      };
      ecosystem = mkOption {
        type = ecosystem_type;
        default = "pypi";
        description = "Upstream package registry ecosystem.";
      };
      pinned_version = mkOption {
        type = types.nullOr types.str;
        default = null;
        description = "Currently pinned version literal.";
      };
      repo = mkOption {
        type = types.nullOr types.str;
        default = null;
        description = "Optional GitHub owner/repo hosting release notes and changelogs.";
      };
      tag_prefix = mkOption {
        type = types.str;
        default = "v";
        description = "Release tag prefix in the upstream repository.";
      };
      changelog_paths = mkOption {
        type = types.listOf types.str;
        default = [ "CHANGELOG.md" ];
        description = "Candidate changelog paths relative to the upstream repository root.";
      };
    };
  };

  vendored_artifact_submodule = types.submodule {
    options = {
      local_path = mkOption {
        type = types.str;
        description = "Repository-relative path to the vendored file.";
      };
      upstream_path = mkOption {
        type = types.str;
        description = "Path inside the upstream repository to diff against on upgrades.";
      };
      notes = mkOption {
        type = types.str;
        default = "";
        description = "Rationale for local modifications preserved across upgrades.";
      };
    };
  };

  target_submodule = types.submodule {
    options = {
      display_name = mkOption {
        type = types.str;
        description = "Human-readable name of the managed target.";
      };

      purpose = mkOption {
        type = types.str;
        description = "Specialized purpose of the software (searchable by upgrade selectors).";
      };

      tags = mkOption {
        type = types.listOf types.str;
        default = [ ];
        description = "Classification tags matched by upgrade-<xyz> workflows (e.g. ai-agents, contextforge, mcp-servers).";
      };

      update_strategy = mkOption {
        type = update_strategy_type;
        description = "Declarative mechanism owning upgrades for this target.";
      };

      pinned_version = mkOption {
        type = types.nullOr types.str;
        default = null;
        description = "Primary pinned version literal when applicable.";
      };

      upstream = {
        ecosystem = mkOption {
          type = ecosystem_type;
          default = "github";
          description = "Primary upstream release source ecosystem.";
        };
        repo = mkOption {
          type = types.nullOr types.str;
          default = null;
          description = "GitHub owner/repo identifier.";
        };
        tag_prefix = mkOption {
          type = types.str;
          default = "v";
          description = "Release tag prefix (e.g. v, rust-v, or empty string).";
        };
        changelog_paths = mkOption {
          type = types.listOf types.str;
          default = [ "CHANGELOG.md" ];
          description = "Candidate changelog paths relative to the upstream repository root.";
        };
        packages = mkOption {
          type = types.listOf upstream_package_submodule;
          default = [ ];
          description = "Tracked upstream packages for multi-dependency targets (e.g. uv2nix pyproject).";
        };
      };

      declaration_paths = mkOption {
        type = types.listOf types.str;
        default = [ ];
        description = "Repository-relative paths declaring package pins, overlays, or module config.";
      };

      runtime_config_paths = mkOption {
        type = types.listOf types.str;
        default = [ ];
        description = "Active runtime config file paths (~/ or XDG-relative) audited during probes.";
      };

      vendored_artifacts = mkOption {
        type = types.listOf vendored_artifact_submodule;
        default = [ ];
        description = "Vendored upstream files to diff against the target release tag during upgrades.";
      };

      probe = {
        kind = mkOption {
          type = probe_kind_type;
          default = "none";
          description = "Runtime inspection strategy for config/deprecation/privacy probing.";
        };
        binaries = mkOption {
          type = types.listOf types.str;
          default = [ ];
          description = "Executable names traced and probed on PATH or ~/.local/bin.";
        };
        settings_module = mkOption {
          type = types.nullOr types.str;
          default = null;
          description = "Python module:Class path for Pydantic BaseSettings introspection.";
        };
        python_env_path = mkOption {
          type = types.nullOr types.str;
          default = null;
          description = "Path to the Nix-built Python environment providing settings_module.";
        };
        health_url = mkOption {
          type = types.nullOr types.str;
          default = null;
          description = "Optional local loopback health endpoint for service verification.";
        };
      };

      policy = {
        release_channel = mkOption {
          type = release_channel_type;
          default = "stable_only";
          description = "Release channel policy.";
        };
        telemetry = mkOption {
          type = telemetry_policy_type;
          default = "lockdown";
          description = "Telemetry and observability posture.";
        };
        dev_mode = mkOption {
          type = dev_mode_policy_type;
          default = "disabled";
          description = "Developer-mode discovery and enablement rubric.";
        };
        mutable_config = mkOption {
          type = mutable_config_policy_type;
          default = "managed_readonly";
          description = "Whether runtime configs are read-only links or mutable merged files requiring stale-key pruning.";
        };
      };

      verification = {
        flake_checks = mkOption {
          type = types.listOf types.str;
          default = [ ];
          description = "Named flake checks under checks.<system> validating this target.";
        };
        smoke_commands = mkOption {
          type = types.listOf types.str;
          default = [ ];
          description = "Post-activation shell verification commands.";
        };
      };
    };
  };
in
{
  options.upgrade.targets = mkOption {
    type = types.attrsOf target_submodule;
    default = { };
    description = "Declarative registry of upgradeable packages and Home Manager modules.";
  };
}
