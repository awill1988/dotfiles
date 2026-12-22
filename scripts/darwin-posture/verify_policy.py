"""Validate security boundaries in the evaluated host and generated activation."""

import json
import shlex
import sys


def verify(policy):
    assert policy["trusted_users"] == ["root"], "host grants non-root daemon trust"
    assert policy["bootstrap_trusted_users"] == [
        "root"
    ], "bootstrap grants non-root daemon trust"
    assert policy["require_signatures"], "binary-cache signatures are not required"
    assert not policy["optimise_store"], "Darwin store optimisation exclusion regressed"
    assert policy["firewall"]["enable"] and policy["firewall"]["enableStealthMode"]
    assert not policy["firewall"][
        "allowSignedApp"
    ], "downloaded apps bypass incoming approval"
    assert not policy["firewall"][
        "blockAllIncoming"
    ], "application exceptions cannot support LAN development"
    assert policy["ssh"] is False, "inbound SSH remains unmanaged or enabled"

    defaults = policy["defaults"]
    assert defaults["LaunchServices"]["LSQuarantine"]
    assert defaults["screensaver"]["askForPassword"]
    assert defaults["screensaver"]["askForPasswordDelay"] == 0
    assert defaults["loginwindow"]["GuestEnabled"] is False
    assert defaults["SoftwareUpdate"]["AutomaticallyInstallMacOSUpdates"]
    assert defaults["NSGlobalDomain"]["NSDocumentSaveNewDocumentsToCloud"] is False

    brew = policy["brew_activation"]
    assert (
        not brew["autoUpdate"] and not brew["upgrade"]
    ), "activation mutates installed versions"
    assert brew["cleanup"] == "none", "activation removes undeclared packages"
    environment = dict(
        line.split("=", 1) for line in policy["brew_environment"].splitlines()
    )
    assert environment["HOMEBREW_NO_ANALYTICS"] == "1"
    assert environment["HOMEBREW_SYSTEM_ENV_TAKES_PRIORITY"] == "1"

    # Ensure native defaults target the primary user rather than root's home.
    # Plist arguments span lines; tokenise the complete shell fragment.
    tokens = shlex.split(policy["user_defaults"], comments=True)
    commands = [
        index
        for index, token in enumerate(tokens[:-1])
        if token == "defaults" and tokens[index + 1] == "write"
    ]
    assert commands, "no generated per-user defaults"
    for index in commands:
        assert tokens[index - 2 : index] == [f"--user={policy['primary_user']}", "--"]
    assert "LSQuarantine" in tokens
    assert "askForPasswordDelay" in tokens


if __name__ == "__main__":
    with open(sys.argv[1]) as source:
        verify(json.load(source))
    print("darwin policy contracts passed")
