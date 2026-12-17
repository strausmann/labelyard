# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Cart pre-check (#285): would these items print on this tape and layout?

Each distinct item (app, identifier, content type) is looked up and drawn once; a failure
belongs to the item and never fails the request. Error messages are fixed: the exception text
of a lookup can carry the integration's address or its upstream's answer (CWE-209).
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from functools import partial
from typing import Protocol

from app.integrations.kept.answer import variant_answer
from app.integrations.kept.label import needs_web_address, with_kept_layout
from app.integrations.kept.styles import has_kept_variants
from app.integrations.links import bound_settings, printable_label
from app.printer_backends.exceptions import (
    ContentTypeDataMismatchError,
    QrPayloadTooLongError,
    UnsupportedTapeError,
    only_labels_phrase,
)
from app.schemas.content_type import ContentType, is_kept_label, is_spool_label
from app.schemas.inbox import KeptDirectionsRead, KeptVariantRead
from app.schemas.label_data import KeptLayout, LabelData
from app.schemas.label_layout import LabelOrientation, QlLayoutPreset
from app.schemas.render_check import (
    RenderCheckItem,
    RenderCheckRequest,
    RenderCheckResponse,
    RenderCheckResult,
)
from app.schemas.tape_geometry import TAPE_GEOMETRY
from app.services.errors import (
    LOOKUP_TIMEOUT_CODE,
    LOOKUP_TIMEOUT_MESSAGE,
    AppLookupNotFoundError,
    IntegrationNotConfiguredError,
    LookupDeadlineError,
    LookupRefusedError,
)
from app.services.kept_label import medium_for_tape
from app.services.layout_engine import LayoutEngine
from app.services.lookup_gate import BatchDeadline, lookup_gate
from app.services.lookup_service import LookupFailedError, UnknownAppError
from app.services.print_service import content_type_for_data
from app.services.ql_layout import resolve_layout
from app.services.spool_label.orientation import SPOOL_QL_DOTS

_log = logging.getLogger(__name__)

_Key = tuple[str, str, ContentType, str | None]
# (code, message, detail) of a failed item; None for an item that fits.
_Verdict = tuple[str, str, dict[str, object] | None] | None
# The verdict and, for a Kept label with facts, the variant and directions of its tape.
_Answer = tuple[_Verdict, KeptVariantRead | None, KeptDirectionsRead | None]


Runner = Callable[[Callable[[], object]], Awaitable[object]]
"""How a blocking render runs: ``asyncio.to_thread`` by default; the inbox check passes a runner
that takes a render slot of its caller (``render_slots.render_bounded``)."""

_QR_TOO_LONG_TAPE = "The QR payload does not fit the fixed QR code of this tape."


class _Lookups(Protocol):
    def lookup(self, source_app: str, identifier: str) -> Awaitable[LabelData]: ...


def _key(item: RenderCheckItem) -> _Key:
    layout = item.kept_layout.model_dump_json() if item.kept_layout is not None else None
    return (item.lookup.app, item.lookup.identifier, item.content_type, layout)


def distinct_lookup_count(request: RenderCheckRequest) -> int:
    """How many integration lookups the request costs: one per distinct item."""
    return len({_key(item) for item in request.items})


def validate_layout(request: RenderCheckRequest) -> None:
    """Raise ``UnsupportedTapeError`` when the tape width or orientation is not available.

    A cart with spool labels on one of their own DK widths (``SPOOL_QL_DOTS``, #346) is checked
    item by item instead: the spool labels pass, every other label gets an ``unsupported_tape``
    verdict that says only the spool label prints there. A cart with Kept labels that have
    variants on the tape is checked item by item as well.
    """
    if request.tape_mm in SPOOL_QL_DOTS and any(
        is_spool_label(item.content_type) for item in request.items
    ):
        return
    if any(is_kept_label(item.content_type) for item in request.items) and has_kept_variants(
        medium_for_tape(request.tape_mm)
    ):
        # 1.9.0 P5b: the Kept label is drawn by its own renderer on QL 29 and every P-touch width
        # (where ``TAPE_GEOMETRY`` or ``resolve_layout`` would refuse it); every label is checked
        # on its own below.
        return
    if request.tape_mm not in TAPE_GEOMETRY:
        raise UnsupportedTapeError(tape_mm=request.tape_mm)
    resolve_layout(request.tape_mm, request.orientation, request.layout_preset, None)


async def check_label(
    content_type: ContentType,
    data: LabelData,
    *,
    tape_mm: int,
    orientation: LabelOrientation | None,
    layout_preset: QlLayoutPreset | None,
    engine: LayoutEngine,
    from_lookup: bool,
    run: Runner = asyncio.to_thread,
) -> _Verdict:
    """The verdict for label data already in hand: would it draw on this tape and layout?

    The lookup-free half of the cart check (the print inbox checks its stored snapshots with
    it). ``from_lookup`` is the print's own: a spool layout for data without spool data is drawn
    as ``spool_basic`` only when the data came from a lookup (#503), and the check says the same.
    Error texts are fixed; ``detail`` holds lengths and field names, never the payload.
    """
    # The print draws a spool without spool data as spool_basic (#503): the check says the same.
    content_type, _ = content_type_for_data(content_type, data, from_lookup=from_lookup)
    return await check_drawn(
        content_type,
        data,
        tape_mm=tape_mm,
        orientation=orientation,
        layout_preset=layout_preset,
        engine=engine,
        run=run,
    )


async def check_drawn(
    content_type: ContentType,
    data: LabelData,
    *,
    tape_mm: int,
    orientation: LabelOrientation | None,
    layout_preset: QlLayoutPreset | None,
    engine: LayoutEngine,
    run: Runner = asyncio.to_thread,
) -> _Verdict:
    """``check_label`` for a content type the caller has already resolved (no second lookup of
    the spool fallback)."""
    render = partial(
        engine.render, tape_mm, content_type, data, orientation=orientation, preset=layout_preset
    )
    return await verdict_of(render, content_type, run=run)


async def verdict_of(
    render: Callable[[], object],
    content_type: ContentType,
    *,
    qr_too_long: str = _QR_TOO_LONG_TAPE,
    run: Runner = asyncio.to_thread,
) -> _Verdict:
    """Run ``render`` through ``run`` and turn what a drawing refuses into the verdict.

    The one place the content-type mismatch, the QR length and the tape cases are mapped, for
    a tape check and for the inbox's cell check (which passes its own ``qr_too_long`` text).
    """
    try:
        await run(render)
    except ContentTypeDataMismatchError as exc:
        return (
            "content_type_data_mismatch",
            "The label data is missing fields required for the selected content type.",
            {"missing_fields": list(exc.missing_fields)},
        )
    except QrPayloadTooLongError as exc:
        return (
            "qr_payload_too_long",
            qr_too_long,
            {"length": exc.length, "max_bytes": exc.max_bytes},
        )
    except UnsupportedTapeError as exc:
        only_swatch = exc.tape_mm in SPOOL_QL_DOTS and exc.tape_mm not in TAPE_GEOMETRY
        if not is_spool_label(content_type) and not is_kept_label(content_type) and only_swatch:
            # #346: a DK width only the spool label has (until #258).
            return (
                "unsupported_tape",
                f"{only_labels_phrase(exc.tape_mm)} on {exc.tape_mm} mm tape; this layout needs "
                "62 mm tape.",
                {"tape_mm": exc.tape_mm, "spool_label_only": True, "layout": "spool_classic"},
            )
        # #346: a layout of one tape width checked on another.
        detail: dict[str, object] = {"tape_mm": exc.tape_mm}
        if exc.layout is not None:
            detail["layout"] = exc.layout  # #493: the spool layout this tape does not carry
        return ("unsupported_tape", "This layout is not available for this tape.", detail)
    return None


async def check_items(request: RenderCheckRequest, lookups: _Lookups) -> RenderCheckResponse:
    """One verdict per request item, in request order.

    Raises:
        UnsupportedTapeError: the tape width or the orientation is not available. Checked
            before the first lookup, so a request that cannot succeed costs the integrations
            nothing.
    """
    validate_layout(request)

    engine = LayoutEngine()
    gate = lookup_gate()
    deadline = BatchDeadline()  # one deadline over every lookup of the request (#405)

    async def _gated(
        app: str, identifier: str, content_type: ContentType, layout: KeptLayout | None
    ) -> LabelData:
        async with gate:
            found = await lookups.lookup(app, identifier)
        # The look the dialog chose replaces the kind's, as in the print (``_resolve_label_data``).
        found = with_kept_layout(found, layout, bound_settings())
        # ADR 0033: checked with the code a print carries (it can be longer than the internal one).
        return printable_label(
            app,
            identifier,
            found,
            bound_settings(),
            needs_qr=needs_web_address(content_type, found.kept, request.tape_mm),
        )

    async def _checked(key: _Key, layout: KeptLayout | None) -> _Answer:
        app, identifier, content_type, _ = key
        try:
            data = await deadline.run(_gated(app, identifier, content_type, layout))
        except LookupDeadlineError:
            return ((LOOKUP_TIMEOUT_CODE, LOOKUP_TIMEOUT_MESSAGE, None), None, None)
        except UnknownAppError:  # before LookupFailedError: it is the subclass
            return (
                ("integration_unknown_app", "The requested integration is not available.", None),
                None,
                None,
            )
        except LookupRefusedError as refused:  # before LookupFailedError: it is the subclass
            return ((refused.code, refused.message, refused.detail() or None), None, None)
        except LookupFailedError:
            return (
                (
                    "integration_lookup_failed",
                    "The integration failed or could not be reached.",
                    None,
                ),
                None,
                None,
            )
        except AppLookupNotFoundError:
            return (
                (
                    "integration_item_not_found",
                    "The integration has no item with this identifier.",
                    None,
                ),
                None,
                None,
            )
        except IntegrationNotConfiguredError:
            return (
                (
                    "integration_not_configured",
                    "The requested integration is not configured.",
                    None,
                ),
                None,
                None,
            )
        variant, directions = (
            variant_answer(data.kept, medium_for_tape(request.tape_mm))
            if is_kept_label(content_type) and data.kept is not None
            else (None, None)
        )
        verdict = await check_label(
            content_type,
            data,
            tape_mm=request.tape_mm,
            orientation=request.orientation,
            layout_preset=request.layout_preset,
            engine=engine,
            from_lookup=True,
        )
        return verdict, variant, directions

    async def _verdict(key: _Key, layout: KeptLayout | None) -> _Answer:
        # Whatever else goes wrong in one item stays that item's verdict: an exception that
        # escaped would leave the sibling lookups running and holding the shared bound.
        try:
            return await _checked(key, layout)
        except Exception as exc:
            # The type at ERROR, the traceback at DEBUG only: an unexpected exception's text and
            # its chained causes may quote label data (review M-2, like grocy_sheet._fail).
            _log.error("render check failed unexpectedly (%s)", type(exc).__name__)
            _log.debug("render check failure", exc_info=exc)
            return (("render_failed", "The label could not be drawn.", None), None, None)

    layouts = {_key(item): item.kept_layout for item in request.items}
    distinct = list(layouts)
    verdicts = dict(
        zip(
            distinct,
            await asyncio.gather(*[_verdict(k, layouts[k]) for k in distinct]),
            strict=True,
        )
    )

    results: list[RenderCheckResult] = []
    for index, item in enumerate(request.items):
        verdict, variant, directions = verdicts[_key(item)]
        if verdict is None:
            results.append(
                RenderCheckResult(index=index, ok=True, variant=variant, directions=directions)
            )
        else:
            code, message, detail = verdict
            results.append(
                RenderCheckResult(
                    index=index,
                    ok=False,
                    error_code=code,
                    error_message=message,
                    error_detail=detail,
                    variant=variant,
                    directions=directions,
                )
            )
    return RenderCheckResponse(results=results)
