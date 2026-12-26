// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

/* commitlint enforces Conventional Commits at PR/CI time. */

module.exports = {
  extends: ['@commitlint/config-conventional'],
  rules: {
    'type-enum': [
      2,
      'always',
      [
        'feat',
        'fix',
        'perf',
        'docs',
        'style',
        'refactor',
        'test',
        'chore',
        'ci',
        'build',
        'revert',
      ],
    ],
    'scope-enum': [
      1,
      'always',
      [
        'printer-backends',
        'printer-models',
        'printers',
        'ql',
        'print',
        'sheets',
        'queue',
        'status',
        'api',
        'ui',
        'webhook',
        'docker',
        'ci',
        'examples',
        'docs',
        'integration',
        'pwa',
        'security',
        'release',
        'deps',
        'deps-dev',
        'config',
        'settings',
        'auth',
        'events',
        'web',
        'decisions',
        'integrations',
        'plans',
        'license',
        'spoolman',
        'calibration',
        'paperless',
        'asn',
      ],
    ],
    'subject-case': [2, 'never', ['upper-case', 'pascal-case', 'start-case']],
    'subject-empty': [2, 'never'],
    'subject-full-stop': [2, 'never', '.'],
    // 120 instead of the conventional-commits default of 100. Titles of dependency
    // update pull requests (long package names, digests, security suffixes) can
    // exceed 100 characters. 120 keeps the bound tight enough to discourage
    // rambling subjects while accommodating the tooling reality.
    'header-max-length': [2, 'always', 120],
  },
};
