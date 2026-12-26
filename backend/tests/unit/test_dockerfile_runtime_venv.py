# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The runtime venv must not carry pip, setuptools or wheel (#332).

pip bundles a vendored setuptools/pkg_resources 70.3.0 (CVE-2025-47273), which image scanners
report against ``/opt/venv``. The hub imports none of the three at runtime, so the builder stage
uninstalls them. This checks the TEXT of ``backend/Dockerfile``: the uninstall exists, comes after
the last install into the venv and before the licence report (so ``backend.json`` matches the
venv), and the runtime stage takes the venv from the builder without reinstalling anything.
A text check cannot prove the built image; the build was inspected by hand (``pip list`` and
``importlib.metadata`` inside the image) and scanned with Trivy.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

DOCKERFILE = Path(__file__).resolve().parents[2] / "Dockerfile"
TEXT = DOCKERFILE.read_text(encoding="utf-8")


def test_builder_uninstalls_pip_setuptools_and_wheel() -> None:
    match = re.search(r"^RUN pip uninstall -y (.+)$", TEXT, re.MULTILINE)
    assert match, "the builder stage must uninstall the build tooling from /opt/venv"
    assert {"pip", "setuptools", "wheel"} <= set(match.group(1).split())


def test_uninstall_runs_after_the_last_venv_install_and_before_the_licence_report() -> None:
    uninstall = TEXT.index("RUN pip uninstall -y")
    last_install = TEXT.rindex("pip install --no-deps --force-reinstall .")
    licence_report = TEXT.index("/opt/licence/licence_report.py")
    assert last_install < uninstall < licence_report


def test_runtime_stage_installs_nothing_into_the_venv() -> None:
    runtime = TEXT.split("AS runtime", 1)[1]
    assert "COPY --from=builder --chown=hub:hub /opt/venv /opt/venv" in runtime
    assert not re.search(r"\bpip\s+install\b", runtime)


def test_runtime_stage_removes_the_base_image_pip_before_the_user_switch() -> None:
    runtime = TEXT.split("AS runtime", 1)[1]
    match = re.search(r"^RUN /usr/local/bin/python -m pip uninstall -y (.+?) \\$", runtime, re.M)
    assert match, "the runtime stage must uninstall the base image's pip"
    assert {"pip", "setuptools", "wheel"} <= set(match.group(1).split())
    assert runtime.index("pip uninstall") < runtime.index("\nUSER hub")


def _run_commands(stage: str) -> list[list[list[str]]]:
    """The stage's ``RUN`` instructions, each as its shell commands, each as words.

    Comment lines inside a continued instruction are dropped, as Docker does.
    """
    code = "\n".join(line for line in stage.splitlines() if not line.lstrip().startswith("#"))
    joined = re.sub(r"\\[ \t]*\n", " ", code)
    return [
        [command.split() for command in re.split(r"&&|\|\||;", line[len("RUN ") :])]
        for line in joined.splitlines()
        if line.startswith("RUN ")
    ]


def _assert_runtime_apt_step(dockerfile: str) -> None:
    runtime = dockerfile.split("AS runtime", 1)[1]
    steps = [
        run for run in _run_commands(runtime) if any(command[:1] == ["apt-get"] for command in run)
    ]
    assert len(steps) == 1, "the runtime stage must have one apt-get RUN step"
    commands = steps[0]
    upgrade = ["apt-get", "upgrade", "-y"]
    assert upgrade in commands, "the runtime apt step must upgrade installed packages"
    installs = [i for i, command in enumerate(commands) if command[:2] == ["apt-get", "install"]]
    assert installs, "the runtime apt step must install the runtime packages"
    for i in installs:
        assert "--no-install-recommends" in commands[i], " ".join(commands[i])
    assert commands.index(["apt-get", "update"]) < commands.index(upgrade) < installs[0]
    assert installs[-1] < commands.index(["rm", "-rf", "/var/lib/apt/lists/*"])
    assert installs[-1] < commands.index(["apt-get", "clean"])


def test_runtime_stage_applies_debian_security_updates() -> None:
    """The runtime apt step upgrades the base image's packages before installing ours.

    The floating base tag lags behind ``bookworm-security`` (util-linux, glibc, pam, zstd were
    reported as fixable). ``apt-get upgrade`` picks the fixes up at build time; the install keeps
    ``--no-install-recommends`` and the apt lists are removed afterwards.
    """
    _assert_runtime_apt_step(TEXT)


_STEP = (
    "FROM x AS runtime\n"
    "RUN apt-get update \\\n"
    "    && apt-get upgrade -y \\\n"
    "    && apt-get install -y --no-install-recommends curl \\\n"
    "    && rm -rf /var/lib/apt/lists/* \\\n"
    "    && apt-get clean\n"
)


@pytest.mark.parametrize(
    "wrong",
    [
        pytest.param(
            _STEP.replace(" \\\n    && apt-get clean\n", "\n")
            + "RUN echo done \\\n    && apt-get clean\n",
            id="clean-in-another-run",
        ),
        pytest.param(
            _STEP.replace("install -y --no-install-recommends curl", "install -y curl").replace(
                "upgrade -y", "upgrade -y --no-install-recommends"
            ),
            id="flag-on-another-command",
        ),
        pytest.param(
            _STEP.replace(
                "    && rm -rf",
                "    && apt-get install -y git \\\n    && rm -rf",
            ),
            id="second-install-without-flag",
        ),
    ],
)
def test_apt_step_guard_rejects_a_wrong_dockerfile(wrong: str) -> None:
    with pytest.raises(AssertionError):
        _assert_runtime_apt_step(wrong)


def test_apt_step_guard_accepts_the_minimal_step_with_a_comment_line() -> None:
    _assert_runtime_apt_step(_STEP.replace("    && rm", "    # tidy up\n    && rm"))
