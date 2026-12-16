# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The label of a Kept item, built the same way for the lookup and the webhook.

(1.9.0 P5a, #489, spec section 8.2.) The plugin reads the lines from Kept's API, the webhook from
its payload; both call :func:`build_kept_label` and :func:`label_defaults_for`, so one rule
serves the lookup, the print dialog and the webhook.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Final

from app.integrations.kept.lines import (
    Kind,
    container_lines,
    fit_content_type,
    line_map,
    line_sources,
    place_lines,
    thing_lines,
)
from app.integrations.links import SettingsLike, stored_code_link
from app.schemas.kept_label import KeptLabelPayload
from app.schemas.label_data import LabelDefaults, LabelSource
from app.schemas.print_request import QR_PAYLOAD_MAX, RawLabelData
from app.settings_store.registry import KEPT_LABEL_MEDIUM, SETTINGS, kept_label_key

#: The step Kept writes for a thing outside any place: ``pathOf`` names the Unplaced area with
#: this literal (kept apps/server/src/tools/output.ts:25, ``stepName``); payload.test.ts:212-213
#: shows a loose thing's path as ``['Home', 'Unplaced']``. That is the only signal the payload
#: carries (no flag), so the step is recognised by this exact text. Kept writes this literal in
#: English and never localises it (tools/output.ts:25), and the webhook payload has no
#: ``isUnplaced`` flag (the lookup, which reads Kept's API, uses that flag instead).
UNPLACED_STEP: Final = "Unplaced"


def place_path_of(path: Sequence[str], kind: Kind | None = None) -> list[str]:
    """The place steps of a payload path: its first element is the location's name and goes.

    For a thing or container a final ``Unplaced`` step goes too: the item is in no place, so its
    label has no "In ..." line and prints with two lines (spec 8.2).
    """
    steps = list(path[1:])
    if kind in ("thing", "container") and steps and steps[-1] == UNPLACED_STEP:
        steps.pop()
    return steps


def kept_lines(
    kind: Kind,
    *,
    name: str,
    brand: str | None,
    model: str | None,
    place_path: Sequence[str],
    code: str | None,
) -> tuple[str, str, str]:
    """The three lines of an item of ``kind`` (line 1 the name, line 3 ``Kept <code>``)."""
    if kind == "place":
        return place_lines(name, place_path, code)
    if kind == "container":
        return container_lines(name, brand, model, code)
    brand_model = " ".join(part for part in (brand, model) if part)
    return thing_lines(name, brand_model, place_path, code)


def build_kept_label(
    kind: Kind, lines: tuple[str, str, str], *, qr_payload: str | None
) -> RawLabelData:
    """The label fields of ``lines`` plus the QR payload: the one place both feeders build them.

    A QR payload longer than the label data accepts (:data:`QR_PAYLOAD_MAX`) is dropped: such a
    code could not be printed anyway, and the lookup must not raise because of a long address.
    """
    if qr_payload is not None and len(qr_payload) > QR_PAYLOAD_MAX:
        qr_payload = None
    return RawLabelData(**line_map(kind).apply(lines), qr_payload=qr_payload)


def label_defaults_for(
    store: SettingsLike | None, kind: Kind, lines: tuple[str, str, str]
) -> LabelDefaults:
    """The print format of ``kind`` from the settings: one rule, no copy in the client.

    The content type follows the lines the item has (:func:`fit_content_type`): a container
    without brand and model has two. An admin who asked for fewer lines than the item has keeps
    the setting.
    """

    def setting(field: str) -> Any:
        key = kept_label_key(kind, field)
        return store.get(key) if store is not None else SETTINGS[key].default

    return LabelDefaults(
        content_type=fit_content_type(str(setting("content_type")), lines),
        layout_preset=str(setting("layout_preset")),
        orientation=str(setting("orientation")),
        copies=int(setting("copies")),
        medium=KEPT_LABEL_MEDIUM,
        sources=tuple(
            LabelSource(line=n, source=o, value=v) for n, o, v in line_sources(kind, lines)
        ),
        note="place_left_off" if kind == "container" else None,
        kind=kind,
    )


def decision_content_type(
    layout: dict[str, Any] | None, lines: tuple[str, str, str], defaults: LabelDefaults
) -> str:
    """The content type a decision prints with: its layout, else the kind's default, fitted.

    One rule for the executor and the rule tester's preview, so they cannot show different types.
    """
    wanted = layout.get("content_type") if layout else None
    return fit_content_type(wanted if isinstance(wanted, str) else defaults.content_type, lines)


def label_from_payload(
    payload: KeptLabelPayload, *, store: SettingsLike | None
) -> tuple[RawLabelData, tuple[str, str, str]]:
    """The label of a delivery, and its lines. Nothing is looked up.

    The QR payload is the item's ``/l/<code>`` under the web address (``None`` without one);
    the payload's ``label_url`` is never read (spec 8.3).
    """
    lines = kept_lines(
        payload.kind,
        name=payload.name,
        brand=payload.details.brand,
        model=payload.details.model,
        place_path=place_path_of(payload.path, payload.kind),
        code=payload.short_code,
    )
    qr = stored_code_link("kept", payload.short_code, store)
    return build_kept_label(payload.kind, lines, qr_payload=qr), lines


def properties_of(payload: KeptLabelPayload) -> dict[str, Any]:
    """The rule properties of a delivery (spec 8.5).

    ``kind`` and ``copies`` are always there. ``type``, ``place_kind`` and ``location`` are
    left out when the payload has none (empty text counts as none): a missing property never
    matches. ``tags`` and ``params`` are always present, as joined text that is ``""`` when
    there are none, so "is not set" matches an untagged item or a delivery without params
    (spec 8.1) and ``contains`` does not.
    """
    details = payload.details
    location = payload.location.name if payload.location else None
    optional = {
        "type": details.type,
        "place_kind": details.place_kind,
        "location": location,
    }
    return {
        "kind": payload.kind,
        **{name: value for name, value in optional.items() if value},
        "tags": ", ".join(details.tags),
        "copies": payload.copies,
        "params": "; ".join(f"{n}={v}" for n, v in payload.params.items()),
    }
