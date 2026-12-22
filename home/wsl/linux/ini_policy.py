"""Strict INI edits preserve unrelated lines and refuse ambiguous input."""

import re


def patch_ini(text, changes, removals=()):
    newline = "\r\n" if "\r\n" in text else "\n"
    lines = text.splitlines()
    sections = {}
    keys = {}
    section = None
    for index, line in enumerate(lines):
        clean = line.strip()
        if not clean or clean.startswith(("#", ";")):
            continue
        match = re.fullmatch(r"\[([^\]]+)\]", clean)
        if match:
            section = match[1].lower()
            if section in sections:
                raise ValueError(f"duplicate section: {section}")
            sections[section] = index
            continue
        match = re.fullmatch(r"\s*([^=\s]+)\s*=\s*(.*?)\s*", line)
        if section is None or not match:
            raise ValueError(f"invalid INI line {index + 1}")
        identity = section, match[1].lower()
        if identity in keys:
            raise ValueError(f"duplicate key: {identity}")
        keys[identity] = index

    targets = {
        (section.lower(), key.lower()): str(value)
        for section, values in changes.items()
        for key, value in values.items()
    }
    removed = {(section.lower(), key.lower()) for section, key in removals}
    for identity, index in keys.items():
        if identity in removed:
            lines[index] = None
        elif identity in targets:
            value = targets.pop(identity)
            prefix = lines[index].split("=", 1)[0]
            comment = re.search(r"(\s+[#;].*)$", lines[index])
            lines[index] = prefix + "=" + value + (comment[1] if comment else "")
    for section, values in changes.items():
        missing = [
            (key, targets[(section.lower(), key.lower())])
            for key in values
            if (section.lower(), key.lower()) in targets
        ]
        if not missing:
            continue
        heading = next(
            (
                index
                for index, line in enumerate(lines)
                if line is not None and line.strip().lower() == f"[{section.lower()}]"
            ),
            None,
        )
        if heading is None:
            if lines and lines[-1] != "":
                lines.append("")
            lines.extend(
                [f"[{section}]", *(f"{key}={value}" for key, value in missing)]
            )
        else:
            end = next(
                (
                    index
                    for index in range(heading + 1, len(lines))
                    if lines[index] is not None and lines[index].strip().startswith("[")
                ),
                len(lines),
            )
            lines[end:end] = [f"{key}={value}" for key, value in missing]
    return newline.join(line for line in lines if line is not None) + newline


def read_ini(text):
    # Reuse strict validation before exposing values to posture checks.
    patch_ini(text, {})
    values = {}
    section = None
    for line in text.splitlines():
        clean = line.strip()
        if clean.startswith("["):
            section = clean[1:-1].lower()
        elif section and clean and not clean.startswith(("#", ";")):
            key, value = clean.split("=", 1)
            values[section, key.strip().lower()] = re.split(
                r"\s+[#;]", value, maxsplit=1
            )[0].strip()
    return values
