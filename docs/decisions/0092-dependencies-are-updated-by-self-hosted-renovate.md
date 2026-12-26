<!--
SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
SPDX-License-Identifier: AGPL-3.0-or-later
-->

# 0092 — Dependencies are updated by self-hosted Renovate

- **Status:** Accepted
- **Date:** 2026-12-25
- **Deciders:** Björn Strausmann
- **Decision labels:** D83
- **Applies to:** `renovate.json`, `.github/workflows/renovate.yml`, `.github/CODEOWNERS`, dependency commits
- **Related:** 0008, 0025, 0031, 0042

## Decision

1. Renovate, run by a workflow of this repository as a GitHub App, is the only dependency updater. Dependabot alerts stay on, Dependabot updates stay off.
2. An update waits 14 days after its publication; a security fix does not wait.
3. Renovate merges by itself only patch and minor updates of manifests without a code owner, and only with every check green. Major updates are always merged by a person.
4. Updates are `chore(deps)` or `ci(deps)` and release nothing; a security fix of a shipped dependency is `fix(deps)` and releases a patch.
5. Renovate updates the default branch only; milestone branches get the updates through the milestone sync.

## Context

The maintainer's other projects use Renovate. Dependabot could not read the pinned tools in the Dockerfile and the workflows, and it had no waiting time.

## Rejected alternatives

- Keep Dependabot: no custom pins, no waiting time, a second tool to maintain.
- The hosted Renovate app: the other projects run their own job.
- Renovate with a personal access token: acts as a person instead of as an app.

## Consequences

- The app credentials are a prerequisite of the repository; without them the job ends with a notice and no updates arrive.
- A security fix of a shipped dependency causes a patch release.

## Enforced by

- `backend/tests/unit/test_renovate_config.py`

## Revisit when

- The rulesets require every check, or Python gets a lock file.

## References

- #562
