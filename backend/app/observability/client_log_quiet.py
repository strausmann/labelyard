# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Keep the HTTP client libraries from writing upstream URLs into the log (ADR 0068, 0078).

httpx logs ``HTTP Request: GET <full url>`` at INFO and httpcore logs host and port at DEBUG.
For an integration client that is an upstream address and path in a log line, whatever level
the deployment sets on the root logger. The two loggers are held at WARNING once, at app
start, so the effect is visible in one place and not a side effect of importing a module.
"""

from __future__ import annotations

import logging

CLIENT_LOGGERS = ("httpx", "httpcore")


def install_client_log_quiet() -> None:
    for name in CLIENT_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)
