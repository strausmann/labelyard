# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The label of a Kept item, built the same way for the lookup and the webhook.

(1.9.0 P5a, #489, spec section 8.2.) The plugin reads the lines from Kept's API, the webhook from
its payload; both call :func:`build_kept_label` and :func:`label_defaults_for`, so one rule
serves the lookup, the print dialog and the webhook.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final

from app.inbox.layouts import classic_content_type_of
from app.integrations.kept.codes import fold_short_code
from app.integrations.kept.lines import (
    Kind,
    _bounded,
    _steps,
    container_lines,
    fit_content_type,
    line_map,
    line_sources,
    place_lines,
    thing_lines,
)
from app.integrations.kept.styles import (
    Variant,
    VariantUnavailable,
    medium_for_tape,
    resolve_variant,
)
from app.integrations.links import SettingsLike, stored_code_link
from app.schemas.content_type import ContentType, has_qr
from app.schemas.kept_label import KeptLabelPayload
from app.schemas.kept_style import KeptStyle
from app.schemas.label_data import (
    ClassicLayout,
    KeptFacts,
    KeptLayout,
    LabelData,
    LabelDefaults,
    LabelSource,
)
from app.schemas.label_layout import LabelOrientation
from app.schemas.print_request import QR_PAYLOAD_MAX, RawLabelData
from app.settings_store.registry import KEPT_LABEL_MEDIUM, SETTINGS, kept_label_key

#: The step Kept writes for a thing outside any place: ``pathOf`` names the Unplaced area with
#: this literal (kept apps/server/src/tools/output.ts:25, ``stepName``); payload.test.ts:212-213
#: shows a loose thing's path as ``['Home', 'Unplaced']``. That is the only signal the payload
#: carries (no flag), so the step is recognised by this exact text. Kept writes this literal in
#: English and never localises it (tools/output.ts:25), and the webhook payload has no
#: ``isUnplaced`` flag (the lookup, which reads Kept's API, uses that flag instead).
UNPLACED_STEP: Final = "Unplaced"


#: What the Classic style draws with when nothing was stored: the 1.9.0-rc.2 defaults.
CLASSIC_DEFAULT: Final = ClassicLayout(content_type="qr_three_lines", layout_preset="compact")


@dataclass(frozen=True)
class KeptDefaults:
    """The defaults of a kind at print time: its style and direction, and the content type and
    preset the Classic style would use (spec M11)."""

    style: KeptStyle
    orientation: LabelOrientation | None
    classic: ClassicLayout = CLASSIC_DEFAULT


def place_path_of(path: Sequence[str], kind: Kind | None = None) -> list[str]:
    """The place steps of a payload path: its first element is the location's name and goes.

    For a thing or container a final ``Unplaced`` step goes too: the item is in no place, so its
    label has no path line and prints with two lines (spec 8.2).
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


def generic_kept_lines(
    kind: Kind,
    style: KeptStyle,
    *,
    name: str,
    brand: str | None,
    model: str | None,
    place_path: Sequence[str],
    code: str | None,
) -> tuple[str, str, str]:
    """The lines the generic ``qr_*`` path prints: :func:`kept_lines`, except that a thing of the
    Classic style keeps the rc.2 wording ``In <last step>`` in line 2 (ADR 0091 restates the full
    path for every other style). The Classic renderer draws the same wording from
    :func:`~app.integrations.kept.lines.classic_lines`; this is the one place the generic bridge
    gets it: for an item without facts (a thing whose short ID is still missing) and for a parked
    generic line. The executor draws a Kept label from the facts (``print_form``).
    """
    lines = kept_lines(kind, name=name, brand=brand, model=model, place_path=place_path, code=code)
    if style is KeptStyle.CLASSIC and kind == "thing":
        steps = _steps(place_path)
        where = _bounded(f"In {steps[-1]}") if steps else ""
        return lines[0], where, lines[2]
    return lines


def build_kept_facts(
    kind: Kind,
    *,
    name: str,
    brand: str | None,
    model: str | None,
    place_path: Sequence[str],
    code: str,
    style: KeptStyle,
    orientation: LabelOrientation | None,
    classic: ClassicLayout | None = None,
) -> KeptFacts:
    """The facts of an item of ``kind``: the one place the lookup and the webhook build them.

    A container carries its brand and model cleaned like the P4 label (``container_lines``) and
    no place (left off on purpose); a place carries its path; a thing its full path and no brand
    or model (ADR 0091). ``KeptFacts`` bounds and cleans every text, so nothing here cuts.
    ``style`` and ``orientation`` are the defaults at this moment; a layout replaces them at
    print time (:func:`apply_kept_layout`). ``classic`` is stored as given (the callers pass the
    kind's Classic values when the style is Classic).
    """
    brand_model = container_lines(name, brand, model, code)[1] if kind == "container" else None
    return KeptFacts(
        kind=kind,
        code=code,
        name=name,
        place_path=() if kind == "container" else tuple(place_path),
        brand_model=brand_model,
        style=style,
        orientation=orientation,
        classic=classic,
    )


def _classic_of(
    layout: Mapping[str, Any] | None, style: KeptStyle, defaults: KeptDefaults
) -> ClassicLayout | None:
    """The Classic values that go with ``style``: none for any other style; for Classic the
    layout's ``classic`` block (a missing preset takes the default's), else the defaults'."""
    if style is not KeptStyle.CLASSIC:
        return None
    block = layout.get("classic") if layout is not None else None
    if not isinstance(block, Mapping):
        return defaults.classic
    preset = block.get("layout_preset") or defaults.classic.layout_preset
    return ClassicLayout.model_validate(
        {"content_type": block.get("content_type"), "layout_preset": preset}
    )


_KIND_DIRECTION: Final = object()
"""Marks a layout that names no ``orientation``: the kind's direction stays."""


def apply_kept_layout(
    facts: KeptFacts,
    layout: Mapping[str, Any] | None,
    defaults: KeptDefaults,
) -> KeptFacts:
    """The facts as they print: **the layout wins over the facts** (one rule, every print path).

    A ``kept_style`` layout replaces the style; its ``orientation`` replaces the direction (only an
    explicit ``auto`` is automatic: a layout **without** the key keeps the kind's direction, as
    the layouts the migration wrote for rc.2 rules do); no layout at all prints in the kind's
    ``defaults``; a layout of any other kind (a parked legacy line) or a style this version does
    not know leaves the facts as they are.

    The Classic values (:class:`ClassicLayout`) follow the style: a ``classic`` layout takes its
    ``classic`` block (or the defaults' when it has none), no layout and a Classic default take
    the defaults', any other style drops them.
    """
    if layout is None:
        return facts.model_copy(
            update={
                "style": defaults.style,
                "orientation": defaults.orientation,
                "classic": _classic_of(None, defaults.style, defaults),
            }
        )
    if layout.get("kind") != "kept_style":
        return facts
    try:
        style = KeptStyle(str(layout.get("style")))
        wanted = layout.get("orientation", _KIND_DIRECTION)
        orientation = (
            defaults.orientation
            if wanted is _KIND_DIRECTION
            else None
            if wanted in (None, "auto")
            else LabelOrientation(wanted)
        )
        classic = _classic_of(layout, style, defaults)
    except ValueError:
        return facts
    return facts.model_copy(update={"style": style, "orientation": orientation, "classic": classic})


def build_kept_label(
    kind: Kind,
    lines: tuple[str, str, str],
    *,
    qr_payload: str | None,
    kept: KeptFacts | None = None,
) -> RawLabelData:
    """The label fields of ``lines`` plus the QR payload: the one place both feeders build them.

    A QR payload longer than the label data accepts (:data:`QR_PAYLOAD_MAX`) is dropped: such a
    code could not be printed anyway, and the lookup must not raise because of a long address.
    ``kept`` rides along for the ``kept_label`` content type; the lines stay for the generic
    types and for parked legacy lines.
    """
    if qr_payload is not None and len(qr_payload) > QR_PAYLOAD_MAX:
        qr_payload = None
    return RawLabelData(**line_map(kind).apply(lines), qr_payload=qr_payload, kept=kept)


def _setting(store: SettingsLike | None, kind: Kind, field: str) -> Any:
    """The stored value of one per-kind key; a missing store or no value is the registry default."""
    key = kept_label_key(kind, field)
    value = store.get(key) if store is not None else None
    return SETTINGS[key].default if value is None or value == "" else value


def kept_defaults_of(store: SettingsLike | None, kind: Kind) -> KeptDefaults:
    """The defaults of ``kind`` at print time, read from the settings: its style, its direction
    (``auto`` is ``None``) and the two values the Classic style draws with.

    The one reader of the per-kind keys; the lookup, the webhook and the inbox all go through it.
    """
    wanted = str(_setting(store, kind, "orientation"))
    return KeptDefaults(
        style=KeptStyle(str(_setting(store, kind, "style"))),
        orientation=None if wanted == "auto" else LabelOrientation(wanted),
        classic=ClassicLayout.model_validate(
            {
                "content_type": str(_setting(store, kind, "classic_content_type")),
                "layout_preset": str(_setting(store, kind, "classic_layout_preset")),
            }
        ),
    )


def label_defaults_for(
    store: SettingsLike | None, kind: Kind, lines: tuple[str, str, str], *, has_facts: bool
) -> LabelDefaults:
    """The print format of ``kind`` from the settings: one rule, no copy in the client.

    The Classic content type follows the lines the item has (:func:`fit_content_type`): a
    container without brand and model has two. An admin who asked for fewer lines than the item
    has keeps the setting.
    """
    classic = kept_defaults_of(store, kind).classic
    return LabelDefaults(
        style=str(_setting(store, kind, "style")),
        classic_content_type=fit_content_type(classic.content_type, lines),
        classic_layout_preset=classic.layout_preset or "compact",
        orientation=str(_setting(store, kind, "orientation")),
        copies=int(_setting(store, kind, "copies")),
        medium=KEPT_LABEL_MEDIUM,
        sources=tuple(
            LabelSource(line=n, source=o, value=v) for n, o, v in line_sources(kind, lines)
        ),
        note="place_left_off" if kind == "container" else None,
        kind=kind,
        has_facts=has_facts,
    )


#: The tapes the address check looks at when no tape is known (a QL roll, the QL 29 roll, every
#: P-touch width, and 102 mm, which prints the plain label).
_ALL_TAPES_MM: Final = (62, 29, 102, 24, 18, 12, 9, 6, 4)


def kept_qr_content(variant: Variant, code: str, settings: SettingsLike | None) -> str | None:
    """What the QR code of ``variant`` holds (ADR 0090): the address, the bare code or nothing.

    ``address`` is the item's ``/l/<code>`` under the web address (``None`` while none is set);
    ``short_code`` is the 6-character code folded from ``code``, never text a caller made up
    (``None`` when ``code`` is none); ``none`` has no code at all. The payload's own ``label_url``
    is not an input.
    """
    if variant.qr == "address":
        return stored_code_link("kept", code, settings)
    if variant.qr == "short_code":
        return fold_short_code(code)
    return None


def _kept_needs_address(kept: KeptFacts, tape_mm: int) -> bool:
    medium = medium_for_tape(tape_mm)
    try:
        variant = resolve_variant(kept.style, kept.orientation, kept.kind, medium)
    except VariantUnavailable:
        # QL 102 and the other roll widths draw the plain P4 label: a ``qr_*`` layout (the Classic
        # style stores only ``qr_*`` types, ``ClassicLayout.content_type``), so it has a QR code.
        return True
    # Classic variants are ``address`` too: the generic layout of a ``qr_*`` type draws the address.
    return variant.qr == "address"


def needs_web_address(
    content_type: ContentType, kept: KeptFacts | None, tape_mm: int | None
) -> bool:
    """Whether a label of ``content_type`` on ``tape_mm`` cannot print without a web address.

    For a Kept label this is the variant that prints on the tape: the address (QL 62 and 29,
    P-touch 12 mm and wider, every Classic form that draws a QR code); the bare code on 9 and
    6 mm tape and the text-only 3.5 mm need none. A medium without Kept variants (QL 102) follows
    the plain content type. ``tape_mm=None`` asks whether **any** tape needs it. Every other
    content type follows :func:`has_qr`. A Kept label without facts needs nothing: the renderer
    refuses the missing facts.
    """
    if content_type is not ContentType.KEPT_LABEL:
        return has_qr(content_type)
    if kept is None:
        return False
    if tape_mm is None:
        return any(_kept_needs_address(kept, t) for t in _ALL_TAPES_MM)
    return _kept_needs_address(kept, tape_mm)


def needs_web_address_on_cell(
    content_type: ContentType, kept: KeptFacts | None, *, allow_qr: bool
) -> bool:
    """:func:`needs_web_address` for a sheet cell: every cell form carries the address, and a
    sheet type without QR draws the label as text (no address needed)."""
    if content_type is not ContentType.KEPT_LABEL:
        return allow_qr and has_qr(content_type)
    return kept is not None and allow_qr


def _generic_type(
    layout: Mapping[str, Any] | None, lines: tuple[str, str, str], fallback: str
) -> str:
    """The generic ``qr_*`` content type that draws ``lines``: the layout's own (a stored
    ``content_type`` layout, or Classic's), else ``fallback``, fitted to the lines the item has."""
    return fit_content_type(classic_content_type_of(layout) or fallback, lines)


def decision_content_type(
    layout: Mapping[str, Any] | None,
    lines: tuple[str, str, str],
    defaults: LabelDefaults,
    kept: KeptFacts | None = None,
) -> str:
    """The content type a decision prints with, one rule for the executor and the rule tester.

    A stored ``content_type`` layout prints as stored (fitted to the lines), whatever the facts
    are. Otherwise (a ``kept_style`` layout, or none: the kind's own style) a Kept item with
    facts prints the ``kept_label``; an item **without** facts (a thing whose short ID is still
    pending, a legacy line) prints its generic label from its lines, never a refusal.
    """
    if kept is None or (layout and layout.get("kind") == "content_type"):
        return _generic_type(layout, lines, defaults.classic_content_type)
    return ContentType.KEPT_LABEL.value


def _lines_of(label: RawLabelData | LabelData) -> tuple[str, str, str]:
    """The three lines a label holds, as :meth:`LineMap.apply` collapsed them (empty ones last)."""
    third = label.secondary[0] if label.secondary else ""
    return label.primary_id or "", label.title or "", third


def print_form[L: (RawLabelData, LabelData)](
    layout: Mapping[str, Any] | None, label: L, store: SettingsLike | None
) -> tuple[ContentType, L]:
    """The content type and the label a line or decision with ``layout`` prints: the one place
    the layout wins over the facts on the cart, the sheet, the check and the preview.

    A ``content_type`` layout prints as stored, facts untouched. Any other case (a ``kept_style``
    layout, or none) with facts gives the ``kept_label`` and the facts with the layout (or the
    kind's defaults) applied; without facts it gives the generic label from the lines. A layout of
    an unknown kind or content type raises ``ValueError`` / ``KeyError``: no writer stores one,
    the caller answers a clean refusal.
    """
    kind = layout.get("kind") if layout else None
    if kind == "content_type" and layout is not None:
        return ContentType(layout["content_type"]), label
    if layout and kind != "kept_style":
        raise ValueError("an unknown layout kind")
    kept = label.kept
    if kept is None:
        return ContentType(_generic_type(layout, _lines_of(label), "qr_three_lines")), label
    applied = apply_kept_layout(kept, layout, kept_defaults_of(store, kept.kind))
    return ContentType.KEPT_LABEL, label.model_copy(update={"kept": applied})


def with_kept_layout[L: (RawLabelData, LabelData)](
    label: L, layout: KeptLayout | None, store: SettingsLike | None
) -> L:
    """``label`` with a chosen look applied to its Kept facts: the print dialog's lookup-based
    print and preview, where no stored line carries the layout. No layout, or a label without
    Kept facts, is returned as it is."""
    if layout is None or label.kept is None:
        return label
    applied = apply_kept_layout(
        label.kept, layout.as_layout(), kept_defaults_of(store, label.kept.kind)
    )
    return label.model_copy(update={"kept": applied})


def park_layout(
    layout: Mapping[str, Any] | None, kept: KeptFacts | None, defaults: KeptDefaults
) -> dict[str, Any] | None:
    """The layout a parked line stores for a decision: ``kept_style`` with the style and the
    direction that print (the layout's, else the kind's), so the line prints as decided whatever
    the settings say later. A stored ``content_type`` layout is kept as it is; an item without
    facts has none to store (``None``: the caller stores its generic content type)."""
    if layout is not None and layout.get("kind") == "content_type":
        return dict(layout)
    if kept is None:
        return None
    applied = apply_kept_layout(kept, layout, defaults)
    stored: dict[str, Any] = {"kind": "kept_style", "style": applied.style.value}
    # ``auto`` is written out: an absent key means the kind's direction, which may change later.
    stored["orientation"] = applied.orientation.value if applied.orientation else "auto"
    if applied.classic is not None:
        classic: dict[str, Any] = {"content_type": applied.classic.content_type}
        if applied.classic.layout_preset is not None:
            classic["layout_preset"] = applied.classic.layout_preset
        stored["classic"] = classic
    return stored


def build_item_label(
    kind: Kind,
    *,
    name: str,
    brand: str | None,
    model: str | None,
    place_path: Sequence[str],
    code: str | None,
    qr_payload: str | None,
    store: SettingsLike | None,
) -> tuple[RawLabelData, tuple[str, str, str]]:
    """The label of one item and its lines: **the** builder of the lookup, the webhook and the
    rule tester, so one item draws one label wherever it enters.

    An item whose short ID is still pending (``code`` is none) has no facts: the lines only.
    """
    defaults = kept_defaults_of(store, kind)
    lines = generic_kept_lines(
        kind,
        defaults.style,
        name=name,
        brand=brand,
        model=model,
        place_path=place_path,
        code=code,
    )
    facts = (
        build_kept_facts(
            kind,
            name=name,
            brand=brand,
            model=model,
            place_path=place_path,
            code=code,
            style=defaults.style,
            orientation=defaults.orientation,
            classic=defaults.classic if defaults.style is KeptStyle.CLASSIC else None,
        )
        if code
        else None
    )
    return build_kept_label(kind, lines, qr_payload=qr_payload, kept=facts), lines


def label_from_payload(
    payload: KeptLabelPayload, *, store: SettingsLike | None
) -> tuple[RawLabelData, tuple[str, str, str]]:
    """The label of a delivery, and its lines. Nothing is looked up.

    The QR payload is the item's ``/l/<code>`` under the web address (``None`` without one);
    the payload's ``label_url`` is never read (spec 8.3).
    """
    return build_item_label(
        payload.kind,
        name=payload.name,
        brand=payload.details.brand,
        model=payload.details.model,
        place_path=place_path_of(payload.path, payload.kind),
        code=payload.short_code,
        qr_payload=stored_code_link("kept", payload.short_code, store),
        store=store,
    )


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
