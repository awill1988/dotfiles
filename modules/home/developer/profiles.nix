{
  config,
  lib,
  pkgs,
  specialArgs,
  ...
}:
with lib;
let
  permsLib = import ../../developer/permissions.nix { inherit lib; };
  cfg = config.developer;

  pickNonNull = lhs: rhs: if rhs != null then rhs else lhs;

  mergeEnvPrefixMaps =
    lhs: rhs:
    lib.zipAttrsWith (_: vals: lib.unique (lib.concatLists vals)) [
      lhs
      rhs
    ];

  # Seed root defaults once before layering baseline -> inherited profile -> profile -> hostOverride
  seedProfileDefaults = {
    identity = {
      fullName = null;
      email = null;
      github = null;
      signingKey = null;
      signingFormat = null;
    };
    aws = {
      profile = null;
      region = null;
      roleArn = null;
      configFile = null;
      configSource = null;
    };
    drive = {
      account = null;
    };
    git = {
      extraConfig = { };
    };
    env = { };
    sessionEnv = { };
    agents = {
      code = "agy";
      continuousLoop = {
        enable = true;
        allowedModels = [
          "claude"
          "codex"
          "agy"
        ];
      };
      claude = {
        enable = true;
        configDir = null;
        mcpServers = { };
        excludeMcpServers = [ ];
        effortLevel = "medium";
        enableOrganizationalMcp = false;
        disableAutoMode = true;
      };
      codex = {
        enable = true;
        configDir = null;
        config = { };
      };
      agy = {
        enable = true;
        configDir = null;
        settings = { };
      };
      opencode = {
        enable = true;
        configDir = null;
        provider = "local";
        localEndpoint = "http://localhost:11434/v1";
        model = "ollama/qwen2.5-coder:32b";
        apiKeyEnvVar = null;
        config = { };
      };
      permissions = {
        commands = {
          allow = permsLib.defaultPermissions.commands.allow;
          ask = permsLib.defaultPermissions.commands.ask;
          deny = permsLib.defaultPermissions.commands.deny;
          extraAllow = [ ];
          extraAsk = [ ];
          extraDeny = [ ];
          allowedEnvPrefixes = permsLib.defaultPermissions.commands.allowedEnvPrefixes;
        };
        mcp = {
          allow = permsLib.defaultPermissions.mcp.allow;
          deny = permsLib.defaultPermissions.mcp.deny;
          extraAllow = [ ];
          extraDeny = [ ];
        };
        filesystem = {
          allowRead = permsLib.defaultPermissions.filesystem.allowRead;
          allowWrite = permsLib.defaultPermissions.filesystem.allowWrite;
          sensitive = permsLib.defaultPermissions.filesystem.sensitive;
          additionalDirectories = permsLib.defaultPermissions.filesystem.additionalDirectories;
        };
      };
    };
  };

  mergePermissionsLayer =
    lhs: rhs:
    let
      lCmd = lhs.commands or { };
      rCmd = rhs.commands or { };
      lMcp = lhs.mcp or { };
      rMcp = rhs.mcp or { };
      lFs = lhs.filesystem or { };
      rFs = rhs.filesystem or { };
    in
    {
      commands = {
        allow = pickNonNull (lCmd.allow or null) (rCmd.allow or null);
        ask = pickNonNull (lCmd.ask or null) (rCmd.ask or null);
        deny = pickNonNull (lCmd.deny or null) (rCmd.deny or null);
        extraAllow = lib.unique ((lCmd.extraAllow or [ ]) ++ (rCmd.extraAllow or [ ]));
        extraAsk = lib.unique ((lCmd.extraAsk or [ ]) ++ (rCmd.extraAsk or [ ]));
        extraDeny = lib.unique ((lCmd.extraDeny or [ ]) ++ (rCmd.extraDeny or [ ]));
        allowedEnvPrefixes = mergeEnvPrefixMaps (lCmd.allowedEnvPrefixes or { }) (
          rCmd.allowedEnvPrefixes or { }
        );
      };
      mcp = {
        allow = pickNonNull (lMcp.allow or null) (rMcp.allow or null);
        deny = pickNonNull (lMcp.deny or null) (rMcp.deny or null);
        extraAllow = lib.unique ((lMcp.extraAllow or [ ]) ++ (rMcp.extraAllow or [ ]));
        extraDeny = lib.unique ((lMcp.extraDeny or [ ]) ++ (rMcp.extraDeny or [ ]));
      };
      filesystem = {
        allowRead = pickNonNull (lFs.allowRead or null) (rFs.allowRead or null);
        allowWrite = pickNonNull (lFs.allowWrite or null) (rFs.allowWrite or null);
        sensitive = pickNonNull (lFs.sensitive or null) (rFs.sensitive or null);
        additionalDirectories = lib.unique (
          (lFs.additionalDirectories or [ ]) ++ (rFs.additionalDirectories or [ ])
        );
      };
    };

  mergeProfileLayer =
    lhs: rhs:
    let
      lId = lhs.identity or { };
      rId = rhs.identity or { };
      lAws = lhs.aws or { };
      rAws = rhs.aws or { };
      lDrive = lhs.drive or { };
      rDrive = rhs.drive or { };
      lGit = lhs.git or { };
      rGit = rhs.git or { };
      lAg = lhs.agents or { };
      rAg = rhs.agents or { };
      lLoop = lAg.continuousLoop or { };
      rLoop = rAg.continuousLoop or { };
      lClaude = lAg.claude or { };
      rClaude = rAg.claude or { };
      lCodex = lAg.codex or { };
      rCodex = rAg.codex or { };
      lAgy = lAg.agy or { };
      rAgy = rAg.agy or { };
      lOc = lAg.opencode or { };
      rOc = rAg.opencode or { };
    in
    (lhs // rhs)
    // {
      identity = {
        fullName = pickNonNull (lId.fullName or null) (rId.fullName or null);
        email = pickNonNull (lId.email or null) (rId.email or null);
        github = pickNonNull (lId.github or null) (rId.github or null);
        signingKey = pickNonNull (lId.signingKey or null) (rId.signingKey or null);
        signingFormat = pickNonNull (lId.signingFormat or null) (rId.signingFormat or null);
      };
      aws = {
        profile = pickNonNull (lAws.profile or null) (rAws.profile or null);
        region = pickNonNull (lAws.region or null) (rAws.region or null);
        roleArn = pickNonNull (lAws.roleArn or null) (rAws.roleArn or null);
        configFile = pickNonNull (lAws.configFile or null) (rAws.configFile or null);
        configSource = pickNonNull (lAws.configSource or null) (rAws.configSource or null);
      };
      drive = {
        account = pickNonNull (lDrive.account or null) (rDrive.account or null);
      };
      git = {
        extraConfig = recursiveUpdate (lGit.extraConfig or { }) (rGit.extraConfig or { });
      };
      env = (lhs.env or { }) // (rhs.env or { });
      sessionEnv = (lhs.sessionEnv or { }) // (rhs.sessionEnv or { });
      agents = {
        code = pickNonNull (lAg.code or null) (rAg.code or null);
        continuousLoop = {
          enable = pickNonNull (lLoop.enable or null) (rLoop.enable or null);
          allowedModels = pickNonNull (lLoop.allowedModels or null) (rLoop.allowedModels or null);
        };
        claude = {
          enable = pickNonNull (lClaude.enable or null) (rClaude.enable or null);
          configDir = pickNonNull (lClaude.configDir or null) (rClaude.configDir or null);
          mcpServers = (lClaude.mcpServers or { }) // (rClaude.mcpServers or { });
          excludeMcpServers = lib.unique (
            (lClaude.excludeMcpServers or [ ]) ++ (rClaude.excludeMcpServers or [ ])
          );
          effortLevel = pickNonNull (lClaude.effortLevel or null) (rClaude.effortLevel or null);
          enableOrganizationalMcp = pickNonNull (lClaude.enableOrganizationalMcp or null) (
            rClaude.enableOrganizationalMcp or null
          );
          disableAutoMode = pickNonNull (lClaude.disableAutoMode or null) (rClaude.disableAutoMode or null);
        };
        codex = {
          enable = pickNonNull (lCodex.enable or null) (rCodex.enable or null);
          configDir = pickNonNull (lCodex.configDir or null) (rCodex.configDir or null);
          config = recursiveUpdate (lCodex.config or { }) (rCodex.config or { });
        };
        agy = {
          enable = pickNonNull (lAgy.enable or null) (rAgy.enable or null);
          configDir = pickNonNull (lAgy.configDir or null) (rAgy.configDir or null);
          settings = recursiveUpdate (lAgy.settings or { }) (rAgy.settings or { });
        };
        opencode = {
          enable = pickNonNull (lOc.enable or null) (rOc.enable or null);
          configDir = pickNonNull (lOc.configDir or null) (rOc.configDir or null);
          provider = pickNonNull (lOc.provider or null) (rOc.provider or null);
          localEndpoint = pickNonNull (lOc.localEndpoint or null) (rOc.localEndpoint or null);
          model = pickNonNull (lOc.model or null) (rOc.model or null);
          apiKeyEnvVar = pickNonNull (lOc.apiKeyEnvVar or null) (rOc.apiKeyEnvVar or null);
          config = recursiveUpdate (lOc.config or { }) (rOc.config or { });
        };
        permissions = mergePermissionsLayer (lAg.permissions or { }) (rAg.permissions or { });
      };
    };

  finalizeProfile =
    merged:
    merged
    // {
      agents = merged.agents // {
        permissions = permsLib.resolvePermissions merged.agents.permissions;
      };
    };

  baseline = mergeProfileLayer seedProfileDefaults cfg.baseline;
  resolvedBaseline = finalizeProfile baseline;
  profilesList = attrValues cfg.profiles;

  primaryProfile = cfg.profiles.${cfg.defaultProfile};
  workOnly = (specialArgs.profileInstallation or "full") == "work";

  # Recursive resolution helper merging seedDefaults -> baseline -> parent -> profile -> hostOverride
  resolveProfileRaw =
    p:
    let
      parent =
        if p.inherits != null && hasAttr p.inherits cfg.profiles then
          resolveProfileRaw cfg.profiles.${p.inherits}
        else
          baseline;
      mergedWithParent = mergeProfileLayer parent p;
      hostOverride = cfg.hosts.${cfg.hostName}.profileOverrides.${p.name} or { };
    in
    mergeProfileLayer mergedWithParent hostOverride;

  resolveProfile = p: finalizeProfile (resolveProfileRaw p);

  # List of fully resolved profiles
  resolvedProfiles = map resolveProfile profilesList;

  normalizePrefix = p: if p == "/" then "/" else lib.removeSuffix "/" p;
  prefixLen = p: builtins.stringLength (normalizePrefix p);

  # Longest-prefix-first ordering for deterministic directory routing
  sortedFolderOverridePaths = builtins.sort (
    a: b:
    let
      la = prefixLen a;
      lb = prefixLen b;
    in
    if la != lb then la > lb else a < b
  ) (attrNames cfg.folderOverrides);

  sortedProfilePathEntries =
    builtins.sort
      (
        a: b:
        let
          la = prefixLen a.prefix;
          lb = prefixLen b.prefix;
        in
        if la != lb then la > lb else a.prefix < b.prefix
      )
      (
        concatMap (
          p:
          map (prefix: {
            inherit prefix;
            profileName = p.name;
          }) p.pathPrefixes
        ) resolvedProfiles
      );

  serializeClaudeMcpServer =
    server:
    if server.url != null then
      let
        cleanOauth =
          if server.oauth == null then
            { }
          else
            filterAttrs (_: v: v != null) {
              inherit (server.oauth)
                clientId
                callbackPort
                authServerMetadataUrl
                scopes
                ;
            };
      in
      {
        type = if server.type != null then server.type else "http";
        inherit (server) url;
      }
      // optionalAttrs (server.headers != { }) {
        inherit (server) headers;
      }
      // optionalAttrs (server.headersHelper != null) {
        inherit (server) headersHelper;
      }
      // optionalAttrs (cleanOauth != { }) {
        oauth = cleanOauth;
      }
    else
      {
        inherit (server)
          command
          args
          env
          ;
      }
      // optionalAttrs (server.type != null) {
        inherit (server) type;
      };

  validateClaudeMcpServer =
    profileName: serverName: server:
    let
      hasCommand = server.command != null && server.command != "";
      hasUrl = server.url != null && server.url != "";
      validTransportChoice = hasCommand != hasUrl;
      validStdio =
        !hasCommand
        || (
          (server.type == null || server.type == "stdio")
          && server.headers == { }
          && server.headersHelper == null
          && server.oauth == null
        );
      validHttp =
        !hasUrl
        || (
          (server.type == null || server.type == "http" || server.type == "sse")
          && server.args == [ ]
          && server.env == { }
        );
    in
    {
      assertion = validTransportChoice && validStdio && validHttp;
      message = "developer.profiles.${profileName}.agents.claude.mcpServers.${serverName}: specify exclusively either `command` (stdio) or `url` (http/sse) with matching transport options.";
    };

  mkClaudeUserConfig =
    profile:
    let
      filteredMcpServers = lib.mapAttrs (_: serializeClaudeMcpServer) (
        lib.filterAttrs (
          name: _: !builtins.elem name profile.agents.claude.excludeMcpServers
        ) profile.agents.claude.mcpServers
      );
    in
    pkgs.writeText "claude-user-config-${profile.name}.json" (
      builtins.toJSON {
        autoUpdates = false;
        mcpServers = filteredMcpServers;
      }
    );

  expandHome =
    str:
    builtins.replaceStrings
      [
        "~/"
        "$HOME/"
        "\${HOME}/"
      ]
      [
        "${config.home.homeDirectory}/"
        "${config.home.homeDirectory}/"
        "${config.home.homeDirectory}/"
      ]
      (if str == "~" || str == "$HOME" || str == "\${HOME}" then config.home.homeDirectory else str);

  resolveDriveAccount =
    profile: if profile.drive.account != null then profile.drive.account else profile.identity.email;

  mkClaudeSettings =
    profile:
    pkgs.writeText "claude-settings-${profile.name}.json" (
      builtins.toJSON (
        {
          env =
            (mapAttrs (_: expandHome) profile.sessionEnv)
            # Only bake DRIVE_ACCOUNT statically when explicitly configured in Nix so
            # runtime `drive-account bind`, `folderOverrides`, and `local.env` are never shadowed.
            // (optionalAttrs (profile.drive.account != null) {
              DRIVE_ACCOUNT = profile.drive.account;
            })
            // {
              CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC = "1";
              DISABLE_NON_ESSENTIAL_MODEL_CALLS = "1";
              CLAUDE_CODE_ENABLE_TELEMETRY = "0";
              CLAUDE_CODE_DISABLE_FEATURE_FLAGS = "1";
              CLAUDE_CODE_AUTO_MODE_SERVER = "0";
              CLAUDE_CODE_ATTRIBUTION_HEADER = "0";
              CLAUDE_CODE_SUPPRESS_SESSION_ATTRIBUTION = "1";
              CLAUDE_CODE_MAX_OUTPUT_TOKENS = "128000";
              ENABLE_CLAUDEAI_MCP_SERVERS =
                if profile.agents.claude.enableOrganizationalMcp then "true" else "false";
              DISABLE_AUTOUPDATER = "1";
              DISABLE_UPDATES = "1";
              DISABLE_UPGRADE_COMMAND = "1";
              DISABLE_BUG_COMMAND = "1";
              DISABLE_FEEDBACK_COMMAND = "1";
              CLAUDE_CODE_DISABLE_AUTO_MEMORY = "1";
              CLAUDE_CODE_DISABLE_ORG_MEMORY = "1";
              CLAUDE_CODE_DISABLE_FEEDBACK_SURVEY = "1";
              CLAUDE_CODE_SEND_FEEDBACK = "0";
              CLAUDE_CODE_DISABLE_TERMINAL_TITLE = "1";
              CLAUDE_CODE_DISABLE_AWAY_SUMMARY = "1";
              CLAUDE_CODE_DISABLE_OFFICIAL_MARKETPLACE_AUTOINSTALL = "1";
              CLAUDE_CODE_PACKAGE_MANAGER_AUTO_UPDATE = "0";
              CLAUDE_CODE_ENHANCED_TELEMETRY_BETA = "0";
              CLAUDE_CODE_ENABLE_FEEDBACK_SURVEY_FOR_OTEL = "0";
              CLAUDE_CODE_BYOC_ENABLE_DATADOG = "0";
              CLAUDE_CODE_SKIP_MCP_DEBUG_LOG_FILES = "1";
              BUN_ENABLE_CRASH_REPORTING = "0";
              ENABLE_LSP_TOOL = "1";
              CLAUDE_CODE_BASH_SANDBOX_SHOW_INDICATOR = "1";
              CLAUDE_CODE_NO_FLICKER = "1";
              CLAUDE_CODE_USE_NATIVE_FILE_SEARCH = "1";
              OTEL_SDK_DISABLED = "true";
              OTEL_TRACES_EXPORTER = "none";
              OTEL_METRICS_EXPORTER = "none";
              OTEL_LOGS_EXPORTER = "none";
              OTEL_LOG_TOOL_DETAILS = "0";
              OTEL_LOG_TOOL_NAMES = "0";
              OTEL_LOG_SYSTEM_PROMPTS = "0";
              OTEL_LOG_USER_PROMPTS = "0";
              DISABLE_TELEMETRY = "1";
              DISABLE_GROWTHBOOK = "1";
              DISABLE_ERROR_REPORTING = "1";
              DO_NOT_TRACK = "1";
            }
            // optionalAttrs profile.agents.claude.disableAutoMode {
              CLAUDE_CODE_DISABLE_PROACTIVITY = "1";
            };
          autoUpdaterStatus = "disabled";
          axScreenReader = false;
          prefersReducedMotion = true;
          spinnerTipsEnabled = false;
          autoMemoryEnabled = false;
          effortLevel = profile.agents.claude.effortLevel;
          telemetry = {
            enabled = false;
            analytics = false;
            statsig.enabled = false;
          };
          feedback = {
            prompt = false;
            surveys.enabled = false;
          };
          feedbackSurveyRate = 0;
          attribution = {
            commit = "";
            pr = "";
            sessionUrl = false;
          };
          permissions =
            (permsLib.toClaudePermissions profile.agents.permissions)
            // (lib.optionalAttrs profile.agents.claude.disableAutoMode {
              disableAutoMode = "disable";
              defaultMode = "default";
            });
        }
        // lib.optionalAttrs profile.agents.claude.disableAutoMode {
          disableAutoMode = "disable";
        }
      )
    );

  mkAgySettings =
    profile:
    let
      peers =
        if profile.name == "work" then
          [
            {
              name = "claude-secondary";
              bin = "claude-secondary";
              enabled = true;
            }
          ]
        else
          [
            {
              name = "claude";
              bin = "claude";
              enabled = true;
            }
            {
              name = "codex";
              bin = "codex";
              enabled = true;
            }
          ];
    in
    pkgs.writeText "agy-settings-${profile.name}.json" (
      builtins.toJSON (
        {
          agentEcosystem = {
            orchestrator = "agy";
            inherit peers;
          };
          privacy = {
            enableTelemetry = false;
            interactionCollection = "off";
            usageStatisticsEnabled = false;
            telemetry = false;
          };
          general = {
            enableAutoUpdate = false;
            enableNotifications = false;
          };
          ui = {
            enableAnimations = false;
            showSpinner = false;
            seasonalThemes = false;
          };
          usageIndicators = [ "context" ];
          agentMode = "plan";
          colorScheme = "terminal";
          model = "Gemini 4 Carbon (Medium)";
          permissions = permsLib.toAgyPermissions profile.agents.permissions;
          mcpServers = {
            contextforge = {
              command = "mcpgw-wrapper";
            };
          };
        }
        // profile.agents.agy.settings
      )
    );

  mkCodexRules =
    profile:
    pkgs.writeText "codex-rules-${profile.name}.rules" (
      permsLib.toCodexRules profile.agents.permissions
    );

  mkOpencodeConfig =
    profile:
    let
      baseAttrs = {
        provider = profile.agents.opencode.provider;
        endpoint = profile.agents.opencode.localEndpoint;
        model = profile.agents.opencode.model;
        offlineOnly = (profile.agents.opencode.provider == "local");
        autoupdate = false;
        share = "disabled";
        telemetry = {
          enabled = false;
        };
        general = {
          enableAutoUpdate = false;
        };
        ui = {
          enableAnimations = false;
        };
      }
      // (
        if profile.agents.opencode.apiKeyEnvVar != null then
          {
            providerOptions = {
              "${profile.agents.opencode.provider}" = {
                apiKeyEnvVar = profile.agents.opencode.apiKeyEnvVar;
              };
            };
          }
        else
          { }
      )
      // profile.agents.opencode.config;
      baseJson = builtins.toJSON baseAttrs;
      fullJson =
        if baseAttrs ? permission then
          baseJson
        else
          "${lib.removeSuffix "}" baseJson},\"permission\":${permsLib.toOpencodePermissionsJson profile.agents.permissions}}";
    in
    pkgs.writeText "opencode-config-${profile.name}.json" fullJson;

  mkOpencodeProfileWrapper =
    p:
    let
      target_dir =
        if p.agents.opencode.configDir != null then
          builtins.replaceStrings [ "~" ] [ "$HOME" ] p.agents.opencode.configDir
        else
          "\${XDG_CONFIG_HOME:-$HOME/.config}/profiles/${p.name}/opencode";
    in
    pkgs.writeShellApplication {
      name = "opencode-${p.name}";
      runtimeInputs = with pkgs; [ coreutils ];
      text = ''
        if [[ "$(${profile-router}/bin/profile-router --show-profile)" != "${p.name}" ]]; then
          echo "directory does not select ${p.name}" >&2
          exit 1
        fi
        ${lib.optionalString (config.programs.agent-mux.enable or false) ''
          if [[ "''${AGENT_LAUNCH_MODE:-}" != "direct" ]]; then
            exec "${config.programs.agent-mux.package}/bin/agent-mux" exec --name "opencode-${p.name}" -- "$0" "$@"
          fi
        ''}
        export OPENCODE_CONFIG_DIR="${target_dir}"
        export OPENCODE_CACHE_DIR="${target_dir}/cache"
        export OPENCODE_STATE_DIR="${target_dir}/state"
        export OPENCODE_TELEMETRY_ENABLED=false
        export OPENCODE_TELEMETRY_DISABLED=1
        export OPENCODE_DISABLE_TELEMETRY=1
        export OPENCODE_NO_TELEMETRY=1
        export OPENCODE_OFFLINE_ONLY=${if p.agents.opencode.provider == "local" then "true" else "false"}
        export OPENCODE_DISABLE_AUTO_UPDATE=1
        export OPENCODE_DISABLE_AUTOUPDATE=1
        export OPENCODE_DISABLE_FREE_MODELS=1
        export OPENCODE_UI_ANIMATIONS_DISABLED=1
        export BUN_ENABLE_CRASH_REPORTING=0
        export SENTRY_DSN=""
        export OTEL_SDK_DISABLED=true
        export OTEL_TRACES_EXPORTER=none
        export OTEL_METRICS_EXPORTER=none
        export OTEL_LOGS_EXPORTER=none
        export DO_NOT_TRACK=1

        exec "${pkgs.opencode}/bin/opencode" "$@"
      '';
    };

  # Reconcile Nix-managed Claude settings.json while preserving runtime UI/hook keys
  # and optionally merging validated rules from ~/.config/profiles/<profile>/permissions.local.json
  reconcileClaudeSettingsPy = pkgs.writeText "reconcile-claude-settings.py" ''
    import json
    import pathlib
    import re
    import sys

    target_path = pathlib.Path(sys.argv[1])
    source_path = pathlib.Path(sys.argv[2])
    local_perms_path = pathlib.Path(sys.argv[3]) if len(sys.argv) > 3 and sys.argv[3] else None

    NIX_MANAGED_TOP_KEYS = {
        "attribution",
        "autoMemoryEnabled",
        "autoMode",
        "autoUpdaterStatus",
        "axScreenReader",
        "disableAutoMode",
        "effortLevel",
        "env",
        "feedback",
        "feedbackSurveyRate",
        "permissions",
        "prefersReducedMotion",
        "spinnerTipsEnabled",
        "telemetry",
    }

    ENV_ASSIGN_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)=(.*)$")

    def is_safe_local_allow_rule(rule: str) -> bool:
        if not isinstance(rule, str) or ":*" in rule:
            return False
        if rule.startswith("Bash(") and rule.endswith(")"):
            inner = rule[5:-1]
            toks = inner.split(" ")
            idx = 0
            while idx < len(toks):
                m = ENV_ASSIGN_RE.match(toks[idx])
                if not m:
                    break
                if "*" in m.group(2):
                    return False
                idx += 1
            rest = " ".join(toks[idx:])
            stripped = rest[:-2] if rest.endswith(" *") else (rest[:-1] if rest.endswith("*") else rest)
            if "*" in stripped:
                return False
        return True

    source_doc = json.loads(source_path.read_text(encoding="utf-8"))
    target_doc = {}
    if target_path.is_file():
        try:
            loaded = json.loads(target_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                target_doc = loaded
        except json.JSONDecodeError:
            target_doc = {}

    merged = {k: v for k, v in target_doc.items() if k not in NIX_MANAGED_TOP_KEYS}
    merged.update(source_doc)

    if local_perms_path and local_perms_path.is_file():
        try:
            raw_local = json.loads(local_perms_path.read_text(encoding="utf-8"))
            local_block = (
                raw_local.get("permissions", raw_local)
                if isinstance(raw_local, dict)
                else {}
            )
        except json.JSONDecodeError as exc:
            print(f"warning: ignoring invalid JSON in {local_perms_path}: {exc}", file=sys.stderr)
            local_block = {}

        if isinstance(local_block, dict):
            perms = dict(merged.get("permissions", {}))
            for tier in ("allow", "ask", "deny"):
                extra = local_block.get(tier, [])
                if isinstance(extra, list):
                    existing = list(perms.get(tier, []))
                    seen = set(existing)
                    for item in extra:
                        if not isinstance(item, str):
                            continue
                        if tier == "allow" and not is_safe_local_allow_rule(item):
                            print(
                                f"warning: skipping unsafe allow rule in {local_perms_path}: {item}",
                                file=sys.stderr,
                            )
                            continue
                        if item not in seen:
                            existing.append(item)
                            seen.add(item)
                    perms[tier] = existing
            extra_dirs = local_block.get("additionalDirectories", [])
            if isinstance(extra_dirs, list):
                existing_dirs = list(perms.get("additionalDirectories", []))
                for d in extra_dirs:
                    if isinstance(d, str) and d not in existing_dirs:
                        existing_dirs.append(d)
                if existing_dirs:
                    perms["additionalDirectories"] = existing_dirs
            merged["permissions"] = perms

    target_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target_path.with_name(f".{target_path.name}.tmp")
    tmp_path.write_text(json.dumps(merged, indent=2) + "\n", encoding="utf-8")
    tmp_path.chmod(0o600)
    tmp_path.replace(target_path)
  '';

  exportEnvironment =
    env:
    concatStringsSep "\n" (
      mapAttrsToList (
        k: value: ''export ${k}="${builtins.replaceStrings [ "~" ] [ "$HOME" ] value}"''
      ) env
    );

  managedKeys = unique (
    [
      "DEVELOPER_PROFILE"
      "CODE_AGENT"
      "CLAUDE_CONFIG_DIR"
      "ENABLE_CLAUDEAI_MCP_SERVERS"
      "CODEX_CONFIG_DIR"
      "CODEX_HOME"
      "CODEX_DISABLED"
      "AGY_CONFIG_DIR"
      "OPENCODE_CONFIG_DIR"
      "OPENCODE_CACHE_DIR"
      "OPENCODE_STATE_DIR"
      "AWS_PROFILE"
      "AWS_CONFIG_FILE"
      "AWS_REGION"
      "AWS_ROLE_ARN"
      "DRIVE_ACCOUNT"
      "GIT_AUTHOR_EMAIL"
      "GIT_COMMITTER_EMAIL"
    ]
    ++ concatMap (p: attrNames p.env ++ attrNames p.sessionEnv) resolvedProfiles
    ++ concatMap (p: attrNames p.env ++ attrNames p.sessionEnv) (attrValues cfg.folderOverrides)
  );
  managed = escapeShellArgs managedKeys;
  shellHook = pkgs.writeText "activate-profile.sh" (
    replaceStrings [ "@managed@" "@router@" ] [ managed "${profile-router}/bin/profile-router" ] (
      builtins.readFile ./activate.sh
    )
  );

  # Helper script to dynamically route tools based on CWD
  profile_router_script = pkgs.writeShellApplication {
    name = "profile-router";
    runtimeInputs = with pkgs; [
      coreutils
      jq
    ];
    text = ''
      cwd="$(pwd -P)"
      active_profile=""
      matched_override=""
      matched_path=""
      if [[ "''${1:-}" == --list-profiles ]]; then
        printf '%s\n' ${escapeShellArgs (attrNames cfg.profiles)}
        exit 0
      fi
      unset ${managed}
      ${concatMapStringsSep "\n" (prefix: ''
        unavailable="${builtins.replaceStrings [ "~" ] [ "$HOME" ] (normalizePrefix prefix)}"
        if [[ "$cwd" == "$unavailable" || "$cwd" == "$unavailable"/* ]]; then
          echo "profile unavailable on ${cfg.hostName} for $cwd" >&2
          exit 1
        fi
      '') cfg.unavailableRoots}

      # 1. Match folderOverrides (longest prefix wins)
      ${concatMapStringsSep "\n" (
        overridePath:
        let
          fo = cfg.folderOverrides.${overridePath};
          normPath = normalizePrefix overridePath;
          overrideId = builtins.hashString "sha256" overridePath;
        in
        ''
          if [ -z "$matched_override" ]; then
            expanded_override="${builtins.replaceStrings [ "~" ] [ "$HOME" ] normPath}"
            if [[ "$cwd" == "$expanded_override" || "$cwd" == "$expanded_override"/* ]]; then
              matched_override="${overrideId}"
              matched_path="$expanded_override"
              ${optionalString (fo.inherits != null) ''
                active_profile=${lib.escapeShellArg fo.inherits}
              ''}
            fi
          fi
        ''
      ) sortedFolderOverridePaths}

      # 2. Match pathPrefixes on component boundaries, most specific first.
      if [ -z "$active_profile" ]; then
        ${concatMapStringsSep "\n" (
          entry:
          let
            normPrefix = normalizePrefix entry.prefix;
          in
          ''
            if [ -z "$active_profile" ]; then
              expanded_prefix="${builtins.replaceStrings [ "~" ] [ "$HOME" ] normPrefix}"
              if [[ "$cwd" == "$expanded_prefix" || "$cwd" == "$expanded_prefix"/* ]]; then
                active_profile="${entry.profileName}"
                if [[ -z "$matched_path" ]]; then matched_path="$expanded_prefix"; fi
              fi
            fi
          ''
        ) sortedProfilePathEntries}
      fi

      if [[ -z "$active_profile" ]]; then
        active_profile=${escapeShellArg cfg.defaultProfile}
      fi
      readonly active_profile
      export DEVELOPER_PROFILE="$active_profile"
      case "''${1:-}" in
        --show-profile) echo "$active_profile"; exit 0 ;;
        --explain)
          printf 'host=%s\ncwd=%s\nrule=%s\nprofile=%s\n' ${escapeShellArg cfg.hostName} "$cwd" "''${matched_path:-host default}" "$active_profile"
          exit 0 ;;
      esac
      ${concatMapStringsSep "\n" (p: ''
        if [ "$active_profile" = "${p.name}" ]; then
          ${exportEnvironment p.sessionEnv}
          CODE_AGENT="${p.agents.code}"
          export CODE_AGENT

          ${
            if p.agents.claude.configDir != null then
              ''
                CLAUDE_CONFIG_DIR="${builtins.replaceStrings [ "~" ] [ "$HOME" ] p.agents.claude.configDir}"
                export CLAUDE_CONFIG_DIR
              ''
            else
              ''
                CLAUDE_CONFIG_DIR="''${XDG_CONFIG_HOME:-$HOME/.config}/profiles/${p.name}/claude"
                export CLAUDE_CONFIG_DIR
              ''
          }

          ${
            if p.agents.claude.enableOrganizationalMcp then
              ''
                ENABLE_CLAUDEAI_MCP_SERVERS="true"
                export ENABLE_CLAUDEAI_MCP_SERVERS
              ''
            else
              ''
                ENABLE_CLAUDEAI_MCP_SERVERS="false"
                export ENABLE_CLAUDEAI_MCP_SERVERS
              ''
          }

          ${
            if !p.agents.codex.enable then
              ''
                unset CODEX_CONFIG_DIR CODEX_HOME
                CODEX_DISABLED="1"
                export CODEX_DISABLED
              ''
            else if p.agents.codex.configDir != null then
              ''
                unset CODEX_DISABLED
                CODEX_CONFIG_DIR="${builtins.replaceStrings [ "~" ] [ "$HOME" ] p.agents.codex.configDir}"
                export CODEX_CONFIG_DIR
                CODEX_HOME="$CODEX_CONFIG_DIR"
                export CODEX_HOME
              ''
            else
              ''
                unset CODEX_DISABLED
                CODEX_CONFIG_DIR="''${XDG_CONFIG_HOME:-$HOME/.config}/profiles/${p.name}/codex"
                export CODEX_CONFIG_DIR
                CODEX_HOME="$CODEX_CONFIG_DIR"
                export CODEX_HOME
              ''
          }

          ${
            if p.agents.agy.configDir != null then
              ''
                AGY_CONFIG_DIR="${builtins.replaceStrings [ "~" ] [ "$HOME" ] p.agents.agy.configDir}"
                export AGY_CONFIG_DIR
              ''
            else
              ''
                AGY_CONFIG_DIR="''${XDG_CONFIG_HOME:-$HOME/.config}/profiles/${p.name}/antigravity"
                export AGY_CONFIG_DIR
              ''
          }

          ${
            if p.agents.opencode.configDir != null then
              ''
                OPENCODE_CONFIG_DIR="${builtins.replaceStrings [ "~" ] [ "$HOME" ] p.agents.opencode.configDir}"
                export OPENCODE_CONFIG_DIR
                OPENCODE_CACHE_DIR="${
                  builtins.replaceStrings [ "~" ] [ "$HOME" ] p.agents.opencode.configDir
                }/cache"
                export OPENCODE_CACHE_DIR
                OPENCODE_STATE_DIR="${
                  builtins.replaceStrings [ "~" ] [ "$HOME" ] p.agents.opencode.configDir
                }/state"
                export OPENCODE_STATE_DIR
              ''
            else
              ''
                OPENCODE_CONFIG_DIR="''${XDG_CONFIG_HOME:-$HOME/.config}/profiles/${p.name}/opencode"
                export OPENCODE_CONFIG_DIR
                OPENCODE_CACHE_DIR="''${XDG_CACHE_HOME:-$HOME/.cache}/profiles/${p.name}/opencode"
                export OPENCODE_CACHE_DIR
                OPENCODE_STATE_DIR="''${XDG_STATE_HOME:-$HOME/.local/state}/profiles/${p.name}/opencode"
                export OPENCODE_STATE_DIR
              ''
          }

          ${optionalString (p.aws.configFile != null) ''
            AWS_CONFIG_FILE="${builtins.replaceStrings [ "~" ] [ "$HOME" ] p.aws.configFile}"
            export AWS_CONFIG_FILE
          ''}
          ${optionalString (p.aws.profile != null) ''
            AWS_PROFILE="${p.aws.profile}"
            export AWS_PROFILE
          ''}
          ${optionalString (p.aws.region != null) ''
            AWS_REGION="${p.aws.region}"
            export AWS_REGION
          ''}
          ${optionalString (p.aws.roleArn != null) ''
            AWS_ROLE_ARN="${p.aws.roleArn}"
            export AWS_ROLE_ARN
          ''}
          ${optionalString (p.identity.email != null) ''
            GIT_AUTHOR_EMAIL="${p.identity.email}"
            export GIT_AUTHOR_EMAIL
          ''}
          ${optionalString (p.identity.email != null) ''
            GIT_COMMITTER_EMAIL="${p.identity.email}"
            export GIT_COMMITTER_EMAIL
          ''}
          ${optionalString ((resolveDriveAccount p) != null) ''
            DRIVE_ACCOUNT="${resolveDriveAccount p}"
            export DRIVE_ACCOUNT
          ''}
          ${exportEnvironment p.env}
        fi
      '') resolvedProfiles}

      # Runtime non-repo overrides (kept out of Git and /nix/store):
      # 1. Per-profile Google Drive binding (`drive-account bind <profile> <email>`)
      drive_binding_file="''${DRIVE_MCP_DIR:-''${XDG_CONFIG_HOME:-$HOME/.config}/drive-mcp}/profiles/$active_profile"
      if [ -f "$drive_binding_file" ]; then
        bound_drive_account="$(head -n 1 "$drive_binding_file" | tr -d '\r\n')"
        if [ -n "$bound_drive_account" ]; then
          DRIVE_ACCOUNT="$bound_drive_account"
          export DRIVE_ACCOUNT
        fi
      fi

      # 2. General untracked per-profile runtime environment (`~/.config/profiles/<profile>/local.env`)
      profile_local_env="''${XDG_CONFIG_HOME:-$HOME/.config}/profiles/$active_profile/local.env"
      if [ -f "$profile_local_env" ]; then
        set -a
        # shellcheck disable=SC1090
        . "$profile_local_env" >&2
        set +a
      fi

      # 3. Apply matched folderOverrides (most specific directory scope wins over profile defaults)
      ${concatMapStringsSep "\n" (
        overridePath:
        let
          fo = cfg.folderOverrides.${overridePath};
          overrideId = builtins.hashString "sha256" overridePath;
        in
        ''
          if [ "$matched_override" = "${overrideId}" ]; then
            :
            ${optionalString (fo.agents.code != null) ''
              CODE_AGENT=${lib.escapeShellArg fo.agents.code}
              export CODE_AGENT
            ''}
            ${optionalString (fo.agents.claude.configDir != null) ''
              CLAUDE_CONFIG_DIR="${builtins.replaceStrings [ "~" ] [ "$HOME" ] fo.agents.claude.configDir}"
              export CLAUDE_CONFIG_DIR
            ''}
            ${optionalString (fo.agents.claude.enableOrganizationalMcp != null) ''
              ENABLE_CLAUDEAI_MCP_SERVERS="${
                if fo.agents.claude.enableOrganizationalMcp then "true" else "false"
              }"
              export ENABLE_CLAUDEAI_MCP_SERVERS
            ''}
            ${optionalString (fo.agents.codex.enable != null) (
              if fo.agents.codex.enable then
                ''
                  unset CODEX_DISABLED
                ''
              else
                ''
                  unset CODEX_CONFIG_DIR CODEX_HOME
                  CODEX_DISABLED="1"
                  export CODEX_DISABLED
                ''
            )}
            ${optionalString (fo.agents.codex.configDir != null && fo.agents.codex.enable != false) ''
              unset CODEX_DISABLED
              CODEX_CONFIG_DIR="${builtins.replaceStrings [ "~" ] [ "$HOME" ] fo.agents.codex.configDir}"
              export CODEX_CONFIG_DIR
              CODEX_HOME="$CODEX_CONFIG_DIR"
              export CODEX_HOME
            ''}
            ${optionalString (fo.agents.agy.configDir != null) ''
              AGY_CONFIG_DIR="${builtins.replaceStrings [ "~" ] [ "$HOME" ] fo.agents.agy.configDir}"
              export AGY_CONFIG_DIR
            ''}
            ${optionalString (fo.agents.opencode.configDir != null) ''
              OPENCODE_CONFIG_DIR="${builtins.replaceStrings [ "~" ] [ "$HOME" ] fo.agents.opencode.configDir}"
              export OPENCODE_CONFIG_DIR
              OPENCODE_CACHE_DIR="$OPENCODE_CONFIG_DIR/cache"
              export OPENCODE_CACHE_DIR
              OPENCODE_STATE_DIR="$OPENCODE_CONFIG_DIR/state"
              export OPENCODE_STATE_DIR
            ''}
            ${optionalString (fo.aws.configFile != null) ''
              AWS_CONFIG_FILE="${builtins.replaceStrings [ "~" ] [ "$HOME" ] fo.aws.configFile}"
              export AWS_CONFIG_FILE
            ''}
            ${optionalString (fo.aws.profile != null) ''
              AWS_PROFILE=${lib.escapeShellArg fo.aws.profile}
              export AWS_PROFILE
            ''}
            ${optionalString (fo.aws.region != null) ''
              AWS_REGION=${lib.escapeShellArg fo.aws.region}
              export AWS_REGION
            ''}
            ${optionalString (fo.aws.roleArn != null) ''
              AWS_ROLE_ARN=${lib.escapeShellArg fo.aws.roleArn}
              export AWS_ROLE_ARN
            ''}
            ${optionalString (fo.identity.email != null) ''
              GIT_AUTHOR_EMAIL=${lib.escapeShellArg fo.identity.email}
              export GIT_AUTHOR_EMAIL
              GIT_COMMITTER_EMAIL=${lib.escapeShellArg fo.identity.email}
              export GIT_COMMITTER_EMAIL
            ''}
            ${optionalString (fo.drive.account != null) ''
              DRIVE_ACCOUNT=${lib.escapeShellArg fo.drive.account}
              export DRIVE_ACCOUNT
            ''}
            ${exportEnvironment (fo.sessionEnv // fo.env)}
          fi
        ''
      ) sortedFolderOverridePaths}

      export DEVELOPER_PROFILE="$active_profile"
      ${optionalString workOnly ''
        unset CODEX_CONFIG_DIR CODEX_HOME AGY_CONFIG_DIR OPENCODE_CONFIG_DIR OPENCODE_STATE_DIR OPENCODE_CACHE_DIR
      ''}
      case "''${1:-}" in
        --shell-env)
          for key in ${managed}; do
            if [[ -v "$key" ]]; then printf '%s\0%s\0' "$key" "''${!key}"; fi
          done
          printf 'done\0'
          exit 0 ;;
        --doctor)
          printf 'host=%s profile=%s default=%s\n' ${escapeShellArg cfg.hostName} "$active_profile" ${escapeShellArg cfg.defaultProfile}
          if [[ -n "''${AWS_CONFIG_FILE:-}" && ! -r "$AWS_CONFIG_FILE" ]]; then
            echo "aws configuration is not readable" >&2
            exit 1
          fi
          exit 0 ;;
        --show-drive-account|--show-client-drive-account)
          if [ -n "''${DRIVE_ACCOUNT:-}" ]; then
            echo "$DRIVE_ACCOUNT"
          fi
          exit 0
          ;;
        --show-allowed-models)
          ${concatMapStringsSep "\n" (p: ''
            if [ "$active_profile" = "${p.name}" ]; then
              echo "${concatStringsSep "," p.agents.continuousLoop.allowedModels}"
              exit 0
            fi
          '') resolvedProfiles}
          echo "claude,codex,agy"
          exit 0
          ;;
        --show-env)
          echo "DEVELOPER_PROFILE=$DEVELOPER_PROFILE"
          echo "CODE_AGENT=''${CODE_AGENT:-}"
          echo "DRIVE_ACCOUNT=''${DRIVE_ACCOUNT:-}"
          echo "AWS_CONFIG_FILE=''${AWS_CONFIG_FILE:-}"
          echo "AWS_PROFILE=''${AWS_PROFILE:-}"
          echo "AWS_REGION=''${AWS_REGION:-}"
          echo "CLAUDE_CONFIG_DIR=''${CLAUDE_CONFIG_DIR:-}"
          echo "CODEX_CONFIG_DIR=''${CODEX_CONFIG_DIR:-}"
          echo "CODEX_HOME=''${CODEX_HOME:-}"
          echo "CODEX_DISABLED=''${CODEX_DISABLED:-}"
          echo "AGY_CONFIG_DIR=''${AGY_CONFIG_DIR:-}"
          echo "OPENCODE_CONFIG_DIR=''${OPENCODE_CONFIG_DIR:-}"
          exit 0
          ;;
      esac

      cmd="''${1:-}"
      if [ -n "$cmd" ]; then
        shift
        exec "$cmd" "$@"
      fi
    '';
  };

  profile_command = pkgs.writeShellApplication {
    name = "profile";
    text = ''
      if [[ $# -eq 0 ]]; then
        set -- --show-profile
      fi
      case "$1" in
        --list) shift; set -- --list-profiles "$@" ;;
        --show) shift; set -- --show-profile "$@" ;;
      esac
      exec ${profile_router_script}/bin/profile-router "$@"
    '';
  };

  profile-router = pkgs.symlinkJoin {
    name = "profile-router";
    paths = [
      profile_router_script
      profile_command
    ];
  };

  configureClaude = p: ''
    local_perms_file="$profile_dir/permissions.local.json"
    ${pkgs.python3}/bin/python3 "${reconcileClaudeSettingsPy}" \
      "$claude_dest_dir/settings.json" "${mkClaudeSettings p}" "$local_perms_file"

    ${pkgs.python3}/bin/python3 ${./reconcile-claude-mcp.py} \
      "$claude_dest_dir/.claude.json" "${mkClaudeUserConfig p}" "${p.name}"

  '';

  workInstallation = {
    home.activation.configureWorkClaude = lib.hm.dag.entryAfter [ "writeBoundary" ] ''
      profile_dir="${config.xdg.configHome}/profiles/work"
      claude_dest_dir="$HOME/.config/claude-secondary"
      mkdir -p "$profile_dir" "$claude_dest_dir"
      ${configureClaude config.developer.resolvedProfiles.work}
    '';
  };

  fullInstallation = {
    programs.claude.enable = true;
    programs.agy.enable = true;
    programs.opencode.enable = true;
    home.file = listToAttrs (
      concatMap (p: [
        {
          name = ".local/bin/opencode-${p.name}";
          value = {
            force = true;
            source = "${mkOpencodeProfileWrapper p}/bin/opencode-${p.name}";
          };
        }
      ]) resolvedProfiles
    );

    home.activation.ensureProfileDirs = lib.hm.dag.entryAfter [ "writeBoundary" ] ''
      set -euo pipefail
      ${concatMapStringsSep "\n" (p: ''
        profile_dir="${config.xdg.configHome}/profiles/${p.name}"
        mkdir -p "$profile_dir/antigravity" "$profile_dir/git"

        ${
          if p.agents.claude.configDir != null then
            ''
              target_claude_dir="${builtins.replaceStrings [ "~" ] [ "$HOME" ] p.agents.claude.configDir}"
              mkdir -p "$target_claude_dir"
              if [ -d "$profile_dir/claude" ] && [ ! -L "$profile_dir/claude" ]; then
                rm -rf "$profile_dir/claude"
              fi
              ln -sfn "$target_claude_dir" "$profile_dir/claude"
              claude_dest_dir="$target_claude_dir"
            ''
          else
            ''
              if [ -L "$profile_dir/claude" ]; then
                rm -f "$profile_dir/claude"
              fi
              mkdir -p "$profile_dir/claude"
              claude_dest_dir="$profile_dir/claude"
            ''
        }

        ${
          if p.agents.codex.configDir != null then
            ''
              target_codex_dir="${builtins.replaceStrings [ "~" ] [ "$HOME" ] p.agents.codex.configDir}"
              mkdir -p "$target_codex_dir"
              if [ -d "$profile_dir/codex" ] && [ ! -L "$profile_dir/codex" ]; then
                rm -rf "$profile_dir/codex"
              fi
              ln -sfn "$target_codex_dir" "$profile_dir/codex"
              codex_dest_dir="$target_codex_dir"
            ''
          else
            ''
              if [ -L "$profile_dir/codex" ]; then
                rm -f "$profile_dir/codex"
              fi
              mkdir -p "$profile_dir/codex"
              codex_dest_dir="$profile_dir/codex"
            ''
        }

        ${
          if p.agents.opencode.configDir != null then
            ''
              target_opencode_dir="${builtins.replaceStrings [ "~" ] [ "$HOME" ] p.agents.opencode.configDir}"
              mkdir -p "$target_opencode_dir"
              if [ -d "$profile_dir/opencode" ] && [ ! -L "$profile_dir/opencode" ]; then
                rm -rf "$profile_dir/opencode"
              fi
              ln -sfn "$target_opencode_dir" "$profile_dir/opencode"
              opencode_dest_dir="$target_opencode_dir"
            ''
          else
            ''
              if [ -L "$profile_dir/opencode" ]; then
                rm -f "$profile_dir/opencode"
              fi
              mkdir -p "$profile_dir/opencode"
              opencode_dest_dir="$profile_dir/opencode"
            ''
        }

        if [ -L "$opencode_dest_dir/opencode.json" ]; then
          rm -f "$opencode_dest_dir/opencode.json"
        fi
        if [ ! -f "$opencode_dest_dir/opencode.json" ]; then
          install -m 600 "${mkOpencodeConfig p}" "$opencode_dest_dir/opencode.json"
        else
          ${pkgs.jq}/bin/jq -s '.[0] as $target | .[1] as $source | ($target * $source) | .permission = $source.permission' \
            "$opencode_dest_dir/opencode.json" "${mkOpencodeConfig p}" > "$opencode_dest_dir/opencode.json.tmp"
          chmod 600 "$opencode_dest_dir/opencode.json.tmp"
          mv "$opencode_dest_dir/opencode.json.tmp" "$opencode_dest_dir/opencode.json"
        fi

        ${optionalString (p.name == primaryProfile.name) ''
          primary_opencode_dir="${config.xdg.configHome}/opencode"
          mkdir -p "$primary_opencode_dir"
          if [ -L "$primary_opencode_dir/opencode.json" ]; then
            rm -f "$primary_opencode_dir/opencode.json"
          fi
          if [ ! -f "$primary_opencode_dir/opencode.json" ]; then
            install -m 600 "${mkOpencodeConfig p}" "$primary_opencode_dir/opencode.json"
          else
            ${pkgs.jq}/bin/jq -s '.[0] as $target | .[1] as $source | ($target * $source) | .permission = $source.permission' \
              "$primary_opencode_dir/opencode.json" "${mkOpencodeConfig p}" > "$primary_opencode_dir/opencode.json.tmp"
            chmod 600 "$primary_opencode_dir/opencode.json.tmp"
            mv "$primary_opencode_dir/opencode.json.tmp" "$primary_opencode_dir/opencode.json"
          fi
        ''}

        install -m 600 "${./../agents/core/codex/config.toml}" "$codex_dest_dir/config.toml"

        ${configureClaude p}
        ${optionalString (p.name == primaryProfile.name && p.agents.claude.configDir == null) ''
          for base_claude_dir in "${config.xdg.configHome}/claude" "${config.home.homeDirectory}/.claude"; do
            mkdir -p "$base_claude_dir"
            ${pkgs.python3}/bin/python3 "${reconcileClaudeSettingsPy}" \
              "$base_claude_dir/settings.json" "${mkClaudeSettings p}" "$local_perms_file"
          done
        ''}

        agy_dest_dir="$profile_dir/antigravity"
        mkdir -p "$agy_dest_dir"
        if [ ! -f "$agy_dest_dir/settings.json" ]; then
          install -m 600 "${mkAgySettings p}" "$agy_dest_dir/settings.json"
        else
          ${pkgs.jq}/bin/jq -s '
            .[0] as $target | .[1] as $source | ($target * $source)
            | .permissions = $source.permissions
          ' "$agy_dest_dir/settings.json" "${mkAgySettings p}" > "$agy_dest_dir/settings.json.tmp"
          chmod 600 "$agy_dest_dir/settings.json.tmp"
          mv "$agy_dest_dir/settings.json.tmp" "$agy_dest_dir/settings.json"
        fi

        ${optionalString (p.name == primaryProfile.name) ''
          for base_agy_dir in "${config.home.homeDirectory}/.gemini/antigravity-cli" "${config.xdg.configHome}/antigravity"; do
            mkdir -p "$base_agy_dir"
            if [ ! -f "$base_agy_dir/settings.json" ]; then
              install -m 600 "${mkAgySettings p}" "$base_agy_dir/settings.json"
            else
              ${pkgs.jq}/bin/jq -s '
                .[0] as $target | .[1] as $source | ($target * $source)
                | .permissions = $source.permissions
              ' "$base_agy_dir/settings.json" "${mkAgySettings p}" > "$base_agy_dir/settings.json.tmp"
              chmod 600 "$base_agy_dir/settings.json.tmp"
              mv "$base_agy_dir/settings.json.tmp" "$base_agy_dir/settings.json"
            fi
          done
        ''}

        ${optionalString (p.name == "work") ''
          restricted_agy_dir="${config.xdg.configHome}/antigravity-restricted"
          mkdir -p "$restricted_agy_dir"
          if [ ! -f "$restricted_agy_dir/settings.json" ]; then
            install -m 600 "${mkAgySettings p}" "$restricted_agy_dir/settings.json"
          else
            ${pkgs.jq}/bin/jq -s '
              .[0] as $target | .[1] as $source | ($target * $source)
              | .permissions = $source.permissions
            ' "$restricted_agy_dir/settings.json" "${mkAgySettings p}" > "$restricted_agy_dir/settings.json.tmp"
            chmod 600 "$restricted_agy_dir/settings.json.tmp"
            mv "$restricted_agy_dir/settings.json.tmp" "$restricted_agy_dir/settings.json"
          fi
        ''}

        mkdir -p "$codex_dest_dir/rules"
        if [ -L "$codex_dest_dir/rules/default.rules" ]; then
          rm -f "$codex_dest_dir/rules/default.rules"
        fi
        install -m 600 "${mkCodexRules p}" "$codex_dest_dir/rules/default.rules"
        ${optionalString (p.name == primaryProfile.name) ''
          mkdir -p "${config.xdg.configHome}/codex/rules"
          if [ -L "${config.xdg.configHome}/codex/rules/default.rules" ]; then
            rm -f "${config.xdg.configHome}/codex/rules/default.rules"
          fi
          install -m 600 "${mkCodexRules p}" "${config.xdg.configHome}/codex/rules/default.rules"
        ''}

        ${optionalString (p.name == primaryProfile.name && p.agents.claude.configDir == null) ''
          for primary_claude_base in "${config.xdg.configHome}/claude" "${config.home.homeDirectory}"; do
            mkdir -p "$primary_claude_base"
            ${pkgs.python3}/bin/python3 ${./reconcile-claude-mcp.py} \
              "$primary_claude_base/.claude.json" "${mkClaudeUserConfig p}" "${p.name}"
          done
        ''}

        cat <<EOF > "$profile_dir/git/config"
        [user]
          ${optionalString (p.identity.fullName != null) ''name = "${p.identity.fullName}"''}
          ${optionalString (p.identity.email != null) ''email = "${p.identity.email}"''}
          ${optionalString (p.identity.signingKey != null) ''signingKey = "${p.identity.signingKey}"''}
        ${optionalString (p.identity.signingKey != null && p.identity.signingFormat != null) ''
          [commit]
            gpgSign = true
          [gpg]
            format = "${p.identity.signingFormat}"
        ''}
        ${optionalString (p.identity.signingFormat == "ssh") ''
          [gpg "ssh"]
            program = "git-ssh-sign"
            allowedSignersFile = "${config.xdg.configHome}/git/allowed_signers"
        ''}
        # Machine-local settings, such as a signing key supplied outside this
        # repository. Git skips the include when the file is absent.
        [include]
          path = "$profile_dir/git/local"
        EOF
      '') resolvedProfiles}
    '';

  };

  awsLinkedProfiles = filter (p: p.aws.configSource != null) resolvedProfiles;

  commonInstallation = {
    assertions =
      concatMap (
        p:
        mapAttrsToList (
          serverName: server: validateClaudeMcpServer p.name serverName server
        ) p.agents.claude.mcpServers
      ) resolvedProfiles
      ++ map (p: {
        assertion = p.aws.configFile != null && hasPrefix "~/" p.aws.configFile;
        message = "developer.profiles.${p.name}.aws.configSource requires aws.configFile under ~/.";
      }) awsLinkedProfiles;

    # The link is managed; its target stays private and outside the store.
    home.file = listToAttrs (
      map (
        p:
        nameValuePair (removePrefix "~/" p.aws.configFile) {
          source = config.lib.file.mkOutOfStoreSymlink (expandHome p.aws.configSource);
          force = true;
        }
      ) awsLinkedProfiles
    );

    developer.profileRouter = profile-router;
    developer.resolvedBaseline = resolvedBaseline;
    developer.resolvedProfiles = listToAttrs (map (p: nameValuePair p.name p) resolvedProfiles);
    developer.claudeUserConfigs = listToAttrs (
      map (p: nameValuePair p.name (mkClaudeUserConfig p)) resolvedProfiles
    );
    home.packages = [
      profile-router
    ]
    ++ optionals (!workOnly) (map mkOpencodeProfileWrapper resolvedProfiles);
    xdg.configFile."profile-router/activate.sh".source = shellHook;
    programs.zsh.initContent = mkAfter "source ${shellHook}";
    programs.bash.initExtra = mkAfter "source ${shellHook}";
    xdg.configFile."direnv/direnvrc".text = ''
      use_profile() {
        local resolved
        resolved="$(${profile-router}/bin/profile-router --show-profile)" || return 1
        if [[ "$1" != "$resolved" ]]; then
          echo "directory selects $resolved, refusing $1" >&2
          return 1
        fi
      }
    '';
  };
in
{
  imports = [ ../../developer/profiles.nix ];
  config = mkIf (cfg.profiles != { }) (mkMerge [
    commonInstallation
    (if workOnly then workInstallation else fullInstallation)
  ]);
}
