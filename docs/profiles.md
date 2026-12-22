# Profile configuration

Edit [`userinfo.nix`](../userinfo.nix) to configure a machine or identity.
Keep passwords, tokens, and private keys in the configured credential stores.
The file declares identity and routing policy; it does not provision accounts.

## Fields

| Field | Purpose |
| --- | --- |
| `baseline` | Shared identity, environment, and tool defaults |
| `profiles.<name>` | Profile identity, directory prefixes, tool settings, and optional parent profile |
| `hosts.<target>` | OS username, home directory, platform, primary profile, and profile overrides |
| `folderOverrides.<path>` | Directory-specific configuration and optional inherited profile |

Update existing records rather than copying an entire example configuration.
For example, a profile can override its email and routing prefixes:

```nix
profiles.personal = {
  identity.email = "you@example.com";
  pathPrefixes = [ "~/projects/personal" ];
};
```

For a different machine, update the corresponding host's `username`,
`homeDirectory`, and `system`. The flake selects named hosts explicitly;
adding a host record alone does not create a flake output. Also review the
host's system configuration and package inventory before activating it.

## Resolution

Profile values merge baseline defaults, optional inherited profiles, the chosen
profile, and host-specific overrides. The router matches folder overrides and
profile directory prefixes by longest prefix, then applies directory-specific
values. Its result controls identity, selected clients, settings directories,
and configured environment variables.

```mermaid
flowchart LR
  baseline[Baseline] --> parent[Optional parent profiles]
  parent --> profile[Selected profile]
  profile --> host[Host profile overrides]
  host --> folder[Directory overrides]
```

Routing and tool invocation are separate from declaring a profile:

```mermaid
sequenceDiagram
  participant Shell
  participant Router as profile-router
  participant Config as Resolved configuration
  participant Tool as Configured tool wrapper
  Shell->>Router: current directory and environment defaults
  Router->>Config: select matching profile and directory overrides
  Config-->>Router: identity, client, paths, and environment
  Router-->>Shell: routed environment
  Shell->>Tool: invoke under selected profile
```

```mermaid
stateDiagram-v2
  [*] --> Declared: edit userinfo.nix
  Declared --> Evaluated: evaluate and build target
  Evaluated --> Installed: activate reviewed generation
  Installed --> Selected: directory match or explicit profile selection
  Selected --> Installed: change directory or selection
  Installed --> Declared: change configuration
```

`direnv` configuration can use `use_profile <name>` for explicit project
selection. Verify the routed Git identity, client configuration directory,
`AWS_PROFILE`, and `AWS_REGION` before accessing a profile's services. A routing
change does not grant access to another account or permit substituting clients.

Run `nix flake check` and build the affected target after editing. Use the
[platform activation procedure](../README.md#platform-activation--permissions)
to install the reviewed generation.
