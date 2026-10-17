"""Evaluation-only checks for item separation; never rewrites user answers."""

import re


def atomic_item_check(answer, items):
    matches = {item["label"]: [] for item in items}
    merged, unlisted = [], []
    for number, line in enumerate(answer.splitlines(), 1):
        labels = [item["label"] for item in items if all(
            re.search(pattern, line, re.I) for pattern in item["patterns"]
        )]
        if not labels:
            continue
        if not re.match(r"^\s*(?:[•*-]\s+|\d+[.)]\s+)", line):
            unlisted.append({"line": number, "items": labels})
            continue
        for label in labels:
            matches[label].append(number)
        if len(labels) > 1:
            merged.append({"line": number, "items": labels})
    missing = [label for label, lines in matches.items() if not lines]
    duplicate = [label for label, lines in matches.items() if len(lines) > 1]
    return dict(passed=not (missing or merged or unlisted or duplicate), missingItems=missing,
                mergedItems=merged, unlistedItems=unlisted, duplicateItems=duplicate,
                itemLineNumbers=matches)
