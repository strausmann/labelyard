# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The ``kept_label`` content type (1.9.0 P5b, #551, Task 4).

Every exhaustive ``match`` on :class:`ContentType` has a Kept case, a Kept label needs its facts
and not a QR payload (a bare-code label prints without an address), and an import of the schema
modules works whichever of ``app.schemas`` and ``app.integrations`` comes first.
"""

from __future__ import annotations

import subprocess
import sys

import pytest
from app.integrations.kept.label import build_kept_facts
from app.printer_backends.exceptions import ContentTypeDataMismatchError
from app.schemas.content_type import ContentType, has_qr, is_spool_label, spool_kind
from app.schemas.kept_style import KeptStyle
from app.schemas.label_data import LabelData
from app.services.layout_engine import REQUIRED_FIELDS, LayoutEngine
from app.services.ql_layout import _fields

_FACTS = build_kept_facts(
    "thing",
    name="Cordless drill",
    brand="Acme",
    model="DR-18",
    place_path=["Garage", "Shelf 2"],
    code="3FHT9Z",
    style=KeptStyle.KEPT,
    orientation=None,
)


def test_the_member_exists_and_is_neither_a_spool_label_nor_a_plain_qr_type() -> None:
    assert ContentType("kept_label") is ContentType.KEPT_LABEL
    assert ContentType.KEPT_LABEL.value == "kept_label"
    assert spool_kind(ContentType.KEPT_LABEL) is None
    assert not is_spool_label(ContentType.KEPT_LABEL)
    # a Kept label may print the bare code without an address: it does not demand a QR payload
    assert not has_qr(ContentType.KEPT_LABEL)


def test_kept_label_requires_the_facts_and_not_a_qr_payload() -> None:
    assert REQUIRED_FIELDS[ContentType.KEPT_LABEL] == ("kept",)
    engine = LayoutEngine()
    engine._validate_data(
        ContentType.KEPT_LABEL, LabelData(source_app="kept", qr_payload=None, kept=_FACTS)
    )
    with pytest.raises(ContentTypeDataMismatchError) as caught:
        engine._validate_data(
            ContentType.KEPT_LABEL, LabelData(source_app="kept", qr_payload="https://k.example")
        )
    assert caught.value.missing_fields == ("kept",)


def test_every_content_type_match_has_a_kept_case() -> None:
    """``spool_kind``, the QL text layout and the engine's dispatch all name the new member.

    A ``MatchError`` (or a silent fall-through returning ``None`` from the engine) would mean a
    branch that does not know the type; mypy ``--strict`` rejects the missing case as well.
    """
    data = LabelData(source_app="kept", kept=_FACTS)
    assert spool_kind(ContentType.KEPT_LABEL) is None
    with pytest.raises(ValueError, match="no QL text layout"):
        _fields(ContentType.KEPT_LABEL, data, 3)
    # the engine dispatches the type before its geometry lookup; the facts alone carry no
    # address, so the variants that carry one answer a data mismatch (the print paths ask first)
    for tape_mm in (24, 62):
        with pytest.raises(ContentTypeDataMismatchError) as caught:
            LayoutEngine().render(tape_mm, ContentType.KEPT_LABEL, data)
        assert caught.value.missing_fields == ("qr_payload",)
    addressed = data.model_copy(update={"qr_payload": "https://k.example.invalid/l/K7D2QX"})
    assert LayoutEngine().render(62, ContentType.KEPT_LABEL, addressed).width == 696


def test_the_schema_modules_import_in_either_order() -> None:
    """``app.integrations`` runs plugin discovery on import; a schema must not need it first."""
    for first in ("app.schemas.label_data", "app.integrations.kept.plugin", "app.main"):
        result = subprocess.run(
            [sys.executable, "-I", "-c", f"import {first}; import app.schemas.label_data"],
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        assert result.returncode == 0, (first, result.stderr[-800:])
