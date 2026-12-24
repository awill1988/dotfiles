{
  pkgs,
  home_config,
  gateway_venv,
}:
let
  gatewayEnv = home_config.xdg.configFile."contextforge/gateway.env".source;
  isDarwin = if pkgs.stdenv.isDarwin then "1" else "0";
in
pkgs.runCommand "contextforge-contracts"
  {
    nativeBuildInputs = [
      pkgs.python3
      pkgs.bash
      pkgs.jq
    ];
    CONTEXTFORGE_GATEWAY_ENV = "${gatewayEnv}";
    CONTEXTFORGE_IS_DARWIN = isDarwin;
    CONTEXTFORGE_SERVERS_CONFIG = "${home_config.xdg.configFile."contextforge/mcp-servers.toml".source
    }";
    SSL_CERT_FILE = "${pkgs.cacert}/etc/ssl/certs/ca-bundle.crt";
  }
  ''
    python3 ${./.}/test_gateway_helpers.py -v

    "${gateway_venv}/bin/python" ${./.}/test_profile_access.py -v
    "${gateway_venv}/bin/python" ${./.}/test_profile_runtime.py -v

    # Verify vendored plugins import cleanly inside the uv2nix gateway virtualenv
    # and that every key in gateway.env is recognized by mcpgateway.config.Settings
    # (or consumed by the gateway/plugin launcher).
    "${gateway_venv}/bin/python" - "${gatewayEnv}" "${./plugins/cached_tool_result.py}" "${./plugins/response_cache_by_prompt.py}" <<'PY'
    import importlib.util
    import pathlib
    import sys

    from cpex.framework.settings import PluginsSettings
    from mcpgateway.config import Settings

    env_path = pathlib.Path(sys.argv[1])
    plugin_paths = [pathlib.Path(p) for p in sys.argv[2:]]

    # 1. Import vendored plugins against the target virtualenv dependencies.
    for p in plugin_paths:
        spec = importlib.util.spec_from_file_location(p.stem, p)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[p.stem] = mod
        spec.loader.exec_module(mod)

    # 2. Verify gateway.env parses into Settings + PluginsSettings and honors expected _meta limits.
    allowed_wrapper_only = {
        "OTEL_SDK_DISABLED",
        "OTEL_TRACES_EXPORTER",
        "OTEL_METRICS_EXPORTER",
        "OTEL_LOGS_EXPORTER",
        "DO_NOT_TRACK",
    }
    valid_env_names = set()
    for settings_cls in (Settings, PluginsSettings):
        prefix = str((settings_cls.model_config or {}).get("env_prefix") or "").upper()
        for fname, field in settings_cls.model_fields.items():
            valid_env_names.add(f"{prefix}{fname.upper()}")
            if getattr(field, "alias", None):
                valid_env_names.add(str(field.alias).upper())
            val_alias = getattr(field, "validation_alias", None)
            if val_alias is not None:
                for choice in getattr(val_alias, "choices", [val_alias]):
                    valid_env_names.add(str(choice).upper())

    parsed = {}
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        parsed[k.strip()] = v.strip()

    unknown = sorted(k for k in parsed if k not in valid_env_names and k not in allowed_wrapper_only)
    assert not unknown, f"Unrecognized gateway.env keys for mcpgateway.config.Settings: {unknown}"

    assert int(parsed["META_MAX_DEPTH"]) >= 8
    assert int(parsed["META_MAX_KEYS"]) >= 64
    assert int(parsed["META_MAX_BYTES"]) >= 16384
    print("contextforge plugin + Settings schema contract check passed")
    PY

    touch "$out"
  ''
