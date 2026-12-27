{
  description = "Developer Toolchain & Multi-Profile Nix Configuration";

  inputs = {
    nixpkgs.url = "github:nixos/nixpkgs/nixos-25.11";
    nixpkgs-unstable.url = "github:nixos/nixpkgs/nixpkgs-unstable";

    darwin = {
      url = "github:nix-darwin/nix-darwin/nix-darwin-25.11";
      inputs.nixpkgs.follows = "nixpkgs";
    };

    home-manager = {
      url = "github:nix-community/home-manager/release-25.11";
      inputs.nixpkgs.follows = "nixpkgs";
    };

    flake-utils.url = "github:numtide/flake-utils";
    prompts = {
      url = "github:awill1988/prompts/main";
      flake = false;
    };
    mac-app-util.url = "github:hraban/mac-app-util";

    hold-up = {
      url = "github:awill1988/hold-up/19f901e3529eaee8d95d186eedf7ae64eb2942dc";
      flake = false;
    };

    gh-runner-local = {
      url = "git+ssh://git@github.com/awill1988/gh-runner-local.git?ref=agent-loop/gh-runner-local&rev=0d0a00fc7537279196056132568b33234bab2c1f";
      inputs.nixpkgs.follows = "nixpkgs-unstable";
    };
    whip-it = {
      url = "git+ssh://git@github.com/awill1988/whip-it.git?ref=main";
      flake = false;
    };

    peer-sync = {
      url = "git+ssh://git@github.com/awill1988/peer-sync.git?ref=trunk";
      inputs.nixpkgs.follows = "nixpkgs-unstable";
    };

    ava-mcp = {
      url = "github:awill1988/ava-mcp";
      inputs.nixpkgs.follows = "nixpkgs";
    };

    theme = {
      url = "github:awill1988/theme/3e26966acaff24186577c712c832864bfed50acd";
      inputs.nixpkgs.follows = "nixpkgs";
    };

    demo = {
      url = "github:awill1988/terminal-demos/f0bb853ce6a5514d8ce8a4cdcfae41059a52bf1c";
      inputs.nixpkgs.follows = "nixpkgs";
    };

    rust-overlay = {
      url = "github:oxalica/rust-overlay";
      inputs.nixpkgs.follows = "nixpkgs";
    };

    pyproject-nix = {
      url = "github:pyproject-nix/pyproject.nix";
      inputs.nixpkgs.follows = "nixpkgs";
    };
    uv2nix = {
      url = "github:pyproject-nix/uv2nix";
      inputs.pyproject-nix.follows = "pyproject-nix";
      inputs.nixpkgs.follows = "nixpkgs";
    };
    pyproject-build-systems = {
      url = "github:pyproject-nix/build-system-pkgs";
      inputs.pyproject-nix.follows = "pyproject-nix";
      inputs.uv2nix.follows = "uv2nix";
      inputs.nixpkgs.follows = "nixpkgs";
    };
  };

  outputs =
    {
      self,
      darwin,
      home-manager,
      flake-utils,
      mac-app-util,
      ...
    }@inputs:
    let
      inherit (darwin.lib) darwinSystem;
      inherit (inputs.nixpkgs.lib)
        attrValues
        makeOverridable
        mkForce
        optionalAttrs
        singleton
        ;

      systems = [
        "aarch64-darwin"
        "x86_64-linux"
      ];
      forAllSystems = f: inputs.nixpkgs.lib.genAttrs systems (system: f system);

      nixpkgsConfig = {
        config = {
          allowUnfree = true;
        };
        overlays = attrValues self.overlays;
      };

      homeManagerStateVersion = "25.05";

      primaryUserInfo = import ./userinfo.nix { inherit (inputs.nixpkgs) lib; };

      developerFor =
        hostName:
        let
          host = primaryUserInfo.hosts.${hostName};
          selected = name: builtins.elem name host.availableProfiles;
          profiles = inputs.nixpkgs.lib.filterAttrs (name: _: selected name) primaryUserInfo.profiles;
          excluded = inputs.nixpkgs.lib.filterAttrs (name: _: !(selected name)) primaryUserInfo.profiles;
          overrides = primaryUserInfo.folderOverrides;
          active = _: value: (value.inherits or null) == null || selected value.inherits;
        in
        assert selected host.primaryProfile;
        assert builtins.all (name: builtins.hasAttr name profiles) host.availableProfiles;
        {
          inherit hostName profiles;
          hosts.${hostName} = host;
          baseline =
            if hostName == "macbook-work" then
              {
                identity.fullName = primaryUserInfo.baseline.identity.fullName;
              }
            else
              primaryUserInfo.baseline;
          folderOverrides = inputs.nixpkgs.lib.filterAttrs active overrides;
          unavailableRoots =
            inputs.nixpkgs.lib.concatMap (p: p.pathPrefixes) (builtins.attrValues excluded)
            ++ builtins.attrNames (inputs.nixpkgs.lib.filterAttrs (key: v: !(active key v)) overrides);
        };

      nixDarwinCommonModules = attrValues self.darwinModules ++ [
        mac-app-util.darwinModules.default

        home-manager.darwinModules.home-manager
        (
          {
            config,
            lib,
            pkgs,
            ...
          }:
          let
            inherit (config.users) primaryUser;
          in
          {
            nixpkgs = nixpkgsConfig;
            users.users.${primaryUser.username}.home = "/Users/${primaryUser.username}";
            # Home Manager evaluates its own nixpkgs instance seeded with the
            # same config + overlays as Darwin so custom overlays remain visible.
            home-manager.backupFileExtension = "backup";
            home-manager.users.${primaryUser.username} = {
              nixpkgs = nixpkgsConfig;
              imports =
                attrValues (
                  builtins.removeAttrs self.homeManagerModules [
                    "home-agent-provider-status"
                    "home-wsl"
                  ]
                )
                ++ [ mac-app-util.homeManagerModules.default ];
              home.stateVersion = homeManagerStateVersion;
              home.user-info = config.users.primaryUser;
              programs.karabiner-elements.enable = true;
            };
          }
        )
      ];

      nixosCommonModules = attrValues self.nixosModules ++ [
        home-manager.nixosModules.home-manager
        (
          {
            config,
            lib,
            pkgs,
            ...
          }:
          let
            inherit (config.users) primaryUser;
          in
          {
            nixpkgs = nixpkgsConfig;
            home-manager.useGlobalPkgs = true;
            home-manager.useUserPackages = true;
            home-manager.backupFileExtension = "backup";
            users.users.${primaryUser.username} = {
              home =
                if pkgs.stdenv.isDarwin then "/Users/${primaryUser.username}" else "/home/${primaryUser.username}";
              isNormalUser = true;
              isSystemUser = false;
              initialPassword = "helloworld";
              extraGroups = [ "wheel" ];
              shell = pkgs.zsh;
            };
            home-manager.users.${primaryUser.username} = {
              nixpkgs = nixpkgsConfig;
              imports =
                attrValues (
                  builtins.removeAttrs self.homeManagerModules [
                    "home-agent-provider-status"
                    "home-wsl"
                  ]
                )
                ++ [ mac-app-util.homeManagerModules.default ];
              home.stateVersion = homeManagerStateVersion;
              home.user-info = config.users.primaryUser;
            };
          }
        )
      ];
    in
    {
      darwinConfigurations = rec {
        bootstrap-arm = makeOverridable darwinSystem {
          system = "aarch64-darwin";
          modules = [
            self.darwinModules.common
            self.darwinModules.darwin-bootstrap
            { nixpkgs = nixpkgsConfig; }
          ];
        };

        mac-runner = darwinSystem {
          system = "aarch64-darwin";
          modules = [
            inputs.gh-runner-local.darwinModules.default
            {
              system.stateVersion = 5;
              programs.gh-runner-local.role = "worker";
            }
          ];
        };

        macbook-personal = darwinSystem {
          system = "aarch64-darwin";
          modules = nixDarwinCommonModules ++ [
            inputs.gh-runner-local.darwinModules.default
            ./system/darwin/host-mac.nix
            {
              programs.gh-runner-local = {
                role = "hybrid";
                operator = primaryUserInfo.hosts.macbook-personal.username;
              };
              users.primaryUser = {
                username = primaryUserInfo.hosts.macbook-personal.username;
                fullName = primaryUserInfo.baseline.identity.fullName;
              };
              developer = developerFor "macbook-personal";
              home-manager.sharedModules = [
                {
                  modules.dev.node.enable = true;
                  developer = developerFor "macbook-personal";
                }
              ];
            }
          ];
        };

        macbook-work = darwinSystem {
          system = "aarch64-darwin";
          modules = nixDarwinCommonModules ++ [
            ./system/darwin/host-mac.nix
            {
              users.primaryUser = {
                username = primaryUserInfo.hosts.macbook-work.username;
                fullName = primaryUserInfo.baseline.identity.fullName;
              };
              developer = developerFor "macbook-work";
              home-manager.sharedModules = [
                {
                  modules.dev.node.enable = true;
                  developer = developerFor "macbook-work";
                }
              ];
            }
          ];
        };
      };

      homeConfigurations = {
        macbook-work = home-manager.lib.homeManagerConfiguration {
          pkgs = import inputs.nixpkgs {
            system = "aarch64-darwin";
            inherit (nixpkgsConfig) config overlays;
          };
          extraSpecialArgs.profileInstallation = "work";
          modules = [
            self.homeManagerModules.home-developer-profiles
            self.homeManagerModules.home-peer-sync
            ./modules/home/upgrade-registry.nix
            ./modules/home/agents/agent-tools/contextforge
            ./home/work-mac.nix
            { developer = developerFor "macbook-work"; }
          ];
        };
        wsl-debian-personal = home-manager.lib.homeManagerConfiguration {
          pkgs = import inputs.nixpkgs {
            system = "x86_64-linux";
            inherit (nixpkgsConfig) config overlays;
          };
          modules =
            attrValues (
              builtins.removeAttrs self.homeManagerModules [
                "home-agent-provider-status"
                "home-wsl"
              ]
            )
            ++ singleton (
              { config, pkgs, ... }:
              {
                home.username = primaryUserInfo.hosts.wsl-debian-personal.username;
                home.homeDirectory = primaryUserInfo.hosts.wsl-debian-personal.homeDirectory;
                home.stateVersion = homeManagerStateVersion;
                home.user-info = {
                  username = primaryUserInfo.hosts.wsl-debian-personal.username;
                  fullName = primaryUserInfo.baseline.identity.fullName;
                };
                developer = developerFor "wsl-debian-personal";
                imports = [ self.homeManagerModules.home-wsl ];
                modules.dev.node.enable = true;
                home.sessionVariables = {
                  LD_LIBRARY_PATH = "/usr/lib/wsl/lib:${pkgs.onnxruntime}/lib:$LD_LIBRARY_PATH";
                  PKG_CONFIG_PATH = "${pkgs.openssl.dev}/lib/pkgconfig:${pkgs.onnxruntime.dev}/lib/pkgconfig:$PKG_CONFIG_PATH";
                  ORT_STRATEGY = "system";
                  ORT_PREFER_DYNAMIC_LINK = "true";
                  ORT_LIB_PATH = "${pkgs.onnxruntime}/lib";
                  ORT_LIB_LOCATION = "${pkgs.onnxruntime}/lib";
                  PROTOC = "${pkgs.protobuf}/bin/protoc";
                };
                programs.contextforge.windows_dev.workspace_root = "${config.home.homeDirectory}/projects/yourmood.ai/workshop";

                # codex: skip tests on WSL to avoid flaky upstream suite
                programs.codex.package = pkgs.codex.overrideAttrs (old: {
                  doCheck = false;
                });
              }
            );
        };
      };

      defaultPackage.x86_64-linux = self.homeConfigurations.wsl-debian-personal.activationPackage;

      darwinModules = {
        common = import ./system/common.nix;
        packages = import ./system/packages.nix;

        darwin-bootstrap = import ./system/darwin/bootstrap.nix;
        darwin-packages = import ./system/darwin/packages.nix;
        darwin-system = import ./system/darwin/system.nix;
        darwin-homebrew = import ./system/darwin/homebrew.nix;

        users-primaryUser = import ./modules/users.nix;
      };

      checks = forAllSystems (
        system:
        {
          savior = import ./modules/home/agents/orchestration/savior/check.nix {
            pkgs = import inputs.nixpkgs { inherit system; };
            home_config =
              if system == "aarch64-darwin" then
                self.darwinConfigurations.macbook-personal.config.home-manager.users.${primaryUserInfo.hosts.macbook-personal.username}
              else
                self.homeConfigurations.wsl-debian-personal.config;
          };
          wsl-policy = import ./home/wsl/check.nix {
            pkgs = import inputs.nixpkgs { inherit system; };
            home_manager = inputs.home-manager;
          };
          agent-mux = import ./modules/home/agents/orchestration/agent-mux/check.nix {
            pkgs = import inputs.nixpkgs { inherit system; };
          };
          agent-permissions = import ./modules/developer/permissions-check.nix {
            pkgs = import inputs.nixpkgs { inherit system; };
          };
          developer-profiles = import ./modules/developer/profiles-check.nix {
            pkgs = import inputs.nixpkgs { inherit system; };
            home_config =
              if system == "aarch64-darwin" then
                (self.darwinConfigurations.macbook-personal.extendModules {
                  modules = [
                    { home-manager.sharedModules = [ ./modules/developer/profile-fixture.nix ]; }
                  ];
                }).config.home-manager.users.${primaryUserInfo.hosts.macbook-personal.username}
              else
                (self.homeConfigurations.wsl-debian-personal.extendModules {
                  modules = [ ./modules/developer/profile-fixture.nix ];
                }).config;
          };
          claude-mcp = import ./modules/developer/mcp-check.nix {
            pkgs = import inputs.nixpkgs { inherit system; };
            home_config =
              if system == "aarch64-darwin" then
                self.darwinConfigurations.macbook-personal.config.home-manager.users.${primaryUserInfo.hosts.macbook-personal.username}
              else
                self.homeConfigurations.wsl-debian-personal.config;
          };
          git-signing = import ./modules/home/vcs/git/check.nix {
            pkgs = import inputs.nixpkgs { inherit system; };
          };
          shell-commands = import ./modules/home/terminal/shell/check.nix {
            pkgs = import inputs.nixpkgs { inherit system; };
            home_config =
              if system == "aarch64-darwin" then
                self.darwinConfigurations.macbook-personal.config.home-manager.users.${primaryUserInfo.hosts.macbook-personal.username}
              else
                self.homeConfigurations.wsl-debian-personal.config;
          };
          theme = import ./home/theme-check.nix {
            pkgs = import inputs.nixpkgs { inherit system; };
            flake_inputs = inputs;
            home_manager_modules = self.homeManagerModules;
            home_config =
              if system == "aarch64-darwin" then
                self.darwinConfigurations.macbook-personal.config.home-manager.users.${primaryUserInfo.hosts.macbook-personal.username}
              else
                self.homeConfigurations.wsl-debian-personal.config;
          };
          agent-prompts = import ./modules/home/agents/orchestration/agent-prompts/check.nix {
            pkgs = import inputs.nixpkgs { inherit system; };
            prompts_src = inputs.prompts;
          };
          hold-up = import ./modules/home/agents/orchestration/hold-up/check.nix {
            pkgs = import inputs.nixpkgs { inherit system; };
            hold_up_src = inputs.hold-up;
          };
          whip-it = import ./modules/home/agents/orchestration/whip-it/check.nix {
            pkgs = import inputs.nixpkgs { inherit system; };
            whip_it_src = inputs.whip-it;
          };
          drive-mcp = import ./modules/home/agents/agent-tools/drive-mcp/check.nix {
            pkgs = import inputs.nixpkgs { inherit system; };
          };
          contextforge =
            let
              pkgs = import inputs.nixpkgs {
                inherit system;
                inherit (nixpkgsConfig) config overlays;
              };
            in
            import ./modules/home/agents/agent-tools/contextforge/check.nix {
              inherit pkgs;
              home_config =
                if system == "aarch64-darwin" then
                  self.darwinConfigurations.macbook-personal.config.home-manager.users.${primaryUserInfo.hosts.macbook-personal.username}
                else
                  self.homeConfigurations.wsl-debian-personal.config;
              gateway_venv = pkgs.contextforge-gateway-env;
            };
          upgrade-catalog = import ./modules/home/upgrade-catalog-check.nix {
            pkgs = import inputs.nixpkgs { inherit system; };
            catalog = self.upgradeCatalog.${system};
            repo_root = self;
          };
          ava-mcp = inputs.ava-mcp.checks.${system}.tests;
          flake-audit =
            let
              pkgs = import inputs.nixpkgs { inherit system; };
            in
            pkgs.runCommand "flake-audit-tests" { nativeBuildInputs = [ pkgs.python3 ]; } ''
              python3 -m unittest discover -s ${./scripts/flake-audit} -p 'test_*.py' -v
              touch "$out"
            '';
        }
        // optionalAttrs (system == "aarch64-darwin") {
          work-profiles =
            let
              pkgs = import inputs.nixpkgs { inherit system; };
              work = self.homeConfigurations.macbook-work.config;
            in
            assert builtins.attrNames work.developer.resolvedProfiles == [ "work" ];
            assert work.developer.resolvedProfiles.work.identity.signingKey == null;
            pkgs.runCommand "work-profile-contract" { } ''
              export HOME="$TMPDIR/home" DEVELOPER_PROFILE=personal
              router="${work.home.path}/bin/profile-router"
              profile="${work.home.path}/bin/profile"
              mkdir -p "$HOME/projects/yourmood.ai" "$HOME/projects/personal"
              cd "$HOME"
              test "$("$router" --list-profiles)" = work
              test "$("$router" --show-profile)" = work
              test "$("$profile")" = work
              test "$("$profile" --show)" = work
              test "$("$profile" --list)" = work
              test "$("$router" printenv CLAUDE_CONFIG_DIR)" = "$HOME/.config/claude-secondary"
              for dir in projects/*; do
                if (cd "$dir" && "$router" --show-profile); then exit 1; fi
                if (cd "$dir" && "$profile"); then exit 1; fi
              done
              touch "$out"
            '';
          darwin-policy = import ./system/darwin/check.nix {
            pkgs = import inputs.nixpkgs { inherit system; };
            darwin_config = self.darwinConfigurations.macbook-personal.config;
            bootstrap_config = self.darwinConfigurations.bootstrap-arm.config;
          };
        }
      );

      homeManagerModules = {
        home-config-files = import ./home/config-files.nix;
        home-fonts = import ./home/fonts.nix;
        home-theme = import ./home/theme.nix;
        home-theme-upstream = inputs.theme.homeManagerModules.default;
        home-demo =
          { config, pkgs, ... }:
          {
            imports = [ inputs.demo.homeManagerModules.default ];
            programs.terminal-demos.settings = {
              font = config.ext.fonts.monospace_family;
              annotation = if pkgs.stdenv.isDarwin then "local" else "manual";
            };
          };
        home-wsl = import ./home/wsl.nix;

        # AI Agents & MCP Ecosystem
        home-agent-claude = import ./modules/home/agents/core/claude;
        home-agent-savior = import ./modules/home/agents/orchestration/savior;
        home-agent-codex = import ./modules/home/agents/core/codex;
        home-agent-agy = import ./modules/home/agents/core/agy;
        home-agent-opencode = import ./modules/home/agents/core/opencode;
        home-agent-prompts = import ./modules/home/agents/orchestration/agent-prompts {
          prompts_src = inputs.prompts;
        };
        home-agent-skills = import ./modules/home/agents/orchestration/agent-skills;
        home-agent-hold-up = import ./modules/home/agents/orchestration/hold-up {
          hold_up_src = inputs.hold-up;
        };
        home-agent-whip-it = import ./modules/home/agents/orchestration/whip-it {
          whip_it_src = inputs.whip-it;
        };
        home-agent-provider-status = self.homeManagerModules.home-agent-hold-up;
        home-agent-continuous = import ./modules/home/agents/orchestration/continuous-agent;
        home-agent-mux = import ./modules/home/agents/orchestration/agent-mux;
        home-agent-disk-monitor = import ./modules/home/agents/orchestration/disk-monitor;
        home-agent-tools = import ./modules/home/agents/agent-tools;
        home-agent-local-ai = import ./modules/home/agents/local-ai;

        # Editors
        home-editor-neovim = import ./modules/home/editor/neovim;
        home-editor-code = import ./modules/home/editor/code;

        # Security & Identity
        home-security-gpg = import ./modules/home/security/gpg;
        home-security-ssh = import ./modules/home/security/ssh;
        home-peer-sync =
          { pkgs, ... }:
          {
            home.packages = [ self.packages.${pkgs.stdenv.hostPlatform.system}.peer-sync ];
          };
        home-security-smartcard = import ./modules/home/security/smartcard;
        home-security-credentials = import ./modules/home/security/credentials;
        home-security-audit = import ./modules/home/security/audit;

        # Languages
        home-lang-rust = import ./modules/home/languages/rust;
        home-lang-go = import ./modules/home/languages/go;
        home-lang-python = import ./modules/home/languages/python;
        home-lang-node = import ./modules/home/languages/node;
        home-lang-elixir = import ./modules/home/languages/elixir;
        home-lang-ruby = import ./modules/home/languages/ruby;
        home-lang-java = import ./modules/home/languages/java;

        # Terminal, Cloud, VCS, Hardware
        home-terminal-tmux = import ./modules/home/terminal/tmux;
        home-terminal-shell = import ./modules/home/terminal/shell;
        home-terminal-navigation = import ./modules/home/terminal/navigation;
        home-cloud-aws = import ./modules/home/cloud/aws;
        home-cloud-infra = import ./modules/home/cloud/infra;
        home-cloud-containers = import ./modules/home/cloud/containers;
        home-vcs-git = import ./modules/home/vcs/git;
        home-hardware-karabiner = import ./modules/home/hardware/karabiner;

        # Developer Profile Engine & Upgrade Registry
        home-developer-profiles = import ./modules/home/developer/profiles.nix;
        home-upgrade-registry = import ./modules/home/upgrade-registry.nix;

        home-user-info =
          { lib, ... }:
          {
            options.home.user-info =
              (self.darwinModules.users-primaryUser {
                inherit lib;
              }).options.users.primaryUser;
          };
      };

      upgradeCatalog = forAllSystems (
        system:
        if system == "aarch64-darwin" then
          self.darwinConfigurations.macbook-personal.config.home-manager.users.${primaryUserInfo.hosts.macbook-personal.username}.upgrade.targets
        else
          self.homeConfigurations.wsl-debian-personal.config.upgrade.targets
      );

      overlays = (import ./overlays) // {
        ava-mcp = inputs.ava-mcp.overlays.default;
        rust-overlay = inputs.rust-overlay.overlays.default;
        pkgs-unstable = _: prev: {
          pkgs-unstable = import inputs.nixpkgs-unstable {
            inherit (prev.stdenv.hostPlatform) system;
            inherit (nixpkgsConfig) config;
          };
        };
        contextforge-gateway = import ./overlays/contextforge-gateway.nix {
          inherit (inputs) uv2nix pyproject-nix pyproject-build-systems;
        };
      };
      formatter = forAllSystems (
        system:
        let
          pkgs = import inputs.nixpkgs { inherit system; };
        in
        pkgs.writeShellScriptBin "nixfmt" ''
          has_files=false
          skip_default_files=false
          expect_val=false
          after_dd=false

          for arg in "$@"; do
            if [ "$expect_val" = true ]; then
              expect_val=false
              continue
            fi
            if [ "$after_dd" = true ]; then
              has_files=true
              break
            fi
            case "$arg" in
              --)
                after_dd=true
                ;;
              -\?|--help|-V|--version|--numeric-version|-f|--filename|--filename=*)
                skip_default_files=true
                if [ "$arg" = "-f" ] || [ "$arg" = "--filename" ]; then
                  expect_val=true
                fi
                ;;
              -w|--width|--indent)
                expect_val=true
                ;;
              -w*|--width=*|--indent=*)
                ;;
              -)
                has_files=true
                ;;
              -*)
                ;;
              *)
                has_files=true
                break
                ;;
            esac
          done

          if [ "$has_files" = false ] && [ "$skip_default_files" = false ]; then
            mapfile -t files < <(${pkgs.git}/bin/git ls-files '*.nix')
            if [ "''${#files[@]}" -eq 0 ]; then
              exit 0
            fi
            exec ${pkgs.nixfmt-rfc-style}/bin/nixfmt "$@" "''${files[@]}"
          else
            exec ${pkgs.nixfmt-rfc-style}/bin/nixfmt "$@"
          fi
        ''
      );

      packages = forAllSystems (
        system:
        let
          pkgs = import inputs.nixpkgs {
            inherit system;
            inherit (nixpkgsConfig) config overlays;
          };
          work = primaryUserInfo.profiles.work;
          homeRelative = inputs.nixpkgs.lib.removePrefix "~/";
          history.default = {
            folder = homeRelative (builtins.head work.pathPrefixes);
            directory = homeRelative work.agents.claude.configDir;
          };
        in
        {
          peer-sync = pkgs.writeShellScriptBin "peer-sync" ''
            export PEER_SYNC_HISTORY=${pkgs.lib.escapeShellArg (builtins.toJSON history)}
            exec ${inputs.peer-sync.packages.${system}.default}/bin/peer-sync "$@"
          '';
          savior =
            if system == "aarch64-darwin" then
              self.darwinConfigurations.macbook-personal.config.home-manager.users.${primaryUserInfo.hosts.macbook-personal.username}.programs.savior.package
            else
              self.homeConfigurations.wsl-debian-personal.config.programs.savior.package;
          flake-audit = pkgs.writeShellApplication {
            name = "flake-audit";
            runtimeInputs = [ pkgs.python3 ];
            text = ''
              exec python3 "${./scripts/flake-audit/flake_audit.py}" "$@"
            '';
          };
          inherit (pkgs)
            codex
            agy
            claude
            harness2
            niro
            ;
        }
      );
    };
}
