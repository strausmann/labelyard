# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Sheet preview and print from the inbox (P3 Task 11, spec 8.4).

``POST /api/v1/inbox/sheet/preview/{printer_key}`` and ``.../sheet/print/{printer_key}``.
The app runs with its lifespan, the real print queue and a fake IPP printer behind the page
printer (the sheet print tests' rig), so the stored job rows can be read back. Keys, names and
addresses are invented.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import app.models  # noqa: F401
import httpx
import pytest
from app.api.routes import inbox_sheet as route_module
from app.auth.dependencies import charge_lookup_fan_out as dependencies_charge_lookup_fan_out
from app.inbox.claims import LineRef, claim_lines
from app.models.inbox import InboxItem
from app.models.job import Job
from app.models.printer import Printer
from app.models.printer_status_cache import PrinterStatusCache
from app.models.printer_tray import PrinterTray
from app.models.sheet import Sheet, SheetCell
from app.printer_backends.ipp.attributes import IppStatusRecord
from app.services.errors import LookupCandidate, LookupFailedError
from app.services.producers.ipp_status_producer import _empty_summary
from app.sheets import sheet_service as ss
from app.sheets import type_service as ts
from app.sheets.geometry import Geometry
from app.sheets.sheet_service import MarkedCell
from httpx import ASGITransport
from sqlalchemy import select
from sqlmodel import col

from tests.helpers.fake_ipp_printer import FAKE_URI, FakeIppPrinter
from tests.helpers.modules import rebind
from tests.integration.api.inbox_support import (
    FAKE_APP,
    FakePlugin,
    Hub,
    all_items,
    count,
    revision,
    seed_line,
)

pytestmark = pytest.mark.asyncio

G48 = Geometry("A4", 21000, 29700, 4570, 2120, 4, 12, 4820, 2120, 2130, 985, None, "rectangle")
SLUG = "page-1"
TAPE_SLUG = "tape-x"
QR = "https://qr.example.invalid/stored"
TIMEOUT_S = 15.0
UPSTREAM_SECRET = "upstream-secret-host.example.invalid"


def _factory() -> Any:
    import app.db.engine as engine_module

    return engine_module.async_session


def _record() -> IppStatusRecord:
    summary = _empty_summary().model_copy(
        update={"resolutions_dpi": [600], "pdf_supported": True, "state": "idle"}
    )
    return IppStatusRecord(
        online=True,
        printer_state="idle",
        reasons=[],
        blocking_reason=None,
        warnings=[],
        markers=[],
        trays=[],
        jobs_ahead=0,
        summary=summary,
    )


@dataclass
class Rig:
    hub: Hub
    printer_id: UUID
    headers: dict[str, str]
    reader: dict[str, str]
    events: list[Any] = field(default_factory=list)

    async def preview(
        self, lines: list[tuple[UUID, int]], code: str, *, key: str = SLUG, **extra: Any
    ) -> httpx.Response:
        return await self.hub.client.post(
            f"/api/v1/inbox/sheet/preview/{key}",
            json=self._body(lines, code, **extra),
            headers=extra.pop("headers", None) or self.headers,
        )

    async def print(
        self, lines: list[tuple[UUID, int]], code: str, *, key: str = SLUG, **extra: Any
    ) -> httpx.Response:
        return await self.hub.client.post(
            f"/api/v1/inbox/sheet/print/{key}",
            json=self._body(lines, code, **extra),
            headers=self.headers,
        )

    @staticmethod
    def _body(lines: list[tuple[UUID, int]], code: str, **extra: Any) -> dict[str, Any]:
        extra.pop("headers", None)
        return {
            "items": [{"id": str(i), "version": v} for i, v in lines],
            "placements": [{"sheet": code}],
            **extra,
        }

    async def jobs(self) -> list[Job]:
        async with _factory()() as s:
            return list((await s.execute(select(Job))).scalars().all())

    async def until_cells_used(self, code: str, n: int) -> None:
        async with asyncio.timeout(TIMEOUT_S):
            while True:
                resp = await self.hub.client.get(f"/api/v1/sheets/{code}", headers=self.reader)
                if sum(1 for c in resp.json()["cells"] if c["state"] == "used") >= n:
                    return
                await asyncio.sleep(0.02)


async def _seed_printers() -> UUID:
    async with _factory()() as s:
        await ts.create_type(
            s, ts.TypeFields("acme-t1", "AT1", "Acme", ["T-1"], None, None), G48, actor="t"
        )
        page = Printer(
            id=uuid4(), name="Page", slug=SLUG, model="m", backend="ipp",
            connection={"uri": FAKE_URI, "tls_verify": True},
        )  # fmt: skip
        s.add(page)
        s.add(PrinterTray(printer_id=page.id, tray_key="auto", label="Auto", is_default=True))
        s.add(
            PrinterStatusCache(
                printer_id=page.id,
                parsed=_record().model_dump(mode="json"),
                captured_at=datetime.now(UTC),
            )
        )
        s.add(
            Printer(name="Tape", slug=TAPE_SLUG, model="PT-P750W", backend="ptouch", connection={})
        )
        await s.commit()
        return page.id


@asynccontextmanager
async def running() -> AsyncIterator[Rig]:
    """The app with its lifespan, an IPP page printer in front of the fake, a fake integration."""
    import app.db.engine as engine_module
    import app.db.session as session_module
    from app.integrations import _discover_plugins
    from app.integrations.registry import IntegrationRegistry
    from app.main import create_app

    rebind(session_module, "async_session", engine_module.async_session)
    if not IntegrationRegistry.names():
        _discover_plugins()
    plugin = FakePlugin()
    IntegrationRegistry.register(plugin)
    fake = FakeIppPrinter(job_script=[3, 5, 9])
    printer_id = await _seed_printers()
    app = create_app()._app
    app.state.ipp_transport_factory = lambda _uri: ASGITransport(app=fake)
    try:
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client,
        ):
            hub = Hub(client, app, plugin)
            rig = Rig(hub, printer_id, await hub.make_key("print"), await hub.make_key("read"))
            bus = app.state.event_bus
            real_publish = bus.publish

            def record(channel: str, event: Any) -> Any:
                rig.events.append(event)
                return real_publish(channel, event)

            bus.publish = record
            yield rig
    finally:
        IntegrationRegistry._plugins.pop(FAKE_APP, None)


async def _sheet(used: int = 0) -> str:
    async with _factory()() as s:
        sheet = await ss.create_sheet(
            s,
            type_key="acme-t1",
            version=None,
            id_placement="manual",
            used_cells=[MarkedCell(n) for n in range(1, used + 1)],
            note=None,
            actor="t",
        )
        return sheet.code


async def _park(
    title: str = "Milk",
    *,
    copies: int = 1,
    source_app: str = "manual",
    ref: str | None = None,
    qr: bool = True,
) -> tuple[UUID, int]:
    item_id = await seed_line(
        title,
        copies=copies,
        source_app=source_app,
        item_ref=ref,
        refreshable=ref is not None,
        extra={"qr_payload": QR} if qr else {},
    )
    return item_id, 1


async def _set_freshness(hub: Hub, value: str) -> None:
    async with _factory()() as s:
        await hub.app.state.settings_store.set_many(s, {"inbox.freshness": value})


def _code(response: httpx.Response) -> str:
    return str(response.json()["detail"]["error_code"])


async def _by_id(item_id: UUID) -> InboxItem | None:
    async with _factory()() as s:
        return await s.get(InboxItem, item_id, populate_existing=True)


async def _assert_kept_and_free(*ids: UUID) -> None:
    for item_id in ids:
        row = await _by_id(item_id)
        assert row is not None, "an unprinted line must stay in the inbox"
        assert row.claim_id is None and row.claimed_until is None


async def _sheet_counts() -> tuple[int, int, int]:
    return await count(Sheet), await count(SheetCell), await count(Job)


# ------------------------------------------------------------------ preview


async def test_preview_maps_cells_to_lines_and_writes_nothing() -> None:
    async with running() as rig:
        code = await _sheet(used=10)
        milk = await _park("Milk", copies=2, source_app="grocy", ref="grcy:p:1")
        bread = await _park("Bread")
        await _set_freshness(rig.hub, "snapshot")
        before = (await _sheet_counts(), await revision(), [i.version for i in await all_items()])

        response = await rig.preview([milk, bread], code)

        assert response.status_code == 200, response.text
        body = response.json()
        assert body["placed"] == 3 and body["remaining"] == 0
        (page,) = body["pages"]
        new_cells = [c for c in page["cells"] if c["state"] == "new"]
        assert [c["cell"] for c in new_cells] == [11, 12, 13]
        assert [(m["index"], m["inbox_item_id"], m["copy"]) for m in body["item_map"]] == [
            (0, str(milk[0]), 1),
            (1, str(milk[0]), 2),
            (2, str(bread[0]), 1),
        ]
        assert [(m["source_app"], m["title"]) for m in body["item_map"]] == [
            ("grocy", "Milk"),
            ("grocy", "Milk"),
            ("manual", "Bread"),
        ]
        assert [c["item_index"] for c in new_cells] == [0, 1, 2]  # the map's index
        assert body["next_sheet"] == [] and body["not_printable"] == []
        assert {d["item_id"]: d["data_source"] for d in body["data_sources"]} == {
            str(milk[0]): "snapshot",
            str(bread[0]): "stored",
        }
        assert body["expected_cells"][0]["cells"] == [11, 12, 13]
        # Nothing was written: no sheet, cell or job, no inbox revision or version moved.
        after = (await _sheet_counts(), await revision(), [i.version for i in await all_items()])
        assert after == before
        assert not any(i.claim_id for i in await all_items())


async def test_preview_puts_the_overflow_in_next_sheet_without_a_second_placement() -> None:
    async with running() as rig:
        code = await _sheet(used=46)  # two free cells
        a = await _park("A")
        b = await _park("B", copies=2)
        c = await _park("C")

        response = await rig.preview([a, b, c], code)

        assert response.status_code == 200, response.text
        body = response.json()
        assert len(body["pages"]) == 1  # never a second placement
        assert body["placed"] == 2 and body["remaining"] == 2  # items: A, B, B, C
        # A fully placed; B placed one of two copies; C not at all.
        assert [
            (n["inbox_item_id"], n["copies_placed"], n["copies_total"]) for n in body["next_sheet"]
        ] == [
            (str(b[0]), 1, 2),
            (str(c[0]), 0, 1),
        ]
        assert [m["inbox_item_id"] for m in body["item_map"]] == [str(a[0]), str(b[0])]


async def test_unsupported_content_type_is_not_printable_and_the_rest_is_placed() -> None:
    async with running() as rig:
        code = await _sheet()
        good = await _park("Good")
        # The layout needs a QR code the line does not have: the cell cannot show it.
        bad = await _park("Bad", qr=False)

        response = await rig.preview([bad, good], code)

        assert response.status_code == 200, response.text
        body = response.json()
        assert body["not_printable"] == [
            {"inbox_item_id": str(bad[0]), "reason": "content_type_not_supported", "detail": None}
        ]
        assert body["placed"] == 1
        assert [m["inbox_item_id"] for m in body["item_map"]] == [str(good[0])]
        assert [c["cell"] for c in body["pages"][0]["cells"] if c["state"] == "new"] == [1]


async def test_the_print_answer_lists_the_data_source_of_placed_lines_only() -> None:
    async with running() as rig:
        code = await _sheet()
        good = await _park("Good")
        bad = await _park("Bad", qr=False)  # set aside once the cell cannot show it

        response = await rig.print([bad, good], code)

        assert response.status_code == 202, response.text
        body = response.json()
        assert [n["inbox_item_id"] for n in body["not_printable"]] == [str(bad[0])]
        assert [d["item_id"] for d in body["data_sources"]] == [str(good[0])]


async def test_a_line_set_aside_before_resolving_is_not_charged_a_lookup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from sqlalchemy import update

    async with running() as rig:
        await _set_freshness(rig.hub, "fresh")
        charges: list[int] = []
        real = dependencies_charge_lookup_fan_out

        def spy(auth: Any, lookups: int) -> int:
            charges.append(lookups)
            return real(auth, lookups)

        monkeypatch.setattr(route_module, "charge_lookup_fan_out", spy)
        code = await _sheet()
        looked_up = await _park("Drill", source_app=FAKE_APP, ref="17")
        no_layout = await _park("Odd", source_app=FAKE_APP, ref="18")
        async with _factory()() as s:  # a row no writer would produce: no content type
            await s.execute(
                update(InboxItem).where(col(InboxItem.id) == no_layout[0]).values(layout=None)
            )
            await s.commit()

        response = await rig.preview([looked_up, no_layout], code)

        assert response.status_code == 200, response.text
        assert charges == [1]  # the line that cannot be printed costs no lookup
        assert rig.hub.plugin.calls == ["17"]


async def test_an_image_line_is_not_printable_in_p3() -> None:
    import io

    from app.inbox.images import check_image
    from app.inbox.service import NewImageLine, add_image_line
    from app.repositories.write_lock import write_transaction
    from PIL import Image

    from tests.integration.api.inbox_support import LIMITS

    async with running() as rig:
        code = await _sheet()
        buf = io.BytesIO()
        Image.new("RGB", (4, 3), (10, 20, 30)).save(buf, format="PNG")
        checked = check_image(buf.getvalue(), max_bytes=LIMITS.max_image_bytes)
        async with _factory()() as s:
            async with write_transaction(s):
                added = await add_image_line(
                    s,
                    NewImageLine(
                        source_app="manual",
                        origin="ui",
                        origin_detail=None,
                        image=checked,
                        data=buf.getvalue(),
                        medium_key="sheet:acme-t1",
                    ),
                    limits=LIMITS,
                )
            await s.commit()
        text = await _park("Text")

        response = await rig.preview([(added.item_id, 1), text], code)

        assert response.status_code == 200, response.text
        body = response.json()
        assert body["not_printable"] == [
            {
                "inbox_item_id": str(added.item_id),
                "reason": "image_print_not_available",
                "detail": None,
            }
        ]
        assert body["placed"] == 1
        assert "image_size_mismatch" not in response.text  # B44: no size check in P3


async def test_fresh_mode_marks_unavailable_lines_not_printable() -> None:
    async with running() as rig:
        await _set_freshness(rig.hub, "fresh")
        rig.hub.plugin.behaviour = LookupFailedError(UPSTREAM_SECRET)
        code = await _sheet()
        down = await _park("Drill", source_app=FAKE_APP, ref="17")
        shelf = await _park("Shelf")

        preview = await rig.preview([down, shelf], code)

        assert preview.status_code == 200, preview.text
        assert preview.json()["not_printable"] == [
            {"inbox_item_id": str(down[0]), "reason": "unavailable", "detail": None}
        ]
        assert UPSTREAM_SECRET not in preview.text
        assert preview.json()["placed"] == 1
        # ... and the print refuses (nothing printed, every line kept and free).
        printed = await rig.print([down, shelf], code)
        assert printed.status_code == 503 and _code(printed) == "integration_unavailable"
        assert UPSTREAM_SECRET not in printed.text
        assert await rig.jobs() == []
        await _assert_kept_and_free(down[0], shelf[0])


async def test_upstream_not_found_is_unavailable_in_the_preview_and_404_in_the_print() -> None:
    from app.services.errors import AppLookupNotFoundError

    async with running() as rig:
        await _set_freshness(rig.hub, "fresh")
        rig.hub.plugin.behaviour = AppLookupNotFoundError("gone")
        code = await _sheet()
        gone = await _park("Drill", source_app=FAKE_APP, ref="17")

        preview = await rig.preview([gone], code)
        assert preview.status_code == 200 and preview.json()["pages"] == []
        assert preview.json()["not_printable"][0]["reason"] == "unavailable"

        printed = await rig.print([gone], code)
        assert printed.status_code == 404 and _code(printed) == "app-lookup-not-found"
        await _assert_kept_and_free(gone[0])


@pytest.mark.parametrize("freshness", ["fresh", "fresh_with_fallback"])
async def test_the_preview_names_an_ambiguous_reference_like_the_print_does(freshness: str) -> None:
    from app.services.errors import AmbiguousLookupError

    candidates: list[LookupCandidate] = [
        {"id": 4, "name": "SH-1"},
        {"id": 5, "name": "SH-1 - Box"},
    ]
    async with running() as rig:
        await _set_freshness(rig.hub, freshness)
        rig.hub.plugin.behaviour = AmbiguousLookupError(UPSTREAM_SECRET, candidates, total=2)
        code = await _sheet()
        twice = await _park("Drill", source_app=FAKE_APP, ref="17")

        preview = await rig.preview([twice], code)
        assert preview.status_code == 200, preview.text
        assert preview.json()["not_printable"] == [
            {
                "inbox_item_id": str(twice[0]),
                "reason": "app-lookup-ambiguous",
                "detail": {"candidates": candidates, "total": 2},
            }
        ]
        assert UPSTREAM_SECRET not in preview.text
        printed = await rig.print([twice], code)
        assert printed.status_code == 409 and _code(printed) == "app-lookup-ambiguous"


async def test_an_ambiguous_reference_is_409_in_the_print() -> None:
    from app.services.errors import AmbiguousLookupError

    async with running() as rig:
        await _set_freshness(rig.hub, "fresh")
        rig.hub.plugin.behaviour = AmbiguousLookupError("two locations")
        code = await _sheet()
        twice = await _park("Drill", source_app=FAKE_APP, ref="17")

        printed = await rig.print([twice], code)
        assert printed.status_code == 409 and _code(printed) == "app-lookup-ambiguous"
        assert await rig.jobs() == []
        await _assert_kept_and_free(twice[0])


async def test_read_key_can_preview_but_not_print() -> None:
    import base64

    from tests.helpers.qr_decode import decode_qr

    async with running() as rig:
        code = await _sheet()
        line = await _park("Milk", source_app="grocy", ref="grcy:p:1")
        await _set_freshness(rig.hub, "snapshot")

        # A key that may print sees the code that would print ...
        full = await rig.preview([line], code)
        assert full.status_code == 200, full.text
        assert QR in decode_qr(base64.b64decode(full.json()["pages"][0]["png_base64"]))

        # ... a read key a stand-in of the same size, flagged on the cell (ADR 0033).
        ok = await rig.preview([line], code, headers=rig.reader)
        assert ok.status_code == 200, ok.text
        page = ok.json()["pages"][0]
        assert QR not in decode_qr(base64.b64decode(page["png_base64"]))
        assert [c["qr_withheld"] for c in page["cells"] if c["state"] == "new"] == [True]
        assert "qr_payload" not in ok.text

        refused = await rig.hub.client.post(
            f"/api/v1/inbox/sheet/print/{SLUG}",
            json=rig._body([line], code),
            headers=rig.reader,
        )
        assert refused.status_code == 403
        await _assert_kept_and_free(line[0])
        assert await rig.jobs() == []


async def test_printer_must_be_a_page_printer() -> None:
    async with running() as rig:
        code = await _sheet()
        line = await _park()
        preview = await rig.preview([line], code, key=TAPE_SLUG)
        printed = await rig.print([line], code, key=TAPE_SLUG)
        for response in (preview, printed):
            assert response.status_code == 409 and _code(response) == "media_kind_mismatch"
        row = await _by_id(line[0])
        assert row is not None and row.version == 1  # refused before the claim


# ------------------------------------------------------------------ print


async def test_print_removes_placed_lines_and_keeps_next_sheet_and_not_printable() -> None:
    async with running() as rig:
        code = await _sheet(used=46)  # two free cells
        placed = await _park("Placed")
        bad = await _park("Bad", qr=False)
        later = await _park("Later")
        another = await _park("Another")

        response = await rig.print([placed, bad, later, another], code)

        assert response.status_code == 202, response.text
        body = response.json()
        assert body["placed"] == 2 and body["remaining"] == 1  # Placed and Later; Another waits
        assert [n["inbox_item_id"] for n in body["next_sheet"]] == [str(another[0])]
        assert body["not_printable"] == [
            {"inbox_item_id": str(bad[0]), "reason": "content_type_not_supported", "detail": None}
        ]
        assert body["kept_changed"] == [] and body["unsettled"] == []
        remaining = {i.id for i in await all_items()}
        assert remaining == {bad[0], another[0]}  # printed lines left the inbox
        await _assert_kept_and_free(bad[0], another[0])
        await rig.until_cells_used(code, 48)
        reasons = [
            e.data["reason"] for e in rig.events if getattr(e, "event_type", "") == "inbox.changed"
        ]
        assert "printed" in reasons  # F8: published after the commit


async def test_partly_placed_line_keeps_its_remainder_as_copies_with_a_bumped_version() -> None:
    async with running() as rig:
        code = await _sheet(used=46)  # two free cells
        big = await _park("Big", copies=3)

        response = await rig.print([big], code)

        assert response.status_code == 202, response.text
        body = response.json()
        assert body["placed"] == 2
        assert [(n["copies_placed"], n["copies_total"]) for n in body["next_sheet"]] == [(2, 3)]
        row = await _by_id(big[0])
        assert row is not None, "a partly placed line is not removed"
        assert row.copies == 1  # the unplaced remainder
        assert row.version > 2 and row.claim_id is None  # claim bump 1 -> 2, settle bump -> 3
        # The next scan offers exactly what is left, and prints it.
        again = await rig.print([(big[0], row.version)], await _sheet())
        assert again.status_code == 202 and again.json()["placed"] == 1
        assert await _by_id(big[0]) is None


async def test_two_prints_of_the_same_lines_print_once() -> None:
    async with running() as rig:
        code = await _sheet()
        line = await _park("Milk")
        async with _factory()() as s:
            _, (claimed,) = await claim_lines(
                s, [LineRef(line[0], 1)], bus=None
            )  # print A holds it

        response = await rig.print([(line[0], claimed.version)], code)  # print B

        assert response.status_code == 409 and _code(response) == "inbox_item_printing"
        assert await rig.jobs() == []
        row = await _by_id(line[0])
        assert row is not None and row.claim_id is not None  # the other print keeps its claim


# Pins existing behaviour (no counter-run); still guards removal of the lock and primary key.
async def test_two_sheet_prints_racing_onto_one_sheet_never_share_a_cell() -> None:
    import asyncio

    async with running() as rig:
        code = await _sheet(used=3)
        first = await _park("Milk", copies=2)
        second = await _park("Oat drink", copies=2)

        a, b = await asyncio.gather(rig.print([first], code), rig.print([second], code))

        assert a.status_code == 202 and b.status_code == 202, (a.text, b.text)
        cells = [c for r in (a, b) for page in r.json()["pages"] for c in page["cells"]]
        assert sorted(cells) == [4, 5, 6, 7]  # four distinct cells, none used twice
        async with _factory()() as s:
            stored = (await s.execute(select(SheetCell))).scalars().all()
        assert sorted(c.cell_no for c in stored) == [1, 2, 3, 4, 5, 6, 7]  # 3 used + 4 new
        assert await all_items() == []  # both lines settled


async def test_plan_changed_is_409_and_nothing_printed() -> None:
    async with running() as rig:
        code = await _sheet()
        line = await _park("Milk")
        preview = await rig.preview([line], code)
        expected = preview.json()["expected_cells"]
        expected[0]["cells"] = [5]  # a plan the sheet no longer gives

        response = await rig.print([line], code, expected_cells=expected)

        assert response.status_code == 409 and _code(response) == "plan_changed"
        assert await rig.jobs() == []
        await _assert_kept_and_free(line[0])
        assert await count(SheetCell) == 0


async def test_the_previewed_plan_prints() -> None:
    async with running() as rig:
        code = await _sheet(used=3)
        line = await _park("Milk", copies=2)
        preview = await rig.preview([line], code)
        response = await rig.print([line], code, expected_cells=preview.json()["expected_cells"])
        assert response.status_code == 202, response.text
        assert response.json()["pages"][0]["cells"] == [4, 5]


async def test_stale_version_is_409() -> None:
    async with running() as rig:
        code = await _sheet()
        line = await _park("Milk")
        response = await rig.print([(line[0], 9)], code)
        assert response.status_code == 409 and _code(response) == "inbox_item_changed"
        assert await rig.jobs() == [] and await count(SheetCell) == 0
        await _assert_kept_and_free(line[0])


async def test_job_payload_cells_keep_source_and_ref() -> None:
    async with running() as rig:
        await _set_freshness(rig.hub, "snapshot")
        code = await _sheet()
        drill = await _park("Drill", source_app="grocy", ref="grcy:p:7")
        shelf = await _park("Shelf")

        response = await rig.print([drill, shelf], code)

        assert response.status_code == 202, response.text
        (job,) = await rig.jobs()
        cells = job.payload["detail"]["cells"]
        assert [(c["source"], c["ref"], c["purpose"]) for c in cells] == [
            ("grocy", "grcy:p:7", "Drill"),
            ("manual", None, "Shelf"),
        ]
        assert [c["label_data"]["source_app"] for c in cells] == ["grocy", "manual"]
        assert [c["data_source"] for c in cells] == ["snapshot", "stored"]
        assert job.data_source == "snapshot"  # the worst of the cells


async def test_the_job_stores_the_worst_data_source_of_its_cells() -> None:
    async with running() as rig:
        await _set_freshness(rig.hub, "fresh_with_fallback")
        rig.hub.plugin.behaviour = LookupFailedError(UPSTREAM_SECRET)
        code = await _sheet()
        fallback = await _park("Drill", source_app=FAKE_APP, ref="17")
        stored = await _park("Shelf")

        response = await rig.print([stored, fallback], code)

        assert response.status_code == 202, response.text
        assert {d["item_id"]: d["data_source"] for d in response.json()["data_sources"]} == {
            str(stored[0]): "stored",
            str(fallback[0]): "snapshot_fallback",
        }
        (job,) = await rig.jobs()
        assert job.data_source == "snapshot_fallback"
        assert [c["data_source"] for c in job.payload["detail"]["cells"]] == [
            "stored",
            "snapshot_fallback",
        ]


async def test_fresh_lookup_prints_what_the_source_says_now() -> None:
    async with running() as rig:
        await _set_freshness(rig.hub, "fresh")
        code = await _sheet()
        line = await _park("Old name", source_app=FAKE_APP, ref="17")
        response = await rig.print([line], code)
        assert response.status_code == 202, response.text
        (job,) = await rig.jobs()
        (cell,) = job.payload["detail"]["cells"]
        assert cell["label_data"]["title"] == "Item 17" and job.data_source == "fresh"


async def test_a_looked_up_spool_without_swatch_falls_back_like_the_sheet_route() -> None:
    """Parity: a refreshable line whose layout is a spool layout draws as ``spool_basic`` when
    the lookup carries no spool data, as a lookup item of the existing sheet route does."""
    async with running() as rig:
        await _set_freshness(rig.hub, "snapshot")
        code = await _sheet()
        item_id = await seed_line(
            "Spool",
            source_app=FAKE_APP,
            item_ref="17",
            refreshable=True,
            extra={"qr_payload": QR},
            layout={"kind": "content_type", "content_type": "spool_classic"},
        )
        response = await rig.print([(item_id, 1)], code)
        assert response.status_code == 202, response.text
        (job,) = await rig.jobs()
        (cell,) = job.payload["detail"]["cells"]
        assert cell["content_type"] == "spool_basic"  # drawn as the lookup item of the sheet route
        assert cell["content_type_fallback"] is not None  # and the layout asked for is kept


async def test_a_manual_spool_line_without_swatch_stays_not_printable() -> None:
    async with running() as rig:
        code = await _sheet()
        item_id = await seed_line(
            "Spool",
            extra={"qr_payload": QR},
            layout={"kind": "content_type", "content_type": "spool_classic"},
        )
        response = await rig.preview([(item_id, 1)], code)
        assert response.status_code == 200, response.text
        assert response.json()["not_printable"][0]["reason"] == "content_type_not_supported"


async def test_fresh_mode_lookups_are_charged_to_the_key(monkeypatch: pytest.MonkeyPatch) -> None:
    """F11: lookups made under a fresh mode count against the caller's fan-out budget (preview
    and print), and the charge comes before the first lookup."""
    async with running() as rig:
        await _set_freshness(rig.hub, "fresh")
        charges: list[tuple[int, int]] = []
        real = dependencies_charge_lookup_fan_out

        def spy(auth: Any, lookups: int) -> int:
            charges.append((lookups, len(rig.hub.plugin.calls)))
            return real(auth, lookups)

        monkeypatch.setattr(route_module, "charge_lookup_fan_out", spy)
        code = await _sheet()
        lines = [await _park(f"L{i}", source_app=FAKE_APP, ref=str(i)) for i in range(3)]
        manual = await _park("Shelf")

        preview = await rig.preview([*lines, manual], code, headers=rig.reader)
        assert preview.status_code == 200, preview.text
        assert charges == [(3, 0)]  # three refreshable lines, none looked up yet
        printed = await rig.print([*lines, manual], code)
        assert printed.status_code == 202, printed.text
        assert [c[0] for c in charges] == [3, 3]


async def test_a_refused_fan_out_charge_looks_nothing_up_and_keeps_the_lines(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from fastapi import HTTPException

    async with running() as rig:
        await _set_freshness(rig.hub, "fresh")

        def refuse(_auth: Any, _lookups: int) -> int:
            raise HTTPException(429, detail={"error_code": "rate_limit_exceeded"})

        monkeypatch.setattr(route_module, "charge_lookup_fan_out", refuse)
        code = await _sheet()
        line = await _park("Drill", source_app=FAKE_APP, ref="17")
        response = await rig.print([line], code)
        assert response.status_code == 429 and _code(response) == "rate_limit_exceeded"
        assert rig.hub.plugin.calls == [] and await rig.jobs() == []
        await _assert_kept_and_free(line[0])


async def test_lookup_network_error_under_fresh_keeps_lines() -> None:
    async with running() as rig:
        await _set_freshness(rig.hub, "fresh")
        rig.hub.plugin.behaviour = httpx.ConnectError(UPSTREAM_SECRET)
        code = await _sheet()
        line = await _park("Drill", source_app=FAKE_APP, ref="17")
        try:
            response = await rig.print([line], code)
        except httpx.ConnectError:  # an unmapped error is a bug, never an answer with the text
            pytest.fail("a network error of the lookup must be answered, not raised")
        assert response.status_code >= 500
        assert UPSTREAM_SECRET not in response.text
        assert await rig.jobs() == []
        await _assert_kept_and_free(line[0])


async def test_queue_refusal_releases_the_claim_and_keeps_the_lines(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with running() as rig:
        code = await _sheet()
        line = await _park("Milk")

        async def refuse(*_a: Any, **_k: Any) -> Any:
            from app.sheets.errors import PrinterUnavailableError

            raise PrinterUnavailableError()

        monkeypatch.setattr(rig.hub.app.state.print_queue, "submit_page_job", refuse)
        response = await rig.print([line], code)
        assert response.status_code == 409 and _code(response) == "printer-unavailable"
        await _assert_kept_and_free(line[0])
        assert await count(SheetCell) == 0  # nothing stays reserved


async def test_partial_print_removes_only_queued_copies(monkeypatch: pytest.MonkeyPatch) -> None:
    """A ``502 print_interrupted`` counts only the pages named in ``error_detail.job_ids``."""
    from app.sheets.errors import PrintInterruptedError

    async with running() as rig:
        code = await _sheet(used=46)
        queued_line = await _park("Queued")
        other = await _park("Other")
        job_id = str(uuid4())

        async def interrupted(*_a: Any, **_k: Any) -> Any:
            # The page was queued (its row exists, with the cells it holds), then the print
            # stopped: the error names the page's job.
            async with _factory()() as s:
                s.add(
                    Job(
                        id=UUID(job_id),
                        printer_id=rig.printer_id,
                        payload={"detail": {"cells": [{"cell": 1}]}},  # the first item only
                    )
                )
                await s.commit()
            raise PrintInterruptedError(str(uuid4()), [job_id])

        monkeypatch.setattr(
            "app.sheets.print_service.print_sheets",
            interrupted,
        )
        response = await rig.print([queued_line, other], code)

        assert response.status_code == 502 and _code(response) == "print_interrupted"
        assert response.json()["detail"]["error_detail"]["job_ids"] == [job_id]
        assert await _by_id(queued_line[0]) is None  # its page was queued: removed
        await _assert_kept_and_free(other[0])  # not in a queued page: kept, claim given back


async def test_an_interrupted_print_without_a_queued_page_keeps_everything(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.sheets.errors import PrintInterruptedError

    async with running() as rig:
        code = await _sheet()
        line = await _park("Milk")

        async def interrupted(*_a: Any, **_k: Any) -> Any:
            raise PrintInterruptedError(str(uuid4()), [])

        monkeypatch.setattr("app.sheets.print_service.print_sheets", interrupted)
        response = await rig.print([line], code)
        assert response.status_code == 502
        await _assert_kept_and_free(line[0])


async def test_a_failed_finish_is_retried_once_then_reported_unsettled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from unittest.mock import AsyncMock

    async with running() as rig:
        code = await _sheet()
        line = await _park("Milk")
        finish = AsyncMock(side_effect=RuntimeError("database is locked"))
        monkeypatch.setattr(route_module, "finish_print", finish)

        response = await rig.print([line], code)

        assert response.status_code == 202, response.text  # the queue took it
        assert finish.await_count == 2
        assert [UUID(i) for i in response.json()["unsettled"]] == [line[0]]
        row = await _by_id(line[0])
        assert row is not None and row.claim_id is not None  # claim held: no instant reprint


async def test_the_answers_never_carry_a_qr_payload() -> None:
    async with running() as rig:
        code = await _sheet()
        line = await _park("Milk")
        preview = await rig.preview([line], code)
        printed = await rig.print([line], code)
        for response in (preview, printed):
            assert QR not in response.text and "qr_payload" not in response.text


@pytest.mark.parametrize("layout", [None, {"kind": "content_type"}, {"content_type": "nonsense"}])
async def test_a_line_without_a_usable_content_type_is_set_aside_not_a_500(
    layout: dict[str, str] | None,
) -> None:
    """The sheet path sees the tape path's three damaged layouts: set aside, never a 500."""
    import app.db.engine as engine_module
    from sqlalchemy import update

    async with running() as rig:
        code = await _sheet()
        good = await _park("Good")
        bad = await _park("Bad")
        async with engine_module.async_session() as s:  # a row no writer would produce
            await s.execute(
                update(InboxItem).where(col(InboxItem.id) == bad[0]).values(layout=layout)
            )
            await s.commit()
        expected = [
            {"inbox_item_id": str(bad[0]), "reason": "content_type_not_supported", "detail": None}
        ]

        preview = await rig.preview([good, bad], code)
        assert preview.status_code == 200, preview.text
        assert preview.json()["not_printable"] == expected

        printed = await rig.print([good, bad], code)
        assert printed.status_code == 202, printed.text
        assert printed.json()["not_printable"] == expected
        assert printed.json()["placed"] == 1
