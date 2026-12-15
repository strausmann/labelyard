# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Phase 1i CA-1: Tests für entfernte drucker-spezifische Settings-Felder.

Die 9 Felder (ql820_host, ql820_port, pt750w_host, pt750w_port,
printer_backend, printer_model, printer_discover_via_snmp,
printer_snmp_community, printer_queue_timeout_s) wurden aus Settings entfernt.
Diese Datei dokumentiert dass sie NICHT mehr vorhanden sind.

Hinweis zu extra="forbid" in pydantic-settings:
  extra="forbid" verhindert das direkte Übergeben alter Felder als Kwargs
  (z.B. Settings(pt750w_host="x") → ValidationError). Unbekannte Env-Vars
  (LABELYARD_PT750W_HOST) werden von pydantic-settings hingegen SILENTLY
  ignoriert — das ist pydantic-settings v2 Standardverhalten. Die Felder
  existieren einfach nicht mehr auf dem Settings-Objekt.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from tests.helpers.settings import make_settings


def test_removed_fields_raise_on_direct_kwarg_printer_backend() -> None:
    """CA-1: printer_backend als Kwarg → ValidationError wegen extra=forbid."""
    with pytest.raises(ValidationError, match="extra_forbidden"):
        make_settings(printer_backend="mock")


def test_removed_pt750w_host_raises_as_kwarg() -> None:
    """CA-1: pt750w_host als Kwarg → ValidationError wegen extra=forbid."""
    with pytest.raises(ValidationError, match="extra_forbidden"):
        make_settings(pt750w_host="192.0.2.1")


def test_removed_ql820_host_raises_as_kwarg() -> None:
    """CA-1: ql820_host als Kwarg → ValidationError wegen extra=forbid."""
    with pytest.raises(ValidationError, match="extra_forbidden"):
        make_settings(ql820_host="192.0.2.2")


def test_removed_fields_not_on_settings_object(monkeypatch: pytest.MonkeyPatch) -> None:
    """CA-1: Env-Var gesetzt aber Feld existiert nicht mehr auf Settings.

    pydantic-settings ignoriert unbekannte Env-Vars silently (kein Raise).
    Das Feld ist schlicht nicht mehr vorhanden.
    """
    monkeypatch.setenv("LABELYARD_PT750W_HOST", "192.0.2.1")
    s = make_settings()
    assert not hasattr(s, "pt750w_host"), "pt750w_host darf nicht auf Settings existieren"
    assert not hasattr(s, "printer_backend"), "printer_backend darf nicht auf Settings existieren"
    assert not hasattr(s, "printer_model"), "printer_model darf nicht auf Settings existieren"
