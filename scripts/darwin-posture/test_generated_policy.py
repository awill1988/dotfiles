"""Mutation tests use the real evaluated policy supplied by the Nix check."""

import copy
import json
import re
import sys

from verify_policy import verify


def reject_mutations(policy):
    mutations = (
        ("user_defaults", lambda text: text.replace("--user=", "--user=other", 1)),
        (
            "system_defaults",
            lambda text: text.replace(
                "defaults write", "sudo --user=other -- defaults write", 1
            ),
        ),
        (
            "user_defaults",
            lambda text: text.replace("<integer>0</integer>", "<false/>"),
        ),
        ("user_defaults", lambda text: text.replace("LSQuarantine", "WrongDomainKey")),
        (
            "user_defaults",
            lambda text: re.sub(r"<true\s*/>", "<false/>", text, count=1),
        ),
        (
            "user_defaults",
            lambda text: text.replace("askForPasswordDelay", "omittedGrace"),
        ),
        (
            "user_defaults",
            lambda text: text.replace("askForPassword", "missingAuthentication", 1),
        ),
        ("user_defaults", lambda text: ""),
        (
            "user_defaults",
            lambda text: text.replace("com.apple.screensaver", "com.example.wrong"),
        ),
        (
            "user_defaults",
            lambda text: text.replace("<integer>0</integer>", "<integer>999</integer>"),
        ),
        (
            "networking",
            lambda text: text.replace("--setglobalstate on", "--setglobalstate off"),
        ),
        ("power", lambda text: text.replace("displaysleep 5", "displaysleep 0")),
        ("services", lambda text: text.replace("disable-ssh", "omitted-ssh")),
        (
            "system_defaults",
            lambda text: text.replace("AutomaticDownload", "omittedDownload"),
        ),
    )
    for field, change in mutations:
        mutated = copy.deepcopy(policy)
        mutated[field] = change(mutated[field])
        assert mutated[field] != policy[field], f"mutation did not apply: {field}"
        try:
            verify(mutated)
        except (AssertionError, ValueError):
            continue
        raise AssertionError(f"insecure generated activation accepted: {field}")


if __name__ == "__main__":
    with open(sys.argv[1]) as source:
        policy = json.load(source)
    verify(policy)
    reject_mutations(policy)
    print("generated activation mutations rejected")
