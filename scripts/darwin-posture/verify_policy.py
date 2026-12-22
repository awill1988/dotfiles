"""Validate security boundaries in the evaluated host and generated activation."""

import json
import shlex
import sys
import plistlib
import re


def generated_writes(script, scope, primary_user):
    tokens = shlex.split(script, comments=True)
    if scope == "system":
        assert (
            "sudo" not in tokens and "launchctl" not in tokens
        ), "system defaults routed to another identity"
    writes = {}
    for index, token in enumerate(tokens[:-4]):
        if token != "defaults" or tokens[index + 1] != "write":
            continue
        if scope == "user":
            assert tokens[index - 2 : index] == [
                f"--user={primary_user}",
                "--",
            ], "wrong preference user"
        domain, key, payload = tokens[index + 2 : index + 5]
        domain = "NSGlobalDomain" if domain == "-g" else domain
        value = plistlib.loads(payload.encode())
        assert (domain, key) not in writes, "duplicate preference write"
        writes[domain, key] = value
    return writes


def require_writes(actual, expected):
    for domain, values in expected.items():
        for key, value in values.items():
            if value is None:
                continue
            assert (domain, key) in actual, f"missing write: {domain}/{key}"
            observed = actual[domain, key]
            assert (
                type(observed) is type(value) and observed == value
            ), f"wrong typed value: {domain}/{key}"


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
    updates = defaults["CustomSystemPreferences"][
        "/Library/Preferences/com.apple.SoftwareUpdate"
    ]
    for key in (
        "AutomaticCheckEnabled",
        "AutomaticDownload",
        "ConfigDataInstall",
        "CriticalUpdateInstall",
    ):
        assert updates[key] is True, f"update delivery disabled: {key}"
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

    user_values = {
        "NSGlobalDomain": defaults["NSGlobalDomain"],
        "com.apple.LaunchServices": defaults["LaunchServices"],
        "com.apple.screensaver": defaults["screensaver"],
        "com.apple.finder": defaults["finder"],
        "com.apple.dock": defaults["dock"],
    }
    system_values = {
        "/Library/Preferences/com.apple.loginwindow": defaults["loginwindow"],
        "/Library/Preferences/com.apple.SoftwareUpdate": dict(
            defaults["SoftwareUpdate"]
        ),
    }
    for domain, values in defaults["CustomSystemPreferences"].items():
        system_values.setdefault(domain, {}).update(values)
    require_writes(
        generated_writes(policy["user_defaults"], "user", policy["primary_user"]),
        user_values,
    )
    require_writes(
        generated_writes(policy["system_defaults"], "system", policy["primary_user"]),
        system_values,
    )
    network = shlex.split(policy["networking"], comments=True)
    calls = [
        network[i + 1 : i + 3]
        for i, word in enumerate(network)
        if word == "/usr/libexec/ApplicationFirewall/socketfilterfw"
    ]
    assert sorted(calls) == sorted(
        [
            ["--setglobalstate", "on"],
            ["--setstealthmode", "on"],
            ["--setblockall", "off"],
            ["--setallowsigned", "on"],
            ["--setallowsignedapp", "off"],
        ]
    ), "wrong firewall operations"
    power = shlex.split(policy["power"], comments=True)
    index = power.index("/usr/bin/pmset")
    assert power[index + 1 : index + 4] == [
        "-a",
        "displaysleep",
        "5",
    ], "missing finite idle timer"
    assert re.search(
        r"\S*/python3\s+\S*/native\.py\s+disable-ssh(?:\s|$)", policy["services"]
    ), "missing SSH enforcement"


if __name__ == "__main__":
    with open(sys.argv[1]) as source:
        verify(json.load(source))
    print("darwin policy contracts passed")
