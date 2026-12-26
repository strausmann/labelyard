# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Guards for the supply-chain and injection hardening of the workflows (#405).

* Every ``uses:`` that is not a local ``./`` action is pinned to a 40-hex commit SHA with a
  ``# vX.Y.Z`` comment naming the release the SHA belongs to (first-party ``actions/*`` included).
* The licence marker of ``release.yml`` is written and checked, and nothing else.

What Renovate may merge by itself is guarded in ``test_renovate_config.py``.

Limit: the pin test reads the text of the workflow files line by line; it cannot tell whether the
SHA really is the commit of the commented tag (that is checked once with ``gh api`` when pinning).
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.repo_guard

REPO = Path(__file__).resolve().parents[3]
WORKFLOWS = sorted((REPO / ".github" / "workflows").glob("*.yml"))
USES_RE = re.compile(r"^\s*(?:-\s+)?uses:\s*(?P<ref>\S+)\s*(?:#\s*(?P<comment>.*))?$")
PINNED_RE = re.compile(r"^[\w.-]+/[\w./-]+@[0-9a-f]{40}$")
VERSION_COMMENT_RE = re.compile(r"^v\d+\.\d+\.\d+(?![\w.])")
LICENCE_MARKER = "<!-- labelyard:licence-changes -->"


def _uses_lines(path: Path) -> list[tuple[int, str, str | None]]:
    found: list[tuple[int, str, str | None]] = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        match = USES_RE.match(line)
        if match and not match.group("ref").startswith("./"):
            found.append((number, match.group("ref"), match.group("comment")))
    return found


def test_workflow_files_are_found() -> None:
    assert WORKFLOWS, "no workflow files found; the glob is wrong"


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda p: p.name)
def test_every_action_is_pinned_by_sha(path: Path) -> None:
    problems = []
    for number, ref, comment in _uses_lines(path):
        if not PINNED_RE.match(ref):
            problems.append(f"{path.name}:{number}: {ref} is not pinned to a 40-hex SHA")
        elif not comment or not VERSION_COMMENT_RE.match(comment.strip()):
            problems.append(f"{path.name}:{number}: {ref} lacks a '# vX.Y.Z' comment")
    assert not problems, "\n".join(problems)


def test_release_yml_licence_marker_is_unique() -> None:
    text = (REPO / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    # Audit run 31, R31-4: the workflow never searches the notes for the marker; the tool
    # writes it once and only counts it right before the section at the end of the notes.
    assert LICENCE_MARKER not in text
    assert "grep -q '^## Licence changes'" not in text
    tool = (REPO / "scripts" / "licence_snapshot.py").read_text(encoding="utf-8")
    assert tool.count(LICENCE_MARKER) == 1, "one constant in the tool"
