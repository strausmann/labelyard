# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Guards for renovate.json: what may merge by itself and which pins Renovate reads.

Limit: these tests read the configuration; they do not run Renovate. The custom manager
test translates the JavaScript named groups to Python and therefore only holds for the
plain regex syntax the file uses.
"""

from __future__ import annotations

import fnmatch
import json
import re
import subprocess
from pathlib import Path
from typing import Any

import pytest

pytestmark = pytest.mark.repo_guard

REPO_ROOT = Path(__file__).resolve().parents[3]
CONFIG: dict[str, Any] = json.loads((REPO_ROOT / "renovate.json").read_text(encoding="utf-8"))
RULES: list[dict[str, Any]] = CONFIG["packageRules"]


def _codeowners_owners(path: str) -> list[str]:
    """Owners of a repository path: the last matching CODEOWNERS line wins.

    Covers the pattern forms the file uses: `*`, an anchored file, an anchored
    directory with a trailing slash and an anchored glob.
    """
    owners: list[str] = []
    text = (REPO_ROOT / ".github" / "CODEOWNERS").read_text(encoding="utf-8")
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        pattern, *line_owners = line.split()
        if pattern == "*":
            hit = True
        elif pattern.endswith("/"):
            hit = ("/" + path).startswith(pattern)
        else:
            hit = fnmatch.fnmatchcase("/" + path, pattern)
        if hit:
            owners = line_owners
    return owners


def _automerge_rules() -> list[tuple[int, dict[str, Any]]]:
    return [(i, r) for i, r in enumerate(RULES) if r.get("automerge") is True]


def test_renovate_is_the_only_dependency_bot() -> None:
    assert not (REPO_ROOT / ".github" / "dependabot.yml").exists()
    assert not (REPO_ROOT / ".github" / "workflows" / "dependabot-auto-merge.yml").exists()
    assert (REPO_ROOT / ".github" / "workflows" / "renovate.yml").is_file()


def test_only_the_default_branch_is_updated() -> None:
    assert "baseBranchPatterns" not in CONFIG
    assert "baseBranches" not in CONFIG


def test_managers_and_no_ignored_paths() -> None:
    assert {"dockerfile", "github-actions", "npm", "pep621"} <= set(CONFIG["enabledManagers"])
    assert "ignorePaths" not in CONFIG


def test_waiting_time_and_security_exception() -> None:
    assert CONFIG["minimumReleaseAge"] == "14 days"
    assert CONFIG["vulnerabilityAlerts"]["minimumReleaseAge"] is None
    assert CONFIG["osvVulnerabilityAlerts"] is True
    assert not any("minimumReleaseAge" in r for r in RULES)


def test_automerge_only_patch_and_minor_of_files_without_owner() -> None:
    assert "automerge" not in CONFIG
    assert CONFIG["platformAutomerge"] is False, "the rulesets do not require every check"
    assert not any("automerge" in preset.lower() for preset in CONFIG["extends"])
    rules = _automerge_rules()
    assert rules
    for _, rule in rules:
        assert set(rule["matchUpdateTypes"]) <= {"patch", "minor"}
        assert rule["matchManagers"]
        assert rule["matchFileNames"]
        for name in rule["matchFileNames"]:
            assert (REPO_ROOT / name).is_file(), name
            assert _codeowners_owners(name) == [], name
    assert _codeowners_owners(".github/release-tools/package.json") == ["@strausmann"]
    assert _codeowners_owners("backend/Dockerfile") == ["@strausmann"]


def test_majors_never_merge_by_themselves() -> None:
    majors = [
        i
        for i, r in enumerate(RULES)
        if r.get("matchUpdateTypes") == ["major"] and r.get("automerge") is False
    ]
    assert majors
    assert majors[-1] > max(i for i, _ in _automerge_rules())
    assert CONFIG["lockFileMaintenance"]["automerge"] is False


def test_capped_dependencies_never_merge_by_themselves() -> None:
    pyproject = (REPO_ROOT / "backend" / "pyproject.toml").read_text(encoding="utf-8")
    capped = set(re.findall(r'^\s*"([A-Za-z0-9_-]+)>=[0-9.]+,<', pyproject, re.MULTILINE))
    assert capped
    held = [
        i
        for i, r in enumerate(RULES)
        if r.get("automerge") is False and capped <= set(r.get("matchPackageNames", []))
    ]
    assert held, f"no rule holds back {sorted(capped)}"
    assert held[-1] > max(i for i, _ in _automerge_rules())


def test_commit_types_give_the_right_release() -> None:
    """Ordinary updates release nothing; a security fix of a shipped dependency does."""
    default = next(i for i, r in enumerate(RULES) if r.get("matchFileNames") == ["**"])
    assert RULES[default]["semanticCommitType"] == "chore"
    fixes = [(i, r) for i, r in enumerate(RULES) if r.get("semanticCommitType") == "fix"]
    assert len(fixes) == 1
    index, rule = fixes[0]
    assert index > default
    assert rule["matchJsonata"] == ["isVulnerabilityAlert = true"]
    assert rule["matchFileNames"] == ["backend/pyproject.toml", "frontend/package.json"]


def _tracked_files() -> list[str]:
    out = subprocess.run(
        ["git", "ls-files"], cwd=REPO_ROOT, capture_output=True, check=True, text=True
    )
    return out.stdout.splitlines()


def test_every_custom_manager_finds_its_pin_in_every_file() -> None:
    """A pin that changes its spelling would otherwise silently stop being updated."""
    tracked = _tracked_files()
    for manager in CONFIG["customManagers"]:
        matchers = [re.compile(s.replace("(?<", "(?P<")) for s in manager["matchStrings"]]
        for pattern in manager["managerFilePatterns"]:
            selector = re.compile(pattern.strip("/"))
            files = [f for f in tracked if selector.search(f)]
            assert files, pattern
            if pattern.endswith(r"[^/]+\.yml$/"):
                # One pattern over all workflows: at least one of them holds the pin.
                files = [
                    f
                    for f in files
                    if any(m.search((REPO_ROOT / f).read_text(encoding="utf-8")) for m in matchers)
                ]
                assert files, manager["description"]
            for name in files:
                text = (REPO_ROOT / name).read_text(encoding="utf-8")
                for matcher in matchers:
                    assert matcher.search(text), f"{name}: {matcher.pattern}"
