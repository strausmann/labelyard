# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The audit line logs only constants for the fields of a write (1.9.0 P4, #151, CodeQL
py/clear-text-logging): a known field name becomes its word from a fixed table, an unknown name
is not logged, and no value ever reaches the line."""

from __future__ import annotations

import logging

import pytest
from app.asn.audit import AUDIT_LOGGER, audit

# Invented; built at runtime from a fake pattern, so no secret-shaped literal sits in the file.
SECRET = "tok-canary-" + "".join(["9f3a", "7c1e", "5b2d", "4a60"]) + "-invented"


def test_known_field_names_are_logged_sorted_by_their_fixed_words(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger=AUDIT_LOGGER)
    audit("connection changed", actor="a", connection="c", fields={"token", "name", "padding"})
    assert "fields=name,padding,token" in caplog.text


def test_an_unknown_name_never_reaches_the_line(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger=AUDIT_LOGGER)
    audit(
        "connection changed",
        actor="a",
        connection="c",
        fields={"name", f"evil\nfake {SECRET}", SECRET, "x=y"},
    )
    assert "fields=name " in caplog.text
    assert SECRET not in caplog.text and "evil" not in caplog.text and "x=y" not in caplog.text
    assert len(caplog.records) == 1 and "\n" not in caplog.records[0].getMessage()


def test_only_unknown_names_leave_no_fields_part(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger=AUDIT_LOGGER)
    audit("series changed", actor="a", connection="c", fields=[SECRET])
    assert "fields=" not in caplog.text and SECRET not in caplog.text
