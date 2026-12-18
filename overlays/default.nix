{
  blender-mcp = import ./blender-mcp.nix;
  cf2tf = import ./cf2tf.nix;
  claude = import ./claude.nix;
  codex = import ./codex.nix;
  drawio-mcp = import ./drawio-mcp.nix;
  fivetran-mcp-server = import ./fivetran-mcp-server.nix;
  opencode = import ./opencode.nix;
  agy = import ./agy.nix;
  github-mcp-server = import ./github-mcp-server.nix;
  harness2 = import ./harness2.nix;
  hunyuan3d-2 = import ./hunyuan3d-2.nix;
  mtkclient = import ./mtkclient.nix;
  niro = import ./niro.nix;
  libsecret = final: prev: {
    libsecret = prev.libsecret.override { withIntrospection = false; };
  };
  erlang-no-wx =
    final: prev:
    let
      erlang_28_no_wx = prev.beam.interpreters.erlang_28.override { wxGTK32 = null; };
      beamPackages_28_no_wx = prev.beam.packagesWith erlang_28_no_wx;
    in
    {
      erlang_28 = erlang_28_no_wx;
      beam = prev.beam // {
        packages = prev.beam.packages // {
          erlang_28 = beamPackages_28_no_wx;
        };
      };
    };
  rustup = import ./rustup.nix;
  temporal-mcp = import ./temporal-mcp.nix;
  worktrunk = import ./worktrunk.nix;
  python-mcp = final: prev: {
    pythonPackagesExtensions = prev.pythonPackagesExtensions ++ [
      (python-final: python-prev: {
        mcp = python-prev.mcp.overridePythonAttrs (old: {
          # mcp 1.15.0 stdio_client only catches anyio.ClosedResourceError;
          # on darwin, anyio's asyncio StreamWriterWrapper.send() lets
          # ConnectionResetError/BrokenPipeError escape the TaskGroup when the
          # child exits before drain() completes (e.g. test_stdio_client_bad_path).
          postPatch = (old.postPatch or "") + ''
            substituteInPlace src/mcp/client/stdio/__init__.py \
              --replace-fail \
                "except anyio.ClosedResourceError:" \
                "except (anyio.ClosedResourceError, BrokenPipeError, ConnectionResetError):"
          '';
        });
      })
    ];
  };
}
