# WSL 2 configuration review

## Decision

Keep Debian with standalone Home Manager. Manage Windows host settings and
Debian root settings through explicit, backed-up operations. Use mirrored
networking with Windows firewall, Hyper-V firewall, DNS tunneling and proxy
integration. Budget one-third of host RAM and half its logical processors;
do not copy workstation-specific limits. See [the rollout](../docs/wsl.md).

## Public references

| Source | Adopt | Decline |
| --- | --- | --- |
| [kachick/dotfiles](https://github.com/kachick/dotfiles/tree/0b43530d3592db8c9f17084be5d516d4c95c747f), `home-manager/wsl.nix` and Windows configuration | Explicit WSL module boundary and separate Windows settings | Fixed hardware limits and kernel/cgroup flags without measured need |
| [user3301/dotfiles](https://github.com/user3301/dotfiles/tree/1beff6a970a4f842680b1604340b01bbff7514e6), `hosts/nixos-wsl/configuration.nix` | Explicit default user and deliberate service startup | Destructive container cleanup and NixOS-specific plumbing on Debian |
| [nix-community/NixOS-WSL](https://github.com/nix-community/NixOS-WSL/blob/b0fdca8b1dd85a060ac50b562b50bfc14257b12a/modules/wsl-conf.nix) | Native systemd, generated DNS, explicit interoperability | A distribution migration or importing a NixOS module into standalone Home Manager |
| [khangvum/nixos-wsl](https://github.com/khangvum/nixos-wsl/blob/7bac7665277ea3741e24e231cd1da229315b3a3b/system/wsl.nix) | WSL-specific integration kept separate from generic Linux | Docker Desktop assumptions and host-specific tuning |

These repositories are design examples, not security authorities. Pinned
snapshots document the reviewed versions, not ongoing endorsement of their heads.

## Authoritative contracts

[Microsoft's configuration reference](https://learn.microsoft.com/en-us/windows/wsl/wsl-config)
defines global `.wslconfig`, distro-local `/etc/wsl.conf`, the restart requirement,
native systemd, mirrored networking and experimental memory reclaim placement.
The implementation preserves unrelated entries and rejects ambiguous duplicates.
It removes obsolete wrong-section entries rather than silently maintaining them.

[Microsoft's networking guide](https://learn.microsoft.com/en-us/windows/wsl/networking)
supports mirrored networking for closer Windows integration, including VPN and
localhost behavior. Sharing interfaces does not bypass firewall policy. NAT is
an explicit fallback profile when environment testing establishes a need.

[Microsoft's USB guide](https://learn.microsoft.com/en-us/windows/wsl/connect-usb)
separates privileged sharing from ordinary attachment, documents the installed
firewall rule, and states that attached devices are accessible to other WSL 2
distributions. The named distro is not an isolation guarantee.
[usbipd automation](https://github.com/dorssel/usbipd-win/wiki/Automation)
provides structured `usbipd state` for device selection; localized human tables
are unsuitable. An explicitly selected complete instance identity is resolved to
its current bus ID on each run. No first-reader heuristic remains.

## Critique and verification limits

The previous activation coupled user deployment to machine configuration,
broad exclusions and an elevated task referencing user-writable code. Explicit
operations and protected task code enforce the privilege boundary. Matching
configuration files alone cannot prove DNS, firewall effectiveness, restart
completion, device ownership, or availability. Inspection reports unknown where
it cannot establish those properties, and runtime rollout checks remain required.

Resource fractions are a user-selected Windows-first policy, not a benchmark
result. Gradual reclaim should be measured against actual workloads before
further tuning. Sparse conversion, automatic compaction, blanket exclusions,
custom kernel flags and aggressive service removal add operational risk without
evidence of benefit here and are excluded from default setup.
