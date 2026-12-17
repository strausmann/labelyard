# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Line preview and print check of the inbox (P3 Task 10a, spec 8.4).

``POST /api/v1/inbox/preview`` draws one line and ``POST /api/v1/inbox/check`` answers one
verdict per line, both from the **stored snapshot**: no lookup, no network, nothing written.
They replace the browser-side cart check, whose ``/render/check`` took lookup items (a webhook,
manual or incomplete line has none).

A caller that may not print (``read``) gets the stand-in code the tape and sheet previews draw
for it (ADR 0033): the stored code can hold the internal hub address. No answer carries a
``qr_payload``: the check's detail is limited to counts and field names.
"""

from __future__ import annotations

import io
import logging
from collections.abc import Callable, Hashable
from functools import partial
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from PIL import Image
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.inbox_body import body_openapi_extra, capped_json
from app.api.print_errors import print_error_http
from app.api.routes.sheet_common import mapped, usable_printer
from app.auth.dependencies import AuthContext
from app.auth.scope_deps import require_read
from app.db.session import get_session
from app.inbox.layouts import InboxApiError, validate_layout
from app.inbox.service import InboxItemNotFoundError, InboxLineError, lines_by_id
from app.inbox.snapshot import snapshot_to_label
from app.integrations.kept.answer import answer_headers, sized, variant_answer
from app.integrations.kept.label import needs_web_address, needs_web_address_on_cell, print_form
from app.integrations.kept.styles import Medium as KeptMedium
from app.integrations.kept.styles import medium_for_tape
from app.integrations.links import (
    WEB_ADDRESS_ONLY_APPS,
    SettingsLike,
    preview_label_data,
    preview_qr_for,
    stored_code_link,
)
from app.models.inbox import InboxItem
from app.models.printer import Printer, is_page_printer
from app.models.printer_status_cache import PrinterStatusCache
from app.printer_backends.exceptions import NoTapeLoadedError, UnsupportedTapeError
from app.printer_backends.snmp_helper import parse_media_kind
from app.schemas.content_type import ContentType, has_qr, is_kept_label, spool_kind
from app.schemas.inbox import (
    InboxCheckRequest,
    InboxCheckResponse,
    InboxCheckResult,
    InboxPreviewRequest,
    KeptDirectionsRead,
    KeptVariantRead,
)
from app.schemas.label_data import LabelData
from app.schemas.label_layout import LabelOrientation, QlLayoutPreset, parse_layout_defaults
from app.schemas.print_request import RawLabelData
from app.services import render_slots
from app.services.errors import WebAddressRequiredError
from app.services.kept_label import kept_label_direction
from app.services.kept_label.cell import medium_of_cell
from app.services.layout_engine import LayoutEngine
from app.services.print_error_codes import KNOWN_PRINT_ERROR_TYPES
from app.services.print_service import content_type_for_data
from app.services.ql_layout import resolve_layout
from app.services.render_check import check_drawn, verdict_of
from app.services.spool_label.orientation import spool_label_orientation
from app.services.tape_status import read_tape_status
from app.sheets import cell_label
from app.sheets import type_service as ts
from app.sheets.cell_render import content_box, kept_cell_drops_qr, map_content_type
from app.sheets.geometry import Geometry
from app.sheets.print_service import RenderTimeoutApiError, RenderUnavailableApiError

_log = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/inbox", tags=["inbox"])

SessionDep = Annotated[AsyncSession, Depends(get_session)]
ReadAuth = Annotated[AuthContext, Depends(require_read)]

QR_WITHHELD_HEADER = "X-Labelyard-QR"
FALLBACK_HEADER = "X-Labelyard-Fallback"
_RETRY_AFTER_S = 1
_FIRST_CELL = 1
_DETAIL_KEYS = frozenset({"missing_fields", "length", "max_bytes", "tape_mm", "layout"})
_DETAIL_FLAGS = frozenset({"spool_label_only"})


class ImageLineNotPreviewableError(InboxApiError):
    status = 422
    error_code = "image_line_not_previewable"
    message = "An image line has no label to draw here."


class SheetTypeRequiredError(InboxApiError):
    status = 422
    error_code = "sheet_type_required"
    message = "A page printer needs a sheet type."


class RenderFailedError(InboxApiError):
    status = 500
    error_code = "render_failed"
    message = "The label could not be drawn."


class Medium:
    """What a line is drawn onto: a tape of a known width, or the first cell of a sheet type."""

    def __init__(
        self,
        printer: Printer,
        *,
        tape_mm: int | None = None,
        cell_mm: tuple[float, float] | None = None,
        allow_qr: bool = True,
        geometry: Geometry | None = None,
        media_raw: str | None = None,
    ) -> None:
        self.printer = printer
        self.tape_mm = tape_mm
        self.media_raw = media_raw
        self.cell_mm = cell_mm
        self.geometry = geometry  # the sheet's: the Kept label chooses its variant by the cell
        self.allow_qr = allow_qr  # a sheet type without QR draws a QR layout as text (spec 12.5)

    @property
    def die_cut(self) -> bool:
        """The loaded roll is die-cut: the QL models refuse it (``media_type_mismatch``)."""
        return parse_media_kind(self.media_raw) == "die_cut"

    def kept_medium(self) -> KeptMedium:
        """The medium as the Kept variants see it: the tape's width, or the first cell.

        The cell is the one the drawing sees (``cell.medium_of_cell``: the sheet's own cell size,
        not the content box, which is the cell minus its inset), so the answer names the variant
        that is drawn."""
        if self.tape_mm is not None:
            return medium_for_tape(self.tape_mm)
        assert self.cell_mm is not None
        return medium_of_cell(self.cell_mm[0], self.cell_mm[1], self.geometry)

    def drawn_kind(self, kind: ContentType) -> ContentType:
        """The layout this medium draws for ``kind``: a sheet type without QR maps it to text."""
        return kind if self.tape_mm is not None else map_content_type(kind, self.allow_qr)[0]


async def resolve_medium(
    session: AsyncSession, auth: AuthContext, printer_key: str, sheet_type: str | None
) -> Medium:
    """The printer's medium: the cached tape width, or a sheet type's first cell.

    Raises ``NoTapeLoadedError`` when no tape width is known; nothing asks the printer.
    """
    with mapped():
        printer = await usable_printer(session, auth, printer_key)
        if is_page_printer(printer):
            if sheet_type is None:
                raise SheetTypeRequiredError
            kind = await ts.get_type(session, sheet_type)
            version = await ts.current_version(session, kind.id)
            geometry = ts.version_geometry(version)
            box = content_box(geometry, _FIRST_CELL)
            return Medium(
                printer,
                cell_mm=(box.w / 100, box.h / 100),
                allow_qr=kind.allow_qr,
                geometry=geometry,
            )
    row = await session.get(PrinterStatusCache, printer.id)
    status_ = read_tape_status((row.parsed if row is not None else None) or {})
    width = status_.get("loaded_tape_mm")
    if width is None:
        raise NoTapeLoadedError
    return Medium(printer, tape_mm=width, media_raw=status_.get("media_raw"))


def _needs_code(kind: ContentType, label: LabelData, medium: Medium) -> bool:
    """Whether ``kind`` draws a code that a snapshot without one cannot give on ``medium``.

    A Kept label asks the variant that prints on the medium (ADR 0090): the bare code of 9 and
    6 mm tape needs no address, a sheet type without QR draws the cell without one."""
    if kind is ContentType.KEPT_LABEL:
        if medium.tape_mm is not None:
            return needs_web_address(kind, label.kept, medium.tape_mm)
        return needs_web_address_on_cell(kind, label.kept, allow_qr=medium.allow_qr)
    return has_qr(kind)


def _form_of(
    row: InboxItem,
    layout: dict[str, Any] | None,
    settings: SettingsLike | None,
    medium: Medium,
) -> tuple[ContentType, LabelData]:
    """What the line draws on ``medium``: the content type of its layout (``layout`` previews one
    that is not saved yet) and the stored snapshot as label data, the facts with the layout (or
    the kind's style) applied (``print_form``), with the code of a line that parks none.

    A Kept line is parked without its QR payload (spec 8.3): the code is the item's page under
    the web address as it is when the line prints, so the check and the preview build it the same
    way (``resolve_line``) instead of judging a snapshot that never holds one. Raises
    ``WebAddressRequiredError`` when no address is set and the layout draws a code. A row without
    a usable layout is a clean 422 (or a failed verdict): no writer stores one.
    """
    assert row.snapshot is not None  # a label line always holds a snapshot
    chosen = validate_layout(layout) if layout is not None else row.layout
    if not chosen:
        raise InboxLineError
    stored = snapshot_to_label(RawLabelData.model_validate(row.snapshot), source_app=row.source_app)
    try:
        kind, label = print_form(chosen, stored, settings)
    except (KeyError, ValueError):
        raise InboxLineError from None
    kind = medium.drawn_kind(kind)
    if label.qr_payload is None and row.source_app in WEB_ADDRESS_ONLY_APPS:
        link = stored_code_link(row.source_app, row.item_ref, settings)
        if link is not None:
            return kind, label.model_copy(update={"qr_payload": link})
        if _needs_code(kind, label, medium):
            raise WebAddressRequiredError("web address required")
    return kind, label


def kept_answer(
    kind: ContentType, label: LabelData, medium: Medium
) -> tuple[KeptVariantRead | None, KeptDirectionsRead] | None:
    """The Kept variant that draws ``label`` on ``medium`` and the directions the medium offers;
    ``None`` for a label that is no Kept label with facts."""
    if not is_kept_label(kind) or label.kept is None:
        return None
    return variant_answer(label.kept, medium.kept_medium(), hidden=medium.die_cut)


def _variant_headers(
    kind: ContentType, label: LabelData, medium: Medium, png: bytes
) -> dict[str, str]:
    """The answer of a preview names the variant and the directions in two JSON headers (the
    body is the PNG): ``X-Labelyard-Variant`` and ``X-Labelyard-Directions``."""
    answer = kept_answer(kind, label, medium)
    if answer is None:
        return {}
    variant, directions = answer
    with Image.open(io.BytesIO(png)) as drawn:
        size_px = drawn.size
    return answer_headers(sized(variant, medium.kept_medium(), size_px), directions)


def _kept_answer_of(
    row: InboxItem | None, medium: Medium, settings: SettingsLike | None
) -> tuple[KeptVariantRead | None, KeptDirectionsRead | None]:
    """The variant and the directions of a checked line; none for a line that is no Kept label,
    or whose label cannot be built (the verdict says why)."""
    if row is None or row.kind != "label":
        return None, None
    try:
        kind, label = _form_of(row, None, settings, medium)
    except Exception:
        return None, None
    answer = kept_answer(kind, label, medium)
    return answer if answer is not None else (None, None)


def _from_lookup(row: InboxItem) -> bool:
    """Whether a print of the line looks it up: the print's own rule, so the fallback agrees."""
    return bool(row.refreshable and row.item_ref)


def _tape_layout(
    printer: Printer,
    tape_mm: int,
    kind: ContentType,
    orientation: LabelOrientation | None = None,
    preset: QlLayoutPreset | None = None,
    label: LabelData | None = None,
) -> tuple[LabelOrientation, QlLayoutPreset | None]:
    """The orientation and preset a print on this tape draws (the print service's rule).

    The caller's choice comes first, then the printer's stored default, then the tape default; a
    spool label takes its tape's own direction whatever is asked, and so does a Kept label: its
    facts and the tape decide (``kept_label_direction``), never ``resolve_layout``, which refuses
    ``across`` on QL 29 and P-touch tape where the print draws along or the band (1.9.0 P5b).
    """
    if is_kept_label(kind) and label is not None and label.kept is not None:
        return kept_label_direction(tape_mm, label), None
    spool = spool_kind(kind)
    if spool is not None:
        return spool_label_orientation(tape_mm, spool) or LabelOrientation.ALONG, None
    return resolve_layout(
        tape_mm,
        orientation,
        preset,
        parse_layout_defaults(printer.layout_defaults).get(tape_mm),
    )


def _draw_tape(
    label: LabelData,
    kind: ContentType,
    tape_mm: int,
    orientation: LabelOrientation,
    preset: QlLayoutPreset | None,
) -> bytes:
    image = LayoutEngine().render(tape_mm, kind, label, orientation=orientation, preset=preset)
    out = io.BytesIO()
    image.save(out, format="PNG")
    return out.getvalue()


def _draw_cell(
    label: dict[str, Any],
    kind: ContentType,
    w_mm: float,
    h_mm: float,
    geometry: Geometry | None = None,
) -> bytes:
    return cell_label.render_cell_preview(label, str(kind), w_mm, h_mm, geometry)


def _for_cell(label: dict[str, Any], kind: ContentType, medium: Medium) -> dict[str, Any]:
    """The label as the sheet print draws it: a Kept label on a sheet type without a QR code
    has no address (``resolve_items``'s rule), so the preview draws the same cell."""
    if kept_cell_drops_qr(kind, medium.allow_qr):
        return {**label, "qr_payload": None}
    return label


def _too_many_previews() -> HTTPException:
    return HTTPException(
        status.HTTP_429_TOO_MANY_REQUESTS,
        detail={
            "error_code": "too-many-previews",
            "error_message": "A render of this key is in progress. Retry after 1 second.",
            "retry_after_seconds": _RETRY_AFTER_S,
        },
        headers={"Retry-After": str(_RETRY_AFTER_S)},
    )


_SLOT_ERRORS = (
    render_slots.RenderTimeoutError,
    render_slots.RenderUnavailableError,
    render_slots.OwnerRenderStuckError,
)


def _slot_error(exc: Exception) -> HTTPException:
    """What a refused or timed-out render slot answers (preview and check alike)."""
    if isinstance(exc, render_slots.RenderTimeoutError):
        return RenderTimeoutApiError().to_http()
    if isinstance(exc, render_slots.RenderUnavailableError):
        return RenderUnavailableApiError().to_http()
    return _too_many_previews()


async def draw_label_response(
    request: Request,
    auth: AuthContext,
    medium: Medium,
    *,
    label: LabelData,
    kind: ContentType,
    source_app: str,
    from_lookup: bool,
    orientation: LabelOrientation | None = None,
    preset: QlLayoutPreset | None = None,
) -> Response:
    """Draw ``label`` onto ``medium`` as a PNG answer; the one drawing path of the previews.

    A caller that may not print gets the stand-in code (ADR 0033, ``X-Labelyard-QR: withheld``).
    No database transaction may be open: the render runs in a bounded slot.
    """
    settings = getattr(request.app.state, "settings_store", None)
    drawn, withheld = preview_qr_for(auth, source_app, label.qr_payload, settings)
    shown = preview_label_data(auth, label.model_dump(mode="json"), settings)  # ADR 0033
    shown["qr_payload"] = drawn
    shown_label = LabelData.model_validate(shown)
    kind, fallback = content_type_for_data(kind, shown_label, from_lookup=from_lookup)
    owner = render_slots.owner_of(auth.api_key_id, auth.session_id)
    try:
        if medium.tape_mm is not None:
            orientation, preset = _tape_layout(
                medium.printer,
                medium.tape_mm,
                kind,
                orientation,
                preset,
                shown_label,
            )
            png = await render_slots.render_bounded(
                _draw_tape,
                LabelData.model_validate(shown),
                kind,
                medium.tape_mm,
                orientation,
                preset,
                label="inbox line preview",
                owner=owner,
            )
        else:
            assert medium.cell_mm is not None
            png = await render_slots.render_bounded(
                _draw_cell,
                _for_cell(shown, kind, medium),
                kind,
                medium.cell_mm[0],
                medium.cell_mm[1],
                medium.geometry,
                label="inbox cell preview",
                owner=owner,
            )
    except KNOWN_PRINT_ERROR_TYPES as exc:
        raise print_error_http(exc, request) from exc
    except _SLOT_ERRORS as exc:
        raise _slot_error(exc) from None
    except Exception as exc:
        # The type only: the text and its causes may quote label data.
        _log.error("inbox preview failed unexpectedly (%s)", type(exc).__name__)
        _log.debug("inbox preview failure", exc_info=exc)
        raise RenderFailedError from None

    headers = {"Cache-Control": "no-store"}
    headers.update(_variant_headers(kind, shown_label, medium, png))
    if withheld:
        headers[QR_WITHHELD_HEADER] = "withheld"
    if fallback is not None:
        headers[FALLBACK_HEADER] = str(kind)
    return Response(content=png, media_type="image/png", headers=headers)


@router.post(
    "/preview",
    summary="Draw an inbox line from its stored snapshot",
    description=(
        "Draws one line as a PNG for the printer's loaded tape (tape printer; the width the hub "
        "last read from the printer) or as the first cell of `sheet_type` (page printer). "
        "`layout` previews a layout that is not saved yet. The stored snapshot is drawn: no "
        "lookup runs, so a webhook, manual or incomplete line previews too. A caller without "
        "`print` scope gets a stand-in code of the same size instead of the stored one "
        "(`X-Labelyard-QR: withheld`). Scope `read`."
    ),
    response_class=Response,
    openapi_extra=body_openapi_extra(InboxPreviewRequest),
    responses={
        200: {"content": {"image/png": {}}, "description": "PNG of the line"},
        404: {"description": "`inbox_item_not_found`, `printer_not_found`, `sheet_type_not_found`"},
        409: {"description": "No tape width known (`no_tape_loaded`) or an unsupported tape"},
        413: {"description": "`body_too_large`: the body is larger than 256 KiB."},
        422: {
            "description": (
                "`sheet_type_required`, `image_line_not_previewable`, an invalid layout, data "
                "missing for the layout, a code too long for the tape or `web_address_required` "
                "(a Kept line whose layout draws a code while no web address is set)"
            )
        },
        429: {"description": "A render of this key is in progress (`too-many-previews`)"},
        500: {"description": "`render_failed`"},
    },
)
async def preview_line(
    request: Request,
    session: SessionDep,
    auth: ReadAuth,
    body: Annotated[InboxPreviewRequest, Depends(capped_json(InboxPreviewRequest))],
) -> Response:
    try:
        medium = await resolve_medium(session, auth, body.printer_key, body.sheet_type)
    except KNOWN_PRINT_ERROR_TYPES as exc:
        raise print_error_http(exc, request) from exc
    row = (await lines_by_id(session, [body.item_id])).get(body.item_id)
    if row is None:
        raise InboxItemNotFoundError
    if row.kind != "label":
        raise ImageLineNotPreviewableError
    try:
        kind, label = _form_of(
            row, body.layout, getattr(request.app.state, "settings_store", None), medium
        )
    except WebAddressRequiredError as exc:
        raise print_error_http(exc, request) from exc
    # No read transaction stays open while the label draws.
    await session.commit()

    return await draw_label_response(
        request,
        auth,
        medium,
        label=label,
        kind=kind,
        source_app=row.source_app,
        from_lookup=_from_lookup(row),
        orientation=body.orientation,
        preset=body.layout_preset,
    )


def _safe_detail(detail: dict[str, object] | None) -> dict[str, Any] | None:
    """Counts, widths and field names only: label data never leaves through a verdict."""
    if detail is None:
        return None
    kept: dict[str, Any] = {}
    for key, value in detail.items():
        is_names = isinstance(value, list) and all(isinstance(v, str) for v in value)
        if (key in _DETAIL_KEYS and (isinstance(value, int | str) or is_names)) or (
            key in _DETAIL_FLAGS and isinstance(value, bool)
        ):
            kept[key] = value
    return kept


async def _verdict(
    row: InboxItem,
    medium: Medium,
    engine: LayoutEngine,
    owner: Hashable,
    settings: SettingsLike | None,
    orientation: LabelOrientation | None = None,
    preset: QlLayoutPreset | None = None,
) -> tuple[str, str, dict[str, object] | None] | None:
    """One line's verdict; every render runs in a slot of the caller (``render_bounded``)."""
    if row.kind != "label":
        return ("image_lines_not_printable", "Image lines cannot be printed yet.", None)

    async def run(fn: Callable[[], object]) -> object:
        return await render_slots.render_bounded(fn, label="inbox line check", owner=owner)

    try:
        kind, label = _form_of(row, None, settings, medium)
        drawn, _ = content_type_for_data(kind, label, from_lookup=_from_lookup(row))
        if medium.tape_mm is None:
            assert medium.cell_mm is not None
            return await verdict_of(
                partial(
                    _draw_cell,
                    _for_cell(label.model_dump(mode="json"), drawn, medium),
                    drawn,
                    *medium.cell_mm,
                    medium.geometry,
                ),
                drawn,
                qr_too_long="The QR payload does not fit the cell.",
                run=run,
            )
        try:
            orientation, preset = _tape_layout(
                medium.printer, medium.tape_mm, drawn, orientation, preset, label
            )
        except UnsupportedTapeError as exc:
            return (
                "unsupported_tape",
                "This layout is not available for this tape.",
                {"tape_mm": exc.tape_mm},
            )
        return await check_drawn(
            drawn,
            label,
            tape_mm=medium.tape_mm,
            orientation=orientation,
            layout_preset=preset,
            engine=engine,
            run=run,
        )
    except _SLOT_ERRORS:
        raise  # the whole request is refused or retried, not one line's verdict
    except WebAddressRequiredError:
        return (
            "web_address_required",
            "The web address of this app is not set, so its QR code cannot be built.",
            None,
        )
    except Exception as exc:
        _log.error("inbox check failed unexpectedly (%s)", type(exc).__name__)
        _log.debug("inbox check failure", exc_info=exc)
        return ("render_failed", "The label could not be drawn.", None)


@router.post(
    "/check",
    summary="Check inbox lines against a printer's medium",
    description=(
        "One verdict per line, in request order, from the stored snapshot: no lookup runs. "
        "A failing line does not fail the request: its result carries `error_code` "
        "(`qr_payload_too_long`, `content_type_data_mismatch`, `unsupported_tape`, "
        "`render_failed`, `image_lines_not_printable`, `inbox_item_not_found`, "
        "`web_address_required`: a Kept line whose layout draws a code while no web address "
        "is set) and, where it "
        "helps, `error_detail` (counts and field names, never label data). The checks are the "
        "cart check's, including the spool fallback a print applies. The versions are accepted "
        "and not compared. Scope `read`. This is a pre-flight from the cached tape width: a "
        "printer that is offline now, a die-cut roll or a label too long for the tape passes "
        "the check and is refused at print time."
    ),
    response_model=InboxCheckResponse,
    openapi_extra=body_openapi_extra(InboxCheckRequest),
    responses={
        404: {"description": "`printer_not_found` or `sheet_type_not_found`"},
        409: {"description": "No tape width known for the printer (`no_tape_loaded`)"},
        413: {"description": "`body_too_large`: the body is larger than 256 KiB."},
        422: {"description": "`sheet_type_required` (a page printer) or an invalid body"},
        429: {"description": "A render of this key is in progress (`too-many-previews`)"},
        503: {"description": "No render slot is free (`render-unavailable`)"},
        504: {"description": "The render timed out (`render-timeout`)"},
    },
)
async def check_lines(
    request: Request,
    session: SessionDep,
    auth: ReadAuth,
    body: Annotated[InboxCheckRequest, Depends(capped_json(InboxCheckRequest))],
) -> InboxCheckResponse:
    try:
        medium = await resolve_medium(session, auth, body.printer_key, body.sheet_type)
    except KNOWN_PRINT_ERROR_TYPES as exc:
        raise print_error_http(exc, request) from exc
    ids = [ref.id for ref in body.items]
    rows = await lines_by_id(session, ids)
    await session.commit()

    engine = LayoutEngine()
    settings = getattr(request.app.state, "settings_store", None)
    owner = render_slots.owner_of(auth.api_key_id, auth.session_id)
    verdicts: dict[Any, tuple[str, str, dict[str, object] | None] | None] = {}
    results: list[InboxCheckResult] = []
    for line_id in ids:
        row = rows.get(line_id)
        if row is None:
            verdict: tuple[str, str, dict[str, object] | None] | None = (
                "inbox_item_not_found",
                "The inbox line does not exist.",
                None,
            )
        elif line_id in verdicts:
            verdict = verdicts[line_id]
        else:
            try:
                verdict = verdicts[line_id] = await _verdict(
                    row,
                    medium,
                    engine,
                    owner,
                    settings,
                    body.orientation,
                    body.layout_preset,
                )
            except _SLOT_ERRORS as exc:
                raise _slot_error(exc) from None
        variant, directions = _kept_answer_of(row, medium, settings)
        if verdict is None:
            results.append(
                InboxCheckResult(item_id=line_id, ok=True, variant=variant, directions=directions)
            )
        else:
            code, message, detail = verdict
            results.append(
                InboxCheckResult(
                    item_id=line_id,
                    ok=False,
                    error_code=code,
                    error_message=message,
                    error_detail=_safe_detail(detail),
                    variant=variant,
                    directions=directions,
                )
            )
    return InboxCheckResponse(results=results)
