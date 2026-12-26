# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Line preview and print check from the stored snapshot (P3 Task 10a).

``POST /api/v1/inbox/preview`` and ``POST /api/v1/inbox/check`` draw and check the stored
snapshot of a line: no lookup, no network. Keys, names and addresses are invented.
"""

from __future__ import annotations

import io
from typing import Any
from uuid import uuid4

import app.models  # noqa: F401
import pytest
from app.models.printer import Printer
from app.models.printer_status_cache import PrinterStatusCache
from app.sheets import type_service as ts
from app.sheets.geometry import Geometry
from PIL import Image

from tests.helpers.qr_decode import decode_qr
from tests.integration.api.inbox_support import Hub, running_hub, seed_line

pytestmark = pytest.mark.asyncio

G48 = Geometry("A4", 21000, 29700, 4570, 2120, 4, 12, 4820, 2120, 2130, 985, None, "rectangle")
STORED_QR = "https://qr.example.invalid/stored-code"
TAPE_SLUG = "tape-prev"
# Too dense for the fixed QR code of 62 mm tape; pseudo-random, so it does not compress.
_DENSE = "https://qr.example.invalid/" + "".join(
    "abcdefghijklmnopqrstuvwxyz0123456789?&="[(i * 7 + i // 3) % 39] for i in range(480)
)


@pytest.fixture
async def hub():
    async with running_hub() as h:
        yield h


async def _tape_printer(*, tape_mm: int | None = 12, slug: str = TAPE_SLUG) -> Printer:
    import app.db.engine as engine_module

    printer = Printer(
        name=f"T {uuid4().hex[:4]}", slug=slug, model="PT-P750W", backend="ptouch", connection={}
    )
    async with engine_module.async_session() as s:
        s.add(printer)
        await s.flush()
        s.add(
            PrinterStatusCache(
                printer_id=printer.id, parsed={"online": True, "loaded_tape_mm": tape_mm}
            )
        )
        await s.commit()
    return printer


async def _page_printer(slug: str = "page-prev") -> Printer:
    import app.db.engine as engine_module

    printer = Printer(
        name=f"P {uuid4().hex[:4]}", slug=slug, model="m", backend="ipp", connection={}
    )
    async with engine_module.async_session() as s:
        s.add(printer)
        await s.commit()
    return printer


async def _sheet_type(key: str = "acme-t1", *, allow_qr: bool | None = None) -> str:
    import app.db.engine as engine_module

    async with engine_module.async_session() as s:
        await ts.create_type(
            s, ts.TypeFields(key, "AT1", "Acme", ["T-1"], None, allow_qr), G48, actor="t"
        )
    return key


async def _line(**kw: Any) -> Any:
    kw.setdefault("extra", {"qr_payload": STORED_QR})
    return await seed_line(**kw)


def _png_size(response: Any) -> tuple[int, int]:
    assert response.headers["content-type"] == "image/png", response.text
    return Image.open(io.BytesIO(response.content)).size


async def _preview(hub: Hub, headers: dict[str, str], **body: Any) -> Any:
    return await hub.client.post("/api/v1/inbox/preview", json=body, headers=headers)


async def _check(hub: Hub, headers: dict[str, str], **body: Any) -> Any:
    return await hub.client.post("/api/v1/inbox/check", json=body, headers=headers)


async def test_preview_uses_the_stored_snapshot_and_makes_no_lookup(hub: Hub) -> None:
    await _tape_printer()
    item_id = await _line(source_app="fakeapp", item_ref="17", refreshable=True)
    headers = await hub.make_key("print")

    response = await _preview(hub, headers, item_id=str(item_id), printer_key=TAPE_SLUG)

    assert response.status_code == 200, response.text
    assert hub.plugin.calls == []
    assert decode_qr(response.content) == [STORED_QR]  # the snapshot, not a lookup answer


async def test_preview_of_a_webhook_line_without_lookup_works(hub: Hub) -> None:
    await _tape_printer()
    item_id = await _line(source_app="webhook")
    headers = await hub.make_key("read")

    response = await _preview(hub, headers, item_id=str(item_id), printer_key=TAPE_SLUG)

    assert response.status_code == 200, response.text
    assert _png_size(response)[0] > 0


async def test_preview_of_an_unsaved_layout(hub: Hub) -> None:
    await _tape_printer()
    item_id = await _line()
    headers = await hub.make_key("print")

    saved = await _preview(hub, headers, item_id=str(item_id), printer_key=TAPE_SLUG)
    other = await _preview(
        hub,
        headers,
        item_id=str(item_id),
        printer_key=TAPE_SLUG,
        layout={"kind": "content_type", "content_type": "text_two_lines"},
    )

    assert other.status_code == 200, other.text
    assert other.content != saved.content
    assert decode_qr(other.content) == []  # a text layout draws no code


async def test_preview_refuses_an_invalid_unsaved_layout(hub: Hub) -> None:
    await _tape_printer()
    item_id = await _line()
    headers = await hub.make_key("read")

    response = await _preview(
        hub,
        headers,
        item_id=str(item_id),
        printer_key=TAPE_SLUG,
        layout={"kind": "content_type", "content_type": "not_a_type"},
    )

    assert response.status_code == 422
    assert response.json()["detail"]["error_code"] == "invalid_request"


async def test_read_key_gets_the_stand_in_code(hub: Hub, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.config import get_settings

    internal = "http://grocy.internal.example.invalid:9283"
    monkeypatch.setenv("LABELYARD_GROCY_URL", internal)
    monkeypatch.setenv("LABELYARD_GROCY_API_KEY", "grocy-fake-key")
    get_settings.cache_clear()
    try:
        await _tape_printer()
        code = f"{internal}/product/7"
        item_id = await _line(
            source_app="grocy", item_ref="7", refreshable=True, extra={"qr_payload": code}
        )
        read = await hub.make_key("read")
        printing = await hub.make_key("print")

        shown = await _preview(hub, read, item_id=str(item_id), printer_key=TAPE_SLUG)
        printed = await _preview(hub, printing, item_id=str(item_id), printer_key=TAPE_SLUG)
    finally:
        get_settings.cache_clear()

    assert decode_qr(printed.content) == [code]
    assert decode_qr(shown.content) == ["x" * len(code)]  # same size, nothing of the address
    assert shown.headers.get("X-Labelyard-QR") == "withheld"
    assert "X-Labelyard-QR" not in printed.headers


async def test_inbox_key_is_403(hub: Hub) -> None:
    await _tape_printer()
    item_id = await _line()
    headers = await hub.make_key("inbox")

    preview = await _preview(hub, headers, item_id=str(item_id), printer_key=TAPE_SLUG)
    check = await _check(
        hub, headers, printer_key=TAPE_SLUG, items=[{"id": str(item_id), "version": 1}]
    )

    assert preview.status_code == 403
    assert check.status_code == 403


async def test_unknown_line_is_404(hub: Hub) -> None:
    await _tape_printer()
    headers = await hub.make_key("read")

    response = await _preview(hub, headers, item_id=str(uuid4()), printer_key=TAPE_SLUG)

    assert response.status_code == 404
    assert response.json()["detail"]["error_code"] == "inbox_item_not_found"


async def test_unknown_printer_is_404(hub: Hub) -> None:
    item_id = await _line()
    headers = await hub.make_key("read")

    response = await _preview(hub, headers, item_id=str(item_id), printer_key="nope")

    assert response.status_code == 404
    assert response.json()["detail"]["error_code"] == "printer_not_found"


async def test_tape_and_page_printers_both_work(hub: Hub) -> None:
    await _tape_printer()
    await _page_printer()
    sheet_type = await _sheet_type()
    item_id = await _line()
    headers = await hub.make_key("print")

    tape = await _preview(hub, headers, item_id=str(item_id), printer_key=TAPE_SLUG)
    page = await _preview(
        hub, headers, item_id=str(item_id), printer_key="page-prev", sheet_type=sheet_type
    )
    no_type = await _preview(hub, headers, item_id=str(item_id), printer_key="page-prev")

    assert tape.status_code == 200 and page.status_code == 200
    assert _png_size(tape) != _png_size(page)  # a cell of the sheet, not a tape
    assert decode_qr(page.content) == [STORED_QR]
    assert no_type.status_code == 422
    assert no_type.json()["detail"]["error_code"] == "sheet_type_required"


async def test_tape_without_a_known_width_answers_the_no_tape_error(hub: Hub) -> None:
    await _tape_printer(tape_mm=None)
    item_id = await _line()
    headers = await hub.make_key("read")

    response = await _preview(hub, headers, item_id=str(item_id), printer_key=TAPE_SLUG)

    assert response.status_code == 409


# Pins existing behaviour (no counter-run); still guards the 409 code that clients branch on.
async def test_check_without_a_known_tape_width_is_409_no_tape_loaded(hub: Hub) -> None:
    await _tape_printer(tape_mm=None)
    item_id = await _line()
    headers = await hub.make_key("read")

    response = await _check(
        hub, headers, items=[{"id": str(item_id), "version": 1}], printer_key=TAPE_SLUG
    )

    assert response.status_code == 409, response.text
    assert response.json()["detail"]["error_code"] == "no_tape_loaded"


async def test_a_render_failure_maps_to_the_documented_code(
    hub: Hub, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.api.routes import inbox_preview

    await _tape_printer()
    item_id = await _line()
    headers = await hub.make_key("read")

    def boom(*_a: Any, **_k: Any) -> bytes:
        raise RuntimeError("secret-internal-path /srv/x")

    monkeypatch.setattr(inbox_preview, "_draw_tape", boom)
    response = await _preview(hub, headers, item_id=str(item_id), printer_key=TAPE_SLUG)

    assert response.status_code == 500
    assert response.json()["detail"]["error_code"] == "render_failed"
    assert "secret-internal-path" not in response.text


async def test_check_flags_a_qr_too_long_for_the_tape(hub: Hub) -> None:
    await _tape_printer(tape_mm=62)
    fits = await _line(title="fits")
    long = await _line(title="long", extra={"qr_payload": _DENSE})
    headers = await hub.make_key("read")

    response = await _check(
        hub,
        headers,
        printer_key=TAPE_SLUG,
        items=[{"id": str(fits), "version": 1}, {"id": str(long), "version": 1}],
    )

    assert response.status_code == 200, response.text
    ok, bad = response.json()["results"]
    assert ok["ok"] is True and ok["error_code"] is None
    assert bad["ok"] is False
    assert bad["error_code"] == "qr_payload_too_long"
    assert bad["error_detail"]["max_bytes"] > 0


async def test_check_reports_content_type_data_mismatch(hub: Hub) -> None:
    await _tape_printer()
    item_id = await seed_line(
        "No code",
        layout={"kind": "content_type", "content_type": "qr_only"},
        extra={"title": "No code"},
    )
    headers = await hub.make_key("read")

    response = await _check(
        hub, headers, printer_key=TAPE_SLUG, items=[{"id": str(item_id), "version": 1}]
    )

    (result,) = response.json()["results"]
    assert result["error_code"] == "content_type_data_mismatch"
    assert result["error_detail"]["missing_fields"] == ["qr_payload"]


async def test_check_reports_an_unsupported_tape(hub: Hub) -> None:
    await _tape_printer(tape_mm=7)
    item_id = await _line()
    headers = await hub.make_key("read")

    response = await _check(
        hub, headers, printer_key=TAPE_SLUG, items=[{"id": str(item_id), "version": 1}]
    )

    (result,) = response.json()["results"]
    assert result["ok"] is False
    assert result["error_code"] == "unsupported_tape"


async def test_check_on_a_page_printer_judges_the_cell_and_names_the_cell(
    hub: Hub, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.api.routes import inbox_preview
    from app.printer_backends.exceptions import QrPayloadTooLongError

    await _page_printer()
    sheet_type = await _sheet_type()
    fits = await _line(title="fits")
    no_code = await seed_line(
        "No code",
        layout={"kind": "content_type", "content_type": "qr_only"},
        extra={"title": "No code"},
    )
    long = await _line(title="long")
    headers = await hub.make_key("read")
    real_draw = inbox_preview._draw_cell

    def draw(label: dict[str, Any], kind: Any, w_mm: float, h_mm: float, *rest: Any) -> bytes:
        if label.get("title") == "long":
            raise QrPayloadTooLongError(length=900, max_bytes=300)
        return real_draw(label, kind, w_mm, h_mm, *rest)

    monkeypatch.setattr(inbox_preview, "_draw_cell", draw)
    response = await _check(
        hub,
        headers,
        printer_key="page-prev",
        sheet_type=sheet_type,
        items=[{"id": str(i), "version": 1} for i in (fits, no_code, long)],
    )

    assert response.status_code == 200, response.text
    ok, mismatch, too_long = response.json()["results"]
    assert ok["ok"] is True
    assert mismatch["error_code"] == "content_type_data_mismatch"
    assert mismatch["error_detail"]["missing_fields"] == ["qr_payload"]
    assert too_long["error_code"] == "qr_payload_too_long"
    assert too_long["error_message"] == "The QR payload does not fit the cell."
    assert too_long["error_detail"] == {"length": 900, "max_bytes": 300}


@pytest.mark.parametrize("medium", ["tape", "page"])
async def test_check_renders_inside_the_render_slots_of_its_caller(
    hub: Hub, monkeypatch: pytest.MonkeyPatch, medium: str
) -> None:
    """Up to 50 renders per request run under ``render_slots``, owned by the caller's key."""
    from app.services import render_slots

    if medium == "tape":
        await _tape_printer()
        extra: dict[str, Any] = {"printer_key": TAPE_SLUG}
    else:
        await _page_printer()
        extra = {"printer_key": "page-prev", "sheet_type": await _sheet_type()}
    item_id = await _line()
    headers = await hub.make_key("read")
    seen: list[tuple[str, object]] = []
    real = render_slots.render_bounded

    async def spy(fn: Any, *args: Any, label: str, owner: Any, **kw: Any) -> Any:
        seen.append((label, owner))
        return await real(fn, *args, label=label, owner=owner, **kw)

    monkeypatch.setattr(render_slots, "render_bounded", spy)
    response = await _check(hub, headers, items=[{"id": str(item_id), "version": 1}], **extra)

    assert response.status_code == 200, response.text
    assert response.json()["results"][0]["ok"] is True
    assert len(seen) == 1 and seen[0][0].startswith("inbox line check")
    assert seen[0][1] is not None  # owned by the caller's key, not the shared group


@pytest.mark.parametrize(
    ("error_name", "status", "error_code"),
    [
        ("OwnerRenderStuckError", 429, "too-many-previews"),
        ("RenderUnavailableError", 503, "render-unavailable"),
        ("RenderTimeoutError", 504, "render-timeout"),
    ],
)
async def test_check_refuses_the_whole_request_when_a_render_slot_fails(
    hub: Hub, monkeypatch: pytest.MonkeyPatch, error_name: str, status: int, error_code: str
) -> None:
    """A slot error on a later line answers the request, not a 200 with the earlier verdicts."""
    from app.services import render_slots

    await _tape_printer()
    first = await _line()
    second = await _line(title="Second")
    headers = await hub.make_key("read")
    real = render_slots.render_bounded
    calls = 0

    async def fail_on_the_second(*args: Any, **kwargs: Any) -> Any:
        nonlocal calls
        calls += 1
        if calls == 2:
            raise getattr(render_slots, error_name)
        return await real(*args, **kwargs)

    monkeypatch.setattr(render_slots, "render_bounded", fail_on_the_second)
    response = await _check(
        hub,
        headers,
        printer_key=TAPE_SLUG,
        items=[{"id": str(first), "version": 1}, {"id": str(second), "version": 1}],
    )

    assert calls == 2  # the first line was rendered, the second hit the slot error
    assert response.status_code == status
    assert response.json()["detail"]["error_code"] == error_code
    assert "results" not in response.json()


async def test_preview_and_check_refuse_a_label_line_without_a_content_type_cleanly(
    hub: Hub,
) -> None:
    import app.db.engine as engine_module
    from app.models.inbox import InboxItem
    from sqlalchemy import update

    await _tape_printer()
    item_id = await _line()
    async with engine_module.async_session() as s:  # a row no writer would produce
        await s.execute(update(InboxItem).where(InboxItem.id == item_id).values(layout=None))
        await s.commit()
    headers = await hub.make_key("read")

    preview = await _preview(hub, headers, item_id=str(item_id), printer_key=TAPE_SLUG)
    check = await _check(
        hub, headers, printer_key=TAPE_SLUG, items=[{"id": str(item_id), "version": 1}]
    )

    assert preview.status_code == 422
    assert preview.json()["detail"]["error_code"] == "invalid_request"
    assert check.status_code == 200
    verdict = check.json()["results"][0]
    assert verdict["ok"] is False
    assert verdict["error_code"] == "render_failed"


async def test_check_makes_no_lookup_and_keeps_the_stored_snapshot(hub: Hub) -> None:
    await _tape_printer()
    item_id = await _line(source_app="fakeapp", item_ref="17", refreshable=True)
    headers = await hub.make_key("read")

    response = await _check(
        hub, headers, printer_key=TAPE_SLUG, items=[{"id": str(item_id), "version": 1}]
    )

    assert response.json()["results"][0]["ok"] is True
    assert hub.plugin.calls == []


async def test_check_a_spool_lookup_line_without_swatch_is_not_an_error(hub: Hub) -> None:
    """The print falls back to spool_basic for a lookup line, so the check must not flag it."""
    await _tape_printer(tape_mm=62)
    spool = {"kind": "content_type", "content_type": "spool_classic"}
    looked_up = await seed_line(
        "Spool",
        layout=spool,
        source_app="fakeapp",
        item_ref="5",
        refreshable=True,
        extra={"qr_payload": STORED_QR},
    )
    typed = await seed_line("Spool b", layout=spool, extra={"qr_payload": STORED_QR})
    headers = await hub.make_key("read")

    response = await _check(
        hub,
        headers,
        printer_key=TAPE_SLUG,
        items=[{"id": str(looked_up), "version": 1}, {"id": str(typed), "version": 1}],
    )

    first, second = response.json()["results"]
    assert first["ok"] is True
    assert second["error_code"] == "content_type_data_mismatch"


async def test_check_answers_unknown_and_image_lines_per_line(hub: Hub) -> None:
    await _tape_printer()
    ghost = uuid4()
    headers = await hub.make_key("read")

    response = await _check(
        hub, headers, printer_key=TAPE_SLUG, items=[{"id": str(ghost), "version": 1}]
    )

    (result,) = response.json()["results"]
    assert result["item_id"] == str(ghost)
    assert result["error_code"] == "inbox_item_not_found"


async def test_responses_never_contain_qr_payload(
    hub: Hub, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _tape_printer(tape_mm=62)
    long = await _line(extra={"qr_payload": _DENSE})
    ok = await _line(title="ok")
    headers = await hub.make_key("read")

    check = await _check(
        hub,
        headers,
        printer_key=TAPE_SLUG,
        items=[{"id": str(long), "version": 1}, {"id": str(ok), "version": 1}],
    )
    preview = await _preview(hub, headers, item_id=str(ok), printer_key=TAPE_SLUG)

    assert "qr.example.invalid" not in check.text
    assert "qr.example.invalid" not in "".join(f"{k}={v}" for k, v in preview.headers.items())
    assert '"qr_payload"' not in check.text
    assert _DENSE[27:60] not in check.text
    assert check.json()["results"][0]["error_code"] == "qr_payload_too_long"  # detail exists


async def test_preview_takes_a_direction_and_preset_like_the_batch_route(hub: Hub) -> None:
    await _tape_printer(tape_mm=62)
    item_id = await _line()
    headers = await hub.make_key("print")
    base = {"item_id": str(item_id), "printer_key": TAPE_SLUG}

    default = await _preview(hub, headers, **base)
    along = await _preview(hub, headers, **base, orientation="along")
    small = await _preview(hub, headers, **base, orientation="across", layout_preset="small_qr")

    assert default.status_code == along.status_code == small.status_code == 200
    assert _png_size(along) != _png_size(default)  # 62 mm: across by default, along on request
    assert small.content != default.content  # the chosen preset is drawn


async def test_preview_refuses_across_on_a_narrow_tape_and_a_bad_value(hub: Hub) -> None:
    await _tape_printer(tape_mm=12)
    item_id = await _line()
    headers = await hub.make_key("print")
    base = {"item_id": str(item_id), "printer_key": TAPE_SLUG}

    across = await _preview(hub, headers, **base, orientation="across")
    bad = await _preview(hub, headers, **base, orientation="sideways")

    assert across.status_code == 409
    assert across.json()["detail"]["error_code"] == "unsupported_tape"
    assert bad.status_code == 422


async def test_check_takes_the_same_choice(hub: Hub) -> None:
    await _tape_printer(tape_mm=12)
    item_id = await _line()
    headers = await hub.make_key("read")

    response = await _check(
        hub,
        headers,
        printer_key=TAPE_SLUG,
        orientation="across",
        items=[{"id": str(item_id), "version": 1}],
    )

    assert response.status_code == 200, response.text
    assert response.json()["results"][0]["error_code"] == "unsupported_tape"


# --- a parked Kept line holds no code (spec 8.3): check and preview build it from the address ---

KEPT_REF = "VX2VQF"
KEPT_WEB = "https://kept.example.invalid"
KEPT_THING = {
    "title": "Spray adhesive for 3D print beds 400 ml",
    "primary_id": "In Office",
    "secondary": "Kept VX2VQF",
}


async def _kept_line(**kw: Any) -> Any:
    """A Kept line as the webhook parks it: the snapshot has no QR payload."""
    return await seed_line(
        source_app="kept",
        item_ref=KEPT_REF,
        extra=KEPT_THING,
        layout={"kind": "content_type", "content_type": "qr_three_lines"},
        **kw,
    )


async def _set_kept_web_address(hub: Hub, value: str) -> None:
    import app.db.engine as engine_module

    async with engine_module.async_session() as s:
        await hub.app.state.settings_store.set_many(s, {"integrations.kept.web_url": value})


async def test_check_of_a_parked_kept_line_builds_the_code_from_the_web_address(hub: Hub) -> None:
    await _tape_printer()
    await _set_kept_web_address(hub, KEPT_WEB)
    item_id = await _kept_line()
    headers = await hub.make_key("read")

    response = await _check(
        hub, headers, items=[{"id": str(item_id), "version": 1}], printer_key=TAPE_SLUG
    )

    assert response.status_code == 200, response.text
    (result,) = response.json()["results"]
    assert result["ok"] is True, result  # not "no data for this layout": the code is rebuilt


async def test_preview_of_a_parked_kept_line_draws_the_code_of_the_current_address(
    hub: Hub,
) -> None:
    await _tape_printer()
    await _set_kept_web_address(hub, KEPT_WEB)
    item_id = await _kept_line()
    headers = await hub.make_key("print")

    response = await _preview(hub, headers, item_id=str(item_id), printer_key=TAPE_SLUG)

    assert response.status_code == 200, response.text
    assert decode_qr(response.content) == [f"{KEPT_WEB}/l/{KEPT_REF}"]


async def test_check_of_a_parked_kept_line_without_a_web_address_says_so(hub: Hub) -> None:
    await _tape_printer()
    await _set_kept_web_address(hub, "")
    item_id = await _kept_line()
    headers = await hub.make_key("read")

    response = await _check(
        hub, headers, items=[{"id": str(item_id), "version": 1}], printer_key=TAPE_SLUG
    )

    (result,) = response.json()["results"]
    assert result["ok"] is False
    assert result["error_code"] == "web_address_required", result


async def test_preview_of_a_parked_kept_line_without_a_web_address_is_422(hub: Hub) -> None:
    await _tape_printer()
    await _set_kept_web_address(hub, "")
    item_id = await _kept_line()
    headers = await hub.make_key("read")

    response = await _preview(hub, headers, item_id=str(item_id), printer_key=TAPE_SLUG)

    assert response.status_code == 422, response.text
    assert response.json()["detail"]["error_code"] == "web_address_required", response.text


async def test_a_text_layout_of_a_parked_kept_line_needs_no_web_address(hub: Hub) -> None:
    await _tape_printer()
    await _set_kept_web_address(hub, "")
    item_id = await seed_line(
        source_app="kept",
        item_ref=KEPT_REF,
        extra=KEPT_THING,
        layout={"kind": "content_type", "content_type": "text_two_lines"},
    )
    headers = await hub.make_key("read")

    checked = await _check(
        hub, headers, items=[{"id": str(item_id), "version": 1}], printer_key=TAPE_SLUG
    )
    drawn = await _preview(hub, headers, item_id=str(item_id), printer_key=TAPE_SLUG)

    assert checked.json()["results"][0]["ok"] is True, checked.text
    assert drawn.status_code == 200, drawn.text


async def test_a_stored_code_of_a_kept_line_is_kept_and_needs_no_address(hub: Hub) -> None:
    await _tape_printer()
    await _set_kept_web_address(hub, "")
    item_id = await seed_line(
        source_app="kept",
        item_ref=KEPT_REF,
        extra={**KEPT_THING, "qr_payload": STORED_QR},
        layout={"kind": "content_type", "content_type": "qr_three_lines"},
    )
    headers = await hub.make_key("print")

    drawn = await _preview(hub, headers, item_id=str(item_id), printer_key=TAPE_SLUG)

    assert drawn.status_code == 200, drawn.text
    assert decode_qr(drawn.content) == [STORED_QR]


async def test_a_line_of_another_app_without_a_code_still_has_no_data(hub: Hub) -> None:
    await _tape_printer()
    await _set_kept_web_address(hub, KEPT_WEB)
    item_id = await seed_line(
        source_app="manual",
        item_ref=KEPT_REF,
        extra=KEPT_THING,
        layout={"kind": "content_type", "content_type": "qr_three_lines"},
    )
    headers = await hub.make_key("read")

    response = await _check(
        hub, headers, items=[{"id": str(item_id), "version": 1}], printer_key=TAPE_SLUG
    )

    assert response.json()["results"][0]["error_code"] == "content_type_data_mismatch"


async def test_the_web_address_is_read_from_the_apps_settings_not_a_module_global(
    hub: Hub,
) -> None:
    from app.integrations import links

    await _tape_printer()
    await _set_kept_web_address(hub, KEPT_WEB)
    item_id = await _kept_line()
    headers = await hub.make_key("read")

    # The module-level binding is not consulted. Put back here, before the app stops: a later
    # restore (``monkeypatch``) would bind the stopped app's settings for the tests after this one.
    previous = links.bind_settings(None)
    try:
        response = await _check(
            hub, headers, items=[{"id": str(item_id), "version": 1}], printer_key=TAPE_SLUG
        )
    finally:
        links.bind_settings(previous)

    assert response.json()["results"][0]["ok"] is True, response.text


async def _sheet_check_and_preview(hub: Hub, sheet_type: str) -> tuple[Any, Any]:
    await _page_printer()
    item_id = await _kept_line()
    headers = await hub.make_key("read")
    body = {"printer_key": "page-prev", "sheet_type": sheet_type}
    checked = await _check(hub, headers, items=[{"id": str(item_id), "version": 1}], **body)
    drawn = await _preview(hub, headers, item_id=str(item_id), **body)
    return checked, drawn


async def test_a_sheet_without_qr_draws_a_parked_kept_line_as_text_without_an_address(
    hub: Hub,
) -> None:
    await _set_kept_web_address(hub, "")
    sheet_type = await _sheet_type("acme-noqr", allow_qr=False)

    checked, drawn = await _sheet_check_and_preview(hub, sheet_type)

    assert checked.json()["results"][0]["ok"] is True, checked.text
    assert drawn.status_code == 200, drawn.text


async def test_a_sheet_with_qr_needs_the_address_for_a_parked_kept_line(hub: Hub) -> None:
    await _set_kept_web_address(hub, "")
    sheet_type = await _sheet_type("acme-qr", allow_qr=True)

    checked, drawn = await _sheet_check_and_preview(hub, sheet_type)

    assert checked.json()["results"][0]["error_code"] == "web_address_required", checked.text
    assert drawn.status_code == 422, drawn.text


async def test_a_sheet_with_qr_checks_a_parked_kept_line_with_an_address(hub: Hub) -> None:
    await _set_kept_web_address(hub, KEPT_WEB)
    sheet_type = await _sheet_type("acme-qr2", allow_qr=True)

    checked, drawn = await _sheet_check_and_preview(hub, sheet_type)

    assert checked.json()["results"][0]["ok"] is True, checked.text
    assert drawn.status_code == 200, drawn.text
