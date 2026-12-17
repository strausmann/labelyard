# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Kept's label webhook, part two: real deliveries through the rule set (1.9.0 P5a, #489).

Spec 6.3, 6.4, 8: the signed delivery is read against the payload schema, bound to its target,
decided by the Kept rule set and executed as units (one park unit, one print unit per decision and
copy), each claimed before its effect. A real app and lifespan run against a temp database with a
tape (PT), a roll (QL) and a sheet (IPP) printer (``KeptRig``). Every name, code, secret and id
below is invented.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Awaitable, Callable, Iterator
from typing import Any
from uuid import UUID, uuid4

import pytest
from app.inbox import idempotency as idem
from app.inbox import kept_execute
from app.inbox.service import add_label_line
from app.integrations.kept import once
from app.models.inbox import InboxIdempotency, InboxItem
from app.models.job import Job
from app.models.rules import IntegrationPrintDefault, PrintRule
from app.models.webhook_call import WebhookCall
from app.repositories.write_lock import write_transaction
from app.services.print_service import PrintService
from sqlalchemy import delete, func, select
from sqlmodel import col

from tests.helpers.kept_rig import (
    KeptRig,
    _page_polls_at_once,
    _tape_backend,
    frozen_cap,
    kept_rig,
)
from tests.helpers.kept_sender import delivery_body
from tests.integration.api.test_sheet_types_api import _factory

pytestmark = pytest.mark.asyncio

__all__ = ["_page_polls_at_once", "_tape_backend", "frozen_cap"]

WEB = "https://kept.example.invalid"
WEB_SETTING = {"integrations.kept.web_url": WEB}
L3 = {"kind": "content_type", "content_type": "qr_three_lines"}
L2 = {"kind": "content_type", "content_type": "qr_two_lines"}
L1 = {"kind": "content_type", "content_type": "qr_one_line"}
SHEET_TYPE = "acme-t1"
INBOX = {"target": "inbox", "layout": L3}
CARRIER: set[int] = set()  # the signed times handed out: every body gets its own ``t`` and digest


@pytest.fixture(autouse=True)
def _fresh_cap() -> Iterator[None]:
    """Every test starts with a full cap bucket (the limiter is a module singleton, and with a
    frozen clock nothing refills what an earlier test took)."""
    kept_execute.cap_limiter.clear()
    yield
    kept_execute.cap_limiter.clear()


@pytest.fixture(autouse=True)
def _fresh_clock() -> None:
    """Each test has its own database, so its signed times need not differ from an earlier test's:
    clearing keeps them within minutes of now however many sends ran before."""
    CARRIER.clear()


def now_t() -> int:
    """A signed time never handed out before, the nearest to now (inside the 300 s window).

    ``now - counter`` repeated a value whenever the clock ticked once between two calls (the
    counter rose by one as the clock did), and two sends of identical bytes with one ``t`` are
    one signed message, a repeat of the same delivery.
    """
    t = int(time.time())
    while t in CARRIER:
        t -= 1
    CARRIER.add(t)
    return t


def print_now(printer: str | None, **over: Any) -> dict[str, Any]:
    return {"target": "print_now", "printer": printer, "layout": L3, **over}


def outcome(*decisions: dict[str, Any]) -> dict[str, Any]:
    return {"kind": "print", "decisions": list(decisions)}


def cond(prop: str, op: str, value: Any = None) -> dict[str, Any]:
    return {"property": prop, "op": op, "value": value}


async def set_rules(
    default: dict[str, Any] | None,
    rules: list[tuple[list[dict[str, Any]], dict[str, Any]]] = (),  # type: ignore[assignment]
    *,
    version: int = 1,
) -> list[UUID]:
    """Replace the Kept rule set: ``rules`` are ``(conditions, outcome)`` in order."""
    ids: list[UUID] = []
    async with _factory()() as s:
        await s.execute(delete(PrintRule).where(col(PrintRule.integration) == "kept"))
        await s.execute(
            delete(IntegrationPrintDefault).where(
                col(IntegrationPrintDefault.integration) == "kept"
            )
        )
        if default is not None:
            s.add(IntegrationPrintDefault(integration="kept", decision=default, version=version))
        for position, (conditions, result) in enumerate(rules):
            rule_id = uuid4()
            ids.append(rule_id)
            s.add(
                PrintRule(
                    id=rule_id,
                    integration="kept",
                    position=position,
                    name=f"rule {position}",
                    conditions=conditions,
                    outcome=result,
                )
            )
        await s.commit()
    return ids


async def bump_version() -> None:
    async with _factory()() as s:
        row = await s.get(IntegrationPrintDefault, "kept", populate_existing=True)
        assert row is not None
        row.version += 1
        s.add(row)
        await s.commit()


def body(
    kind: str = "thing",
    *,
    code: str = "K7D2QX",
    name: str = "Cordless drill",
    copies: int = 1,
    details: dict[str, Any] | None = None,
    path: list[str] | None = None,
    target_id: str | None = None,
    location_id: str | None = None,
    **top: Any,
) -> bytes:
    """A real (not test) delivery of ``kind``; the fixture's defaults unless overridden."""
    extra: dict[str, Any] = {"short_code": code, "name": name, "copies": copies, "test": False}
    if details is not None:
        extra["details"] = details
    if path is not None:
        extra["path"] = path
    if target_id is not None:
        extra["id"] = target_id
    if location_id is not None:
        extra["location"] = {"id": location_id, "name": "Home"}
    extra.update(top)
    return delivery_body(kind, **extra)


async def jobs() -> list[Job]:
    async with _factory()() as s:
        rows = await s.execute(select(Job).order_by(col(Job.created_at), col(Job.id)))
        return list(rows.scalars())


async def items() -> list[InboxItem]:
    async with _factory()() as s:
        rows = await s.execute(select(InboxItem).order_by(col(InboxItem.created_at)))
        return list(rows.scalars())


async def kept_rows() -> list[InboxIdempotency]:
    async with _factory()() as s:
        rows = await s.execute(
            select(InboxIdempotency)
            .where(col(InboxIdempotency.scope_key).like("kept-webhook%"))
            .order_by(col(InboxIdempotency.scope_key))
        )
        return list(rows.scalars())


async def unit_names() -> list[str]:
    """The unit names that have a row (``park``, ``print:<decision>:<copy>``)."""
    cut = len(once.UNIT_PREFIX) + 64 + 1  # prefix, the digest ``D0`` and its colon
    return [
        r.scope_key[cut:] for r in await kept_rows() if r.scope_key.startswith(once.UNIT_PREFIX)
    ]


async def calls() -> list[WebhookCall]:
    async with _factory()() as s:
        rows = await s.execute(
            select(WebhookCall)
            .where(col(WebhookCall.route) == "kept/label")
            .order_by(col(WebhookCall.received_at), col(WebhookCall.id))
        )
        return list(rows.scalars())


def code_of(resp: Any) -> str:
    return str(resp.json()["detail"]["error_code"])


def snapshot_of(line: InboxItem) -> dict[str, Any]:
    assert line.snapshot is not None
    return dict(line.snapshot)


def label_of(job: Job) -> dict[str, Any]:
    data = dict(job.payload["label_data"])
    return data


async def until(predicate: Callable[[], Awaitable[bool]], timeout: float = 8.0) -> None:
    async with asyncio.timeout(timeout):
        while not await predicate():
            await asyncio.sleep(0.02)


async def count(model: Any) -> int:
    async with _factory()() as s:
        return int((await s.execute(select(func.count()).select_from(model))).scalar_one())


def rig_with_web(tape: Any, **kw: Any) -> Any:
    return kept_rig(tape, settings={**WEB_SETTING, **kw.pop("settings", {})}, **kw)


async def set_store(rig: KeptRig, values: dict[str, Any]) -> None:
    async with _factory()() as s:
        await rig.app.state.settings_store.set_many(s, values)


async def deliveries(rig: KeptRig, *sends: dict[str, Any]) -> list[Any]:
    return [await rig.send(**send) for send in sends]


# --- routing: which printer class, which label --------------------------------------------------


async def test_thing_to_a_roll_place_to_a_tape_container_to_a_sheet(_tape_backend) -> None:
    rules = [
        ([cond("kind", "is", "thing")], outcome(print_now("ql-1"))),
        ([cond("kind", "is", "place")], outcome(print_now("tape-1"))),
        (
            [cond("kind", "is", "container")],
            outcome(print_now("page-1", sheet_type=SHEET_TYPE, layout=L2)),
        ),
    ]
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(INBOX, rules)
        thing = await rig.send(body("thing"), t=now_t(), delivery="d-thing")
        place = await rig.send(body("place", code="P2D2QX"), t=now_t(), delivery="d-place")
        box = await rig.send(
            body("container", code="C2D2QX", name="Storage box", details={"brand": "Acme"}),
            t=now_t(),
            delivery="d-box",
        )
        for resp in (thing, place, box):
            assert resp.status_code == 202, resp.text
            assert resp.json()["outcome"] == "printed"
            assert len(resp.json()["job_ids"]) >= 1
        rows = await jobs()
    by_id = {str(j.id): j for j in rows}
    assert by_id[thing.json()["job_ids"][0]].printer_id == rig.ql_id
    tape_job = by_id[place.json()["job_ids"][0]]
    assert tape_job.printer_id not in (rig.ql_id, rig.page.page_id)
    assert by_id[box.json()["job_ids"][0]].printer_id == rig.page.page_id
    # the deferred roll job carries the label built from the payload alone
    label = label_of(by_id[thing.json()["job_ids"][0]])
    assert label["primary_id"] == "Cordless drill"
    assert label["qr_payload"] == f"{WEB}/l/K7D2QX"


def _plain(value: Any) -> Any:
    return list(value) if isinstance(value, (list, tuple)) else value


async def test_place_and_container_labels_equal_the_shared_builder(_tape_backend) -> None:
    """Parity beyond the thing: the stored place (tape) and container (sheet) labels are the ones
    the lookup builds, line for line, with the QR under the web address (ADR 0090)."""
    from app.integrations.kept.label import build_kept_label, kept_lines

    rules = [
        ([cond("kind", "is", "place")], outcome(print_now("tape-1"))),
        ([cond("kind", "is", "container")], outcome(print_now("page-1", sheet_type=SHEET_TYPE))),
    ]
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(INBOX, rules)
        place = await rig.send(
            body("place", code="P2D2QX", name="Shelf 2"), t=now_t(), delivery="d-place"
        )
        box = await rig.send(
            body("container", code="C2D2QX", name="Storage box", details={"brand": "Acme"}),
            t=now_t(),
            delivery="d-box",
        )
        assert place.status_code == 202 and box.status_code == 202
        by_id = {str(j.id): j for j in await jobs()}
    # the path of the fixture is Home / Garage / Shelf 2: the location goes, the places stay
    want_place = build_kept_label(
        "place",
        kept_lines(
            "place",
            name="Shelf 2",
            brand="ExampleBrand",
            model="X200",
            place_path=["Garage", "Shelf 2"],
            code="P2D2QX",
        ),
        qr_payload=f"{WEB}/l/P2D2QX",
    ).model_dump(exclude_none=True)
    want_box = build_kept_label(
        "container",
        kept_lines(
            "container",
            name="Storage box",
            brand="Acme",
            model=None,
            place_path=[],
            code="C2D2QX",
        ),
        qr_payload=f"{WEB}/l/C2D2QX",
    ).model_dump(exclude_none=True)
    got_place = label_of(by_id[place.json()["job_ids"][0]])
    got_box = label_of(by_id[box.json()["job_ids"][0]])
    for got, want in ((got_place, want_place), (got_box, want_box)):
        for field in ("title", "primary_id", "secondary", "qr_payload"):
            # a stored job reads lists where the builder holds tuples
            assert _plain(got.get(field)) == _plain(want.get(field)), field
    assert got_place["qr_payload"] == f"{WEB}/l/P2D2QX"
    assert "Garage" in str(got_place) and "Home" not in str(got_place)


async def test_a_long_tag_list_picks_the_same_rule_in_the_receiver_and_the_rule_tester(
    _tape_backend,
) -> None:
    """Codex P2: one normalisation. The tags of this delivery join to more than 512 characters
    and "urgent" is the last one; the receiver and the tester must both see it."""
    from app.inbox.rule_tester import run_test

    tags = [f"shelf-{i:02d}-" + "x" * 50 for i in range(10)] + ["urgent"]
    assert len(", ".join(tags)) > 512
    raw = body(details={"tags": tags})
    async with rig_with_web(_tape_backend) as rig:
        rule_ids = await set_rules(
            INBOX, [([cond("tags", "contains", "urgent")], outcome(print_now("tape-1")))]
        )
        sent = await rig.send(raw, t=now_t(), delivery="d-tags")
        assert sent.status_code == 202 and sent.json()["outcome"] == "printed"
        (logged,) = await calls()
        async with _factory()() as s:
            tested = await run_test(
                s,
                "kept",
                properties=None,
                payload=json.loads(raw),
                store=rig.app.state.settings_store,
            )
    assert logged.rule_id == rule_ids[0]
    assert tested.winner.kind == "rule" and tested.winner.rule_id == rule_ids[0]


async def test_now_t_never_repeats_even_when_the_clock_ticks_between_calls(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Pins the flake behind a 409 kept_rules_changed in CI: identical bytes signed with one ``t``
    are one delivery, so two sends of a test body need two different ``t``."""
    ticks = iter(range(2_000_000_000, 2_000_000_100))
    monkeypatch.setattr(time, "time", lambda: float(next(ticks)))  # +1 s per call
    got = [now_t() for _ in range(20)]
    monkeypatch.setattr(time, "time", lambda: 2_100_000_000.0)  # a stopped clock
    got += [now_t() for _ in range(20)]
    assert len(set(got)) == 40


async def test_no_matching_rule_parks_by_the_preset_default(_tape_backend) -> None:
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(None)  # no stored default: the preset parks everything
        resp = await rig.send(body("place"), t=now_t(), delivery="d-1")
    assert resp.status_code == 202, resp.text
    assert resp.json()["outcome"] == "parked"
    assert len(resp.json()["item_ids"]) == 1 and resp.json()["job_ids"] == []
    (line,) = await items()
    assert (line.source_app, line.origin, line.origin_detail) == ("kept", "webhook", "kept")
    assert line.item_ref == "K7D2QX"
    assert line.layout == {
        "kind": "kept_style",
        "style": "kept",
        "orientation": "auto",
    }  # the kind's own style
    assert snapshot_of(line).get("qr_payload") is None  # a parked line never holds a code
    assert await jobs() == []


async def test_skip_answers_202_skipped_and_is_remembered(_tape_backend) -> None:
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(INBOX, [([cond("kind", "is", "thing")], {"kind": "skip"})])
        first = await rig.send(body(), t=now_t(), delivery="d-skip")
        again = await rig.send(body(), t=now_t(), delivery="d-skip")
    assert first.status_code == 202 and first.json()["outcome"] == "skipped"
    assert first.json()["item_ids"] == [] and first.json()["job_ids"] == []
    assert again.status_code == 200 and again.json()["outcome"] == "duplicate"
    assert await items() == [] and await jobs() == []


async def test_mixed_decisions_park_one_and_print_one(_tape_backend) -> None:
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(
            INBOX, [([cond("kind", "is", "thing")], outcome(INBOX, print_now("tape-1")))]
        )
        resp = await rig.send(body(), t=now_t(), delivery="d-mixed")
    assert resp.status_code == 202, resp.text
    assert resp.json()["outcome"] == "mixed"
    assert len(resp.json()["item_ids"]) == 1 and len(resp.json()["job_ids"]) == 1
    assert sorted(await unit_names()) == ["park", "print:0:0"]


async def test_copies_come_from_kept_not_from_the_decision(_tape_backend) -> None:
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(INBOX, [([], outcome(print_now("tape-1", copies=3)))])
        resp = await rig.send(body(copies=2), t=now_t(), delivery="d-copies")
    assert resp.status_code == 202, resp.text
    assert len(resp.json()["job_ids"]) == 2
    assert len(await jobs()) == 2


async def test_copies_n_means_n_jobs_on_a_roll_and_n_cells_on_a_sheet(_tape_backend) -> None:
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(
            INBOX,
            [
                ([cond("kind", "is", "thing")], outcome(print_now("ql-1"))),
                (
                    [cond("kind", "is", "place")],
                    outcome(print_now("page-1", sheet_type=SHEET_TYPE)),
                ),
            ],
        )
        roll = await rig.send(body(copies=3), t=now_t(), delivery="d-roll")
        sheet = await rig.send(body("place", code="P2D2QX", copies=4), t=now_t(), delivery="d-sh")
        assert len(roll.json()["job_ids"]) == 3 and len(sheet.json()["job_ids"]) == 4

        async def cells() -> bool:
            from tests.helpers.kept_rig import _cells

            return len([c for _code, c in await _cells() if c.source == "kept"]) == 4

        await until(cells)


async def test_copies_above_10_refused_and_nothing_stored(_tape_backend) -> None:
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(INBOX, [([], outcome(print_now("tape-1")))])
        resp = await rig.send(body(copies=11), t=now_t(), delivery="d-many")
    assert resp.status_code == 422 and code_of(resp) == "kept_copies_too_many"
    assert await jobs() == [] and await items() == [] and await kept_rows() == []


async def test_two_identical_container_deliveries_merge_into_one_line_with_added_copies(
    _tape_backend,
) -> None:
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(INBOX)
        args: dict[str, Any] = {
            "code": "C2D2QX",
            "name": "Storage box",
            "details": {"brand": "Acme"},
        }
        first = await rig.send(body("container", copies=6, **args), t=now_t(), delivery="d-a")
        second = await rig.send(body("container", copies=7, **args), t=now_t(), delivery="d-b")
    assert first.json()["item_ids"] == second.json()["item_ids"]
    (line,) = await items()
    assert line.copies == 10  # clamped


async def test_each_decision_builds_its_own_label(_tape_backend) -> None:
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(
            INBOX,
            [([], outcome(print_now("tape-1", layout=L3), print_now("ql-1", layout=L1)))],
        )
        resp = await rig.send(body(), t=now_t(), delivery="d-two")
        assert resp.status_code == 202, resp.text
        rows = await jobs()
    assert sorted(j.payload["content_type"] for j in rows) == ["qr_one_line", "qr_three_lines"]


async def test_a_decisions_content_type_is_fitted_to_the_lines(_tape_backend) -> None:
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(INBOX, [([], outcome(print_now("tape-1", layout=L3)))])
        # a container without brand and model has two lines
        resp = await rig.send(
            body("container", code="C2D2QX", name="Plain box", details={"tags": []}), t=now_t()
        )
        assert resp.status_code == 202, resp.text
        (job,) = await jobs()
    assert job.payload["content_type"] == "qr_two_lines"


async def test_snapshot_has_no_serial_or_purchase(_tape_backend) -> None:
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(INBOX)
        resp = await rig.send(body(), t=now_t(), delivery="d-snap")
        assert resp.status_code == 202, resp.text
        (line,) = await items()
    dumped = json.dumps(snapshot_of(line))
    for secret in ("SN-0000-EXAMPLE", "in_use", "2026-01-15", "G-03"):
        assert secret not in dumped
    assert snapshot_of(line)["primary_id"] == "Cordless drill"  # the name is in primary_id


async def test_the_kept_source_properties_reach_the_rules(_tape_backend) -> None:
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(
            INBOX,
            [
                (
                    [
                        cond("tags", "contains", "tools"),
                        cond("params", "contains", "printer=garage"),
                    ],
                    outcome(print_now("tape-1")),
                )
            ],
        )
        hit = await rig.send(body(params={"printer": "garage"}), t=now_t(), delivery="d-p1")
        miss = await rig.send(body(code="Z2D2QX"), t=now_t(), delivery="d-p2")
    assert hit.json()["outcome"] == "printed"
    assert miss.json()["outcome"] == "parked"


# --- options, connection, targets, limits --------------------------------------------------------


async def test_print_now_container_on_a_roll_uses_the_kept_options(_tape_backend) -> None:
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(INBOX, [([cond("kind", "is", "container")], outcome(print_now("ql-1")))])
        await set_store(
            rig,
            {
                "integrations.kept.label.container.orientation": "along",
                "integrations.kept.label.container.classic_layout_preset": "compact",
            },
        )
        resp = await rig.send(body("container", code="C2D2QX", name="Box"), t=now_t())
        assert resp.status_code == 202, resp.text
        (job,) = await jobs()
    assert job.payload["deferred_options"]["orientation"] == "along"


async def test_the_p5a_executor_reads_the_new_defaults(_tape_backend) -> None:
    """The generic path P5b bridges prints through the kind's direction (``auto`` is none) and
    its Classic preset: the keys the migration writes, as rc.2 read ``orientation`` and
    ``layout_preset``."""
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(INBOX, [([cond("kind", "is", "container")], outcome(print_now("ql-1")))])
        await set_store(
            rig,
            {
                "integrations.kept.label.container.style": "classic",
                "integrations.kept.label.container.orientation": "auto",
                "integrations.kept.label.container.classic_layout_preset": "small_qr",
            },
        )
        resp = await rig.send(body("container", code="C3D2QX", name="Box"), t=now_t())
        assert resp.status_code == 202, resp.text
        (job,) = await jobs()
    options = job.payload["deferred_options"]
    assert options["layout_preset"] == "small_qr"
    assert options.get("orientation") is None


@pytest.mark.parametrize("connected", [False, True])
async def test_refreshable_follows_the_kept_connection(
    _tape_backend, monkeypatch: pytest.MonkeyPatch, connected: bool
) -> None:
    from app.config import get_settings

    from tests.helpers.fake_kept import BASE, TOKEN

    if connected:
        monkeypatch.setenv("LABELYARD_KEPT_URL", BASE)
        monkeypatch.setenv("LABELYARD_KEPT_TOKEN", TOKEN)
    else:
        monkeypatch.delenv("LABELYARD_KEPT_URL", raising=False)
        monkeypatch.delenv("LABELYARD_KEPT_TOKEN", raising=False)
    get_settings.cache_clear()
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(INBOX)
        resp = await rig.send(body(), t=now_t(), delivery="d-ref")
        assert resp.status_code == 202, resp.text
    (line,) = await items()
    assert line.refreshable is connected
    get_settings.cache_clear()


async def test_unprintable_target_503_stores_nothing_and_remembers_nothing(_tape_backend) -> None:
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(
            INBOX,
            [
                ([cond("kind", "is", "thing")], outcome(print_now("tape-1"))),
                ([cond("kind", "is", "place")], outcome(print_now("page-1", sheet_type=None))),
            ],
        )
        async with _factory()() as s:
            from app.models.printer import Printer

            printer = (
                await s.execute(select(Printer).where(col(Printer.slug) == "tape-1"))
            ).scalar_one()
            printer.enabled = False
            s.add(printer)
            await s.commit()
        disabled = await rig.send(body(), t=now_t(), delivery="d-off")
        no_type = await rig.send(body("place", code="P2D2QX"), t=now_t(), delivery="d-no-type")
    assert (disabled.status_code, code_of(disabled)) == (503, "kept_label_printer_unavailable")
    assert (no_type.status_code, code_of(no_type)) == (503, "kept_label_sheet_type_unavailable")
    assert await kept_rows() == [] and await jobs() == [] and await items() == []
    assert [c.reason for c in await calls()] == [
        "kept_label_printer_unavailable",
        "kept_label_sheet_type_unavailable",
    ]


async def test_full_inbox_409_stores_nothing(_tape_backend) -> None:
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(INBOX)
        await set_store(rig, {"inbox.max_items": 1})
        first = await rig.send(body(code="A2D2QX"), t=now_t(), delivery="d-1")
        full = await rig.send(body(code="B2D2QX"), t=now_t(), delivery="d-2")
    assert first.status_code == 202
    assert (full.status_code, code_of(full)) == (409, "inbox_full")
    assert [line.item_ref for line in await items()] == ["A2D2QX"]
    # the refused delivery left no state row, alias or unit behind (only the first one's rows)
    assert len(await kept_rows()) == 4
    assert (await calls())[-1].reason == "inbox_full"


async def test_nested_contents_route_per_kind(_tape_backend) -> None:
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(
            INBOX,
            [
                (
                    [cond("kind", "is", "thing"), cond("location", "is", "Home")],
                    outcome(print_now("tape-1")),
                ),
            ],
        )
        sent = [
            await rig.send(body(code=f"T{i}D2QX", name=f"Thing {i}"), t=now_t(), delivery=f"d-{i}")
            for i in range(3)
        ] + [await rig.send(body("place", code="P2D2QX"), t=now_t(), delivery="d-place")]
    assert [r.json()["outcome"] for r in sent] == ["printed", "printed", "printed", "parked"]


async def test_the_kept_source_lists_the_six_styles_and_no_content_type() -> None:
    from app.inbox.sources import RULE_SOURCES

    source = RULE_SOURCES["kept"]
    assert source.content_types == ()
    assert list(source.styles) == [
        "kept",
        "name_first",
        "headline",
        "kind_bar",
        "tower",
        "classic",
    ]


# --- the QR address (spec 8.3) -------------------------------------------------------------------


async def test_a_tape_print_with_a_qr_layout_and_no_web_address_is_422_web_address_required(
    _tape_backend,
) -> None:
    async with kept_rig(_tape_backend) as rig:  # no web address
        await set_rules(INBOX, [([], outcome(print_now("tape-1")))])
        resp = await rig.send(body(), t=now_t(), delivery="d-422")
    assert resp.status_code == 422, resp.text
    assert code_of(resp) == "web_address_required"
    # nothing at all was stored by the refused fresh delivery
    assert await kept_rows() == [] and await jobs() == [] and await items() == []
    assert (await calls())[-1].reason == "web_address_required"


async def test_the_web_address_refusal_is_checked_before_reserve(
    _tape_backend, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Counter: when the error is raised after ``reserve``, rows are left behind."""
    real_reserve = once.reserve

    async def reserve_then_refuse(*args: Any, **kw: Any) -> Any:
        await real_reserve(*args, **kw)
        from app.services.errors import WebAddressRequiredError

        raise WebAddressRequiredError("web address required")

    monkeypatch.setattr(once, "reserve", reserve_then_refuse)
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(INBOX, [([], outcome(print_now("tape-1")))])
        resp = await rig.send(body(), t=now_t(), delivery="d-late")
    assert resp.status_code != 202
    assert len(await kept_rows()) == 3  # the counter-mutation leaves state row and aliases


async def test_a_qr_sheet_without_a_web_address_fails_the_job_with_web_address_required(
    _tape_backend,
) -> None:
    async with kept_rig(_tape_backend) as rig:
        await set_rules(INBOX, [([], outcome(print_now("page-1", sheet_type=SHEET_TYPE)))])
        resp = await rig.send(body(), t=now_t(), delivery="d-sheet")
        assert resp.status_code == 202, resp.text
        job_id = resp.json()["job_ids"][0]
        from tests.helpers.kept_rig import _job

        async def failed() -> bool:
            return (await _job(job_id)).state == "failed"

        await until(failed)
        row = await _job(job_id)
    assert "web_address_required" in (row.error or "")


async def test_a_sheet_without_qr_prints_the_label_as_text_without_a_web_address(
    _tape_backend,
) -> None:
    from app.sheets import type_service as ts

    from tests.integration.api.test_sheet_print_api import G_SMALL

    async with kept_rig(_tape_backend) as rig:
        async with _factory()() as s:
            await ts.create_type(
                s,
                ts.TypeFields("acme-small", "SM1", "Acme", ["T-1"], None, False),
                G_SMALL,
                actor="t",
            )
        await set_rules(
            INBOX, [([], outcome(print_now("page-1", sheet_type="acme-small", layout=L2)))]
        )
        resp = await rig.send(body(), t=now_t(), delivery="d-text")
        assert resp.status_code == 202, resp.text
        from tests.helpers.kept_rig import page_ends

        row = await page_ends(resp.json()["job_ids"][0], "done")
    assert row.state == "done"


async def test_a_parked_snapshot_holds_no_qr_payload_and_follows_an_address_change(
    _tape_backend,
) -> None:
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(INBOX)
        parked = await rig.send(body(), t=now_t(), delivery="d-park")
        assert parked.status_code == 202
        (line,) = await items()
        assert snapshot_of(line).get("qr_payload") is None
        await set_store(rig, {"integrations.kept.web_url": "https://moved.example.invalid"})
        await set_store(rig, {"inbox.freshness": "snapshot"})
        printed = await rig.client.post(
            "/api/v1/inbox/print/tape-1",
            json={"items": [{"id": str(line.id), "version": line.version}]},
            headers=rig.page.key,
        )
        assert printed.status_code == 202, printed.text
        rows = await jobs()
    assert "https://moved.example.invalid/l/K7D2QX" in json.dumps([r.payload for r in rows])
    assert WEB not in json.dumps([r.payload for r in rows])


async def test_a_parked_line_prints_later_with_the_code_once_the_address_is_set(
    _tape_backend,
) -> None:
    async with kept_rig(_tape_backend) as rig:  # no address when parked
        await set_rules(INBOX)
        parked = await rig.send(body(), t=now_t(), delivery="d-nopark")
        assert parked.status_code == 202, parked.text
        (line,) = await items()
        await set_store(rig, {"integrations.kept.web_url": WEB, "inbox.freshness": "snapshot"})
        printed = await rig.client.post(
            "/api/v1/inbox/print/tape-1",
            json={"items": [{"id": str(line.id), "version": line.version}]},
            headers=rig.page.key,
        )
        assert printed.status_code == 202, printed.text
        rows = await jobs()
    assert f"{WEB}/l/K7D2QX" in json.dumps([r.payload for r in rows])


async def test_the_inbox_row_and_the_sheet_cell_purpose_show_the_name(_tape_backend) -> None:
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(
            INBOX,
            [([cond("kind", "is", "place")], outcome(print_now("page-1", sheet_type=SHEET_TYPE)))],
        )
        thing = await rig.send(body(name="Cordless drill"), t=now_t(), delivery="d-t")
        place = await rig.send(
            body("place", code="P2D2QX", name="Shelf 2"), t=now_t(), delivery="d-p"
        )
        assert thing.status_code == 202 and place.status_code == 202
        listed = await rig.client.get("/api/v1/inbox", headers=rig.page.key)
        from tests.helpers.kept_rig import _cells

        async def cells() -> bool:
            return any(c.source == "kept" for _c, c in await _cells())

        await until(cells)
        purposes = [c.purpose for _c, c in await _cells() if c.source == "kept"]
    assert [line["title"] for line in listed.json()["items"]] == ["Cordless drill"]
    assert purposes == ["Shelf 2"]


# --- once only, with effects ---------------------------------------------------------------------


class _Crash(BaseException):
    pass


Rules = list[tuple[list[dict[str, Any]], dict[str, Any]]]
COPIES5: Rules = [([], outcome(print_now("tape-1")))]
MIXED: Rules = [([], outcome(INBOX, print_now("tape-1")))]


def fail_accept(
    monkeypatch: pytest.MonkeyPatch, nth: int, exc: BaseException | None = None
) -> None:
    """The ``nth`` accept of a deferred job raises before it returns; the others run."""
    real = PrintService.accept_deferred_job
    seen = {"n": 0}

    async def wrapper(self: PrintService, *args: Any, **kw: Any) -> UUID:
        seen["n"] += 1
        if seen["n"] == nth:
            raise exc or RuntimeError("the queue refused the job")
        return await real(self, *args, **kw)

    monkeypatch.setattr(PrintService, "accept_deferred_job", wrapper)


def crash_finalize(monkeypatch: pytest.MonkeyPatch, nth: int, exc: BaseException) -> None:
    """The ``nth`` ``finalize_unit`` raises ``exc`` before it writes (the accept has returned)."""
    real = once.finalize_unit
    seen = {"n": 0}

    async def wrapper(*args: Any, **kw: Any) -> None:
        seen["n"] += 1
        if seen["n"] == nth:
            raise exc
        await real(*args, **kw)

    monkeypatch.setattr(once, "finalize_unit", wrapper)


def digest_of(raw: bytes, t: int) -> str:
    import hashlib

    return hashlib.sha256(f"{t}.".encode() + raw).hexdigest()


async def alias_exists(raw: bytes, t: int) -> bool:
    async with _factory()() as s:
        return await idem.fetch(s, once.signature_scope(digest_of(raw, t))) is not None


def tokens_left() -> float:
    bucket = kept_execute.cap_limiter._buckets.get(kept_execute.CAP_KEY)
    return 120.0 if bucket is None else float(bucket.tokens)


async def test_same_delivery_id_with_a_fresh_body_prints_once(_tape_backend) -> None:
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(INBOX, COPIES5)
        first = await rig.send(body(), t=now_t(), delivery="d-same")
        again = await rig.send(body(name="Cordless drill 2"), t=now_t(), delivery="d-same")
    assert first.status_code == 202
    assert again.status_code == 200 and again.json()["outcome"] == "duplicate"
    assert again.json()["job_ids"] == first.json()["job_ids"]
    assert len(await jobs()) == 1


async def test_a_captured_signed_message_with_a_fresh_delivery_id_prints_once(
    _tape_backend,
) -> None:
    raw, t = body(), now_t()
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(INBOX, COPIES5)
        first = await rig.send(raw, t=t, delivery="d-1")
        replay = await rig.send(raw, t=t, delivery="d-fresh")
    assert first.status_code == 202 and replay.status_code == 200
    assert replay.json()["outcome"] == "duplicate"
    assert len(await jobs()) == 1


async def test_replay_after_a_partial_accept_under_a_new_delivery_id_prints_only_the_missing_copies(
    _tape_backend, monkeypatch: pytest.MonkeyPatch
) -> None:
    raw, t = body(copies=5), now_t()
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(INBOX, COPIES5)
        fail_accept(monkeypatch, 3)
        failed = await rig.send(raw, t=t, delivery="d-1")
        assert (failed.status_code, code_of(failed)) == (409, "kept_delivery_incomplete")
        assert len(await jobs()) == 2  # copies 1 and 2 were accepted
        replay = await rig.send(raw, t=t, delivery="d-replay")
    assert replay.status_code == 202, replay.text
    assert len(replay.json()["job_ids"]) == 5
    assert len(await jobs()) == 5  # 1 and 2 never twice
    assert sorted(await unit_names()) == [f"print:0:{i}" for i in range(5)]


async def test_replay_after_a_mixed_failure_under_a_new_delivery_id_runs_only_the_print_unit(
    _tape_backend, monkeypatch: pytest.MonkeyPatch
) -> None:
    raw, t = body(), now_t()
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(INBOX, MIXED)
        fail_accept(monkeypatch, 1)
        failed = await rig.send(raw, t=t, delivery="d-1")
        assert (failed.status_code, code_of(failed)) == (409, "kept_delivery_incomplete")
        assert len(await items()) == 1 and await jobs() == []  # the park unit is final
        replay = await rig.send(raw, t=t, delivery="d-replay")
    assert replay.status_code == 202, replay.text
    assert replay.json()["outcome"] == "mixed"
    assert len(replay.json()["item_ids"]) == 1 and len(replay.json()["job_ids"]) == 1
    assert len(await items()) == 1 and len(await jobs()) == 1  # nothing parked twice


async def test_a_new_signed_message_with_the_same_delivery_id_resumes_the_same_delivery(
    _tape_backend, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(INBOX, MIXED)
        fail_accept(monkeypatch, 1)
        failed = await rig.send(body(), t=now_t(), delivery="d-try")
        assert (failed.status_code, code_of(failed)) == (409, "kept_delivery_incomplete")
        again = await rig.send(body(name="Cordless drill 2"), t=now_t(), delivery="d-try")
    assert again.status_code == 202, again.text
    assert again.json()["outcome"] == "mixed"
    assert len(await items()) == 1 and len(await jobs()) == 1


async def test_an_appended_bogus_v1_and_a_new_delivery_id_is_a_duplicate(
    _tape_backend,
) -> None:
    from tests.helpers.kept_rig import KEPT_SECRET
    from tests.helpers.kept_sender import sign

    raw, t = body(), now_t()
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(INBOX, COPIES5)
        first = await rig.send(raw, t=t, delivery="d-1")
        padded = await rig.send(
            raw, t=t, delivery="d-2", signature=sign(raw, KEPT_SECRET, t=t) + ",v1=" + "0" * 64
        )
    assert first.status_code == 202
    assert padded.status_code == 200 and padded.json()["outcome"] == "duplicate"
    assert len(await jobs()) == 1


async def test_reordered_and_extra_header_parameters_are_a_duplicate(_tape_backend) -> None:
    from tests.helpers.kept_rig import KEPT_SECRET
    from tests.helpers.kept_sender import sign

    raw, t = body(), now_t()
    mac = sign(raw, KEPT_SECRET, t=t).split("v1=")[1]
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(INBOX, COPIES5)
        first = await rig.send(raw, t=t, delivery="d-1")
        shuffled = await rig.send(
            raw, t=t, delivery="d-2", signature=f"v1={mac},extra=1,t={t},more=x"
        )
    assert first.status_code == 202 and shuffled.status_code == 200
    assert shuffled.json()["outcome"] == "duplicate"
    assert len(await jobs()) == 1


async def test_two_racing_identical_deliveries_produce_one_effect(_tape_backend) -> None:
    raw, t = body(), now_t()
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(INBOX, COPIES5)
        answers = await asyncio.gather(
            rig.send(raw, t=t, delivery="d-race"), rig.send(raw, t=t, delivery="d-race")
        )
    assert sorted(a.status_code for a in answers) == [200, 202]
    assert len(await jobs()) == 1


async def test_a_replay_racing_the_original_under_a_fresh_delivery_id_produces_one_effect(
    _tape_backend,
) -> None:
    raw, t = body(), now_t()
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(INBOX, MIXED)
        answers = await asyncio.gather(
            rig.send(raw, t=t, delivery="d-orig"), rig.send(raw, t=t, delivery="d-other")
        )
    assert sorted(a.status_code for a in answers) == [200, 202]
    assert len(await jobs()) == 1 and len(await items()) == 1


async def test_retry_after_a_503_is_processed_afresh(_tape_backend) -> None:
    raw, t = body(), now_t()
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(INBOX, COPIES5)
        await set_printer_enabled("tape-1", False)
        refused = await rig.send(raw, t=t, delivery="d-503")
        await set_printer_enabled("tape-1", True)
        again = await rig.send(raw, t=t, delivery="d-503")
    assert refused.status_code == 503 and again.status_code == 202
    assert len(await jobs()) == 1


async def test_no_enabled_default_printer_answers_the_kept_503_with_the_one_reason(
    _tape_backend,
) -> None:
    """No default tape printer and an unknown one record the same reason."""
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(INBOX, [([], outcome(print_now(None)))])
        for slug in ("tape-1", "ql-1"):
            await set_printer_enabled(slug, False)
        resp = await rig.send(body(), t=now_t(), delivery="d-nodef")
    assert (resp.status_code, code_of(resp)) == (503, "kept_label_printer_unavailable")
    assert [c.reason for c in await calls()] == ["kept_label_printer_unavailable"]


async def test_a_storage_error_in_the_duplicate_lookup_answers_the_fixed_500(
    _tape_backend, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    from sqlalchemy.exc import OperationalError

    raw, t = body(), now_t()

    async def broken(*_a: Any, **_kw: Any) -> Any:
        raise OperationalError("SELECT secret-sql", {"k": "v"}, Exception("disk full"))

    monkeypatch.setattr(once, "peek_duplicate", broken)
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(INBOX)
        resp = await rig.send(raw, t=t, delivery="d-peek")
    assert (resp.status_code, code_of(resp)) == (500, "kept_label_failed")
    assert [c.reason for c in await calls()] == ["storage_failed"]
    assert digest_of(raw, t) not in caplog.text and "secret-sql" not in caplog.text


async def set_printer_enabled(slug: str, enabled: bool) -> None:
    from app.models.printer import Printer

    async with _factory()() as s:
        printer = (await s.execute(select(Printer).where(col(Printer.slug) == slug))).scalar_one()
        printer.enabled = enabled
        s.add(printer)
        await s.commit()


async def test_crash_between_job_creation_and_finalisation_then_try_again_does_not_print_twice(
    _tape_backend, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(INBOX, COPIES5)
        crash_finalize(monkeypatch, 1, _Crash())
        with pytest.raises(_Crash):
            await rig.send(body(), t=now_t(), delivery="d-crash")
        assert len(await jobs()) == 1  # the job exists, its unit row stays reserved
        again = await rig.send(body(name="Cordless drill 2"), t=now_t(), delivery="d-crash")
    # the delivery cannot say the label printed: it answers incomplete, and prints nothing again
    assert (again.status_code, code_of(again)) == (409, "kept_delivery_incomplete")
    assert len(await jobs()) == 1


async def test_failure_on_the_third_of_five_copies_retries_only_copies_three_to_five(
    _tape_backend, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(INBOX, COPIES5)
        fail_accept(monkeypatch, 3)
        failed = await rig.send(body(copies=5), t=now_t(), delivery="d-five")
        # copies 1 and 2 are queued: "Print" again would repeat them, so it is not a plain 500
        assert (failed.status_code, code_of(failed)) == (409, "kept_delivery_incomplete")
        first_two = {str(j.id) for j in await jobs()}
        (logged,) = await calls()
        assert logged.reason == "delivery_incomplete"
        assert set(logged.job_ids) == first_two and len(first_two) == 2
        retry = await rig.send(body(copies=5, name="Drill"), t=now_t(), delivery="d-five")
    assert retry.status_code == 202, retry.text
    assert len(await jobs()) == 5
    assert first_two <= set(retry.json()["job_ids"]) and len(retry.json()["job_ids"]) == 5


async def test_finalize_unit_raising_after_the_accept_keeps_the_unit_reserved(
    _tape_backend, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(INBOX, COPIES5)
        crash_finalize(monkeypatch, 1, RuntimeError("the database went away"))
        failed = await rig.send(body(), t=now_t(), delivery="d-fin")
        # the job exists and prints: the answer must not invite a second print
        assert (failed.status_code, code_of(failed)) == (409, "kept_delivery_incomplete")
        (logged,) = await calls()
        assert logged.reason == "delivery_incomplete"
        assert set(logged.job_ids) == {str(j.id) for j in await jobs()} and len(logged.job_ids) == 1
        rows = [r for r in await kept_rows() if r.scope_key.startswith(once.UNIT_PREFIX)]
        assert [r.job_ids for r in rows] == [None]  # still reserved
        retry = await rig.send(body(name="Cordless drill 2"), t=now_t(), delivery="d-fin")
    assert (retry.status_code, code_of(retry)) == (409, "kept_delivery_incomplete")
    assert len(await jobs()) == 1  # no double print


async def test_cancellation_after_the_accept_never_releases(
    _tape_backend, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(INBOX, COPIES5)
        crash_finalize(monkeypatch, 1, asyncio.CancelledError())
        with pytest.raises(asyncio.CancelledError):
            await rig.send(body(), t=now_t(), delivery="d-cancel")
        rows = [r for r in await kept_rows() if r.scope_key.startswith(once.UNIT_PREFIX)]
    assert len(rows) == 1 and rows[0].job_ids is None
    assert len(await jobs()) == 1


async def test_cancellation_inside_the_accept_never_releases(
    _tape_backend, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(INBOX, COPIES5)
        fail_accept(monkeypatch, 1, asyncio.CancelledError())
        with pytest.raises(asyncio.CancelledError):
            await rig.send(body(), t=now_t(), delivery="d-cancel-in")
        rows = [r for r in await kept_rows() if r.scope_key.startswith(once.UNIT_PREFIX)]
    assert len(rows) == 1 and rows[0].job_ids is None  # a BaseException releases nothing


async def test_resumed_delivery_that_claims_a_unit_answers_202_with_the_combined_outcome(
    _tape_backend, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(INBOX, MIXED)
        fail_accept(monkeypatch, 1)
        failed = await rig.send(body(), t=now_t(), delivery="d-res")
        assert (failed.status_code, code_of(failed)) == (409, "kept_delivery_incomplete")
        item_ids = [str(i.id) for i in await items()]
        retry = await rig.send(body(name="Cordless drill 2"), t=now_t(), delivery="d-res")
    assert retry.status_code == 202
    assert retry.json()["outcome"] == "mixed"
    assert retry.json()["item_ids"] == item_ids  # the park unit of the earlier try
    assert len(retry.json()["job_ids"]) == 1


async def test_resumed_complete_delivery_answers_200_duplicate(_tape_backend) -> None:
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(INBOX, MIXED)
        first = await rig.send(body(), t=now_t(), delivery="d-done")
        again = await rig.send(body(name="Cordless drill 2"), t=now_t(), delivery="d-done")
    assert first.status_code == 202 and again.status_code == 200
    assert again.json() == {
        "outcome": "duplicate",
        "item_ids": first.json()["item_ids"],
        "job_ids": first.json()["job_ids"],
    }


async def test_expected_units_equal_the_names_the_executor_claims(
    _tape_backend, monkeypatch: pytest.MonkeyPatch
) -> None:
    claimed: list[str] = []
    real = once.claim_unit

    async def spy(session: Any, *, d0: str, unit: str) -> Any:
        claimed.append(unit)
        return await real(session, d0=d0, unit=unit)

    monkeypatch.setattr(once, "claim_unit", spy)
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(INBOX, [([], outcome(INBOX, print_now("tape-1"), print_now("ql-1")))])
        resp = await rig.send(body(copies=3), t=now_t(), delivery="d-units")
        assert resp.status_code == 202, resp.text
        state = next(r for r in await kept_rows() if r.scope_key.startswith(once.STATE_PREFIX))
    _version, expected = once.ExpectedUnits.decode(state.request_hash)
    assert expected.print_copies == (3, 3) and expected.park
    assert claimed == expected.units()
    assert len(resp.json()["job_ids"]) == 6


async def test_a_payload_change_that_moves_the_matched_rule_under_the_same_version_answers_409(
    _tape_backend, monkeypatch: pytest.MonkeyPatch
) -> None:
    rules = [([cond("tags", "contains", "tools")], outcome(print_now("tape-1")))]
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(outcome_default_roll(), rules)
        fail_accept(monkeypatch, 2)
        failed = await rig.send(body(copies=3), t=now_t(), delivery="d-move")
        assert (failed.status_code, code_of(failed)) == (409, "kept_delivery_incomplete")
        # the same delivery, the same target, but the tags changed: another rule (the default
        # prints on the roll) now matches; the version did not change
        moved = await rig.send(body(copies=3, details={"tags": []}), t=now_t(), delivery="d-move")
    assert (moved.status_code, code_of(moved)) == (409, "kept_rules_changed")
    assert len(await jobs()) == 1  # the one accepted copy; nothing on the other printer
    assert (await calls())[-1].reason == "rules_changed_partial"


def outcome_default_roll() -> dict[str, Any]:
    return print_now("ql-1")


async def seed_open_delivery(
    raw: bytes, t: int, *, rules_version: str, fingerprint: str, park: bool = True
) -> str:
    digest = digest_of(raw, t)
    async with _factory()() as s:
        created = await once.reserve(
            s,
            delivery_id="d-seed",
            binding=once.delivery_binding("", "thing", "K7D2QX"),
            digest=digest,
            rules_version=rules_version,
            expected=once.ExpectedUnits(park=park, print_copies=(1,), fingerprint=fingerprint),
        )
        assert isinstance(created, once.Created)
    return digest


async def test_the_zero_unit_rewrite_applies_whatever_differs(_tape_backend) -> None:
    raw, t = body(), now_t()
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(INBOX, COPIES5, version=7)
        digest = await seed_open_delivery(raw, t, rules_version="99", fingerprint="0" * 16)
        resp = await rig.send(raw, t=t, delivery="d-whatever")
        assert resp.status_code == 202, resp.text
        assert resp.json()["outcome"] == "printed"
        async with _factory()() as s:
            state = await idem.fetch(s, once.state_scope(digest))
    assert state is not None
    version, plan = once.ExpectedUnits.decode(state.request_hash)
    assert version == "7" and plan.fingerprint != "0" * 16 and plan.print_copies == (1,)
    assert len(await jobs()) == 1


async def test_a_genuine_repeat_then_a_captured_copy_of_it_under_a_new_id_prints_nothing(
    _tape_backend,
) -> None:
    s0, s1 = body(), body(name="Cordless drill 2")
    t0, t1 = now_t(), now_t()
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(INBOX, COPIES5)
        first = await rig.send(s0, t=t0, delivery="d-A")
        genuine = await rig.send(s1, t=t1, delivery="d-A")
        assert genuine.status_code == 200 and genuine.json()["outcome"] == "duplicate"
        assert await alias_exists(s1, t1)  # the repeat's signed message is remembered
        captured = await rig.send(s1, t=t1, delivery="d-B")
    assert first.status_code == 202
    assert captured.status_code == 200 and captured.json()["outcome"] == "duplicate"
    assert len(await jobs()) == 1


async def refused_repeat_scenarios(rig: KeptRig, monkeypatch: pytest.MonkeyPatch) -> None:
    """A partial delivery of three copies: the first copy accepted, the second raised."""
    await set_rules(INBOX, COPIES5)
    fail_accept(monkeypatch, 2)
    failed = await rig.send(body(copies=3), t=now_t(), delivery="d-A")
    assert failed.status_code == 409
    assert len(await jobs()) == 1


async def test_a_genuine_repeat_refused_by_prepare_then_a_captured_copy_prints_nothing(
    _tape_backend, monkeypatch: pytest.MonkeyPatch
) -> None:
    s1, t1 = body(copies=3, name="Cordless drill 2"), now_t()
    async with rig_with_web(_tape_backend) as rig:
        await refused_repeat_scenarios(rig, monkeypatch)
        await set_printer_enabled("tape-1", False)
        genuine = await rig.send(s1, t=t1, delivery="d-A")
        assert (genuine.status_code, code_of(genuine)) == (503, "kept_label_printer_unavailable")
        assert await alias_exists(s1, t1)
        captured = await rig.send(s1, t=t1, delivery="d-B")
    assert (captured.status_code, code_of(captured)) == (503, "kept_label_printer_unavailable")
    assert len(await jobs()) == 1  # not one more copy


async def test_a_genuine_repeat_refused_by_the_cap_records_its_alias(
    _tape_backend, frozen_cap, monkeypatch: pytest.MonkeyPatch
) -> None:
    s1, t1 = body(copies=3, name="Cordless drill 2"), now_t()
    async with rig_with_web(_tape_backend) as rig:
        await refused_repeat_scenarios(rig, monkeypatch)
        for _ in range(120):
            kept_execute.cap_limiter.check_and_consume_with_retry_after(
                kept_execute.CAP_KEY, limit_per_minute=kept_execute.CAP_PER_MINUTE
            )
        limited = await rig.send(s1, t=t1, delivery="d-A")
        assert limited.status_code == 429 and code_of(limited) == "rate_limit_exceeded"
        assert int(limited.headers["Retry-After"]) >= 1
        assert await alias_exists(s1, t1)
        captured = await rig.send(s1, t=t1, delivery="d-B")
    assert captured.status_code == 429
    assert len(await jobs()) == 1


async def test_a_genuine_repeat_refused_with_rules_changed_records_its_alias(
    _tape_backend, monkeypatch: pytest.MonkeyPatch
) -> None:
    s1, t1 = body(copies=3, name="Cordless drill 2"), now_t()
    async with rig_with_web(_tape_backend) as rig:
        await refused_repeat_scenarios(rig, monkeypatch)
        await bump_version()
        changed = await rig.send(s1, t=t1, delivery="d-A")
        assert (changed.status_code, code_of(changed)) == (409, "kept_rules_changed")
        assert await alias_exists(s1, t1)
        captured = await rig.send(s1, t=t1, delivery="d-B")
    assert (captured.status_code, code_of(captured)) == (409, "kept_rules_changed")
    assert len(await jobs()) == 1


async def test_a_genuine_repeat_refused_as_incomplete_records_its_alias(
    _tape_backend, monkeypatch: pytest.MonkeyPatch
) -> None:
    s1, t1 = body(name="Cordless drill 2"), now_t()
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(INBOX, COPIES5)
        crash_finalize(monkeypatch, 1, _Crash())
        with pytest.raises(_Crash):
            await rig.send(body(), t=now_t(), delivery="d-A")
        incomplete = await rig.send(s1, t=t1, delivery="d-A")
        assert (incomplete.status_code, code_of(incomplete)) == (409, "kept_delivery_incomplete")
        assert await alias_exists(s1, t1)
        captured = await rig.send(s1, t=t1, delivery="d-B")
    assert (captured.status_code, code_of(captured)) == (409, "kept_delivery_incomplete")
    assert len(await jobs()) == 1
    assert [c.reason for c in (await calls())[-2:]] == ["delivery_incomplete"] * 2


async def test_every_answer_for_an_existing_delivery_refunds_the_token_when_no_unit_was_claimed(
    _tape_backend, frozen_cap, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with rig_with_web(_tape_backend) as rig:
        await refused_repeat_scenarios(rig, monkeypatch)
        before = tokens_left()
        await set_printer_enabled("tape-1", False)
        refused = await rig.send(body(copies=3, name="x"), t=now_t(), delivery="d-A")
        assert refused.status_code == 503
        duplicate_ready = tokens_left()
    assert duplicate_ready == before  # the refused answer gave its token back


async def test_a_replay_of_a_completed_delivery_under_a_new_id_does_not_alias_the_unsigned_id(
    _tape_backend,
) -> None:
    s0, t0 = body(), now_t()
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(INBOX, COPIES5)
        first = await rig.send(s0, t=t0, delivery="d-A")
        replay = await rig.send(s0, t=t0, delivery="d-B")
        assert first.status_code == 202 and replay.json()["outcome"] == "duplicate"
        later = await rig.send(body(name="Another print"), t=now_t(), delivery="d-B")
    assert later.status_code == 202, later.text  # B was never aliased: a new delivery
    assert len(await jobs()) == 2


async def test_peek_answers_a_duplicate_for_a_known_digest_whatever_the_delivery_id(
    _tape_backend, frozen_cap, monkeypatch: pytest.MonkeyPatch
) -> None:
    raw, t = body(), now_t()
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(INBOX, COPIES5)
        first = await rig.send(raw, t=t, delivery="d-0")
        assert first.status_code == 202
        writes = {"n": 0}
        real = write_transaction

        def counting(session: Any) -> Any:
            writes["n"] += 1
            return real(session)

        monkeypatch.setattr("app.integrations.kept.once.write_transaction", counting)
        rows_before = len(await kept_rows())
        tokens = tokens_left()
        for i in range(50):
            replay = await rig.send(raw, t=t, delivery=f"fresh-{i}")
            assert replay.status_code == 200 and replay.json()["outcome"] == "duplicate"
        assert writes["n"] == 0
        assert len(await kept_rows()) == rows_before
    assert tokens_left() == tokens  # a duplicate takes none


async def test_peek_does_not_answer_for_an_unknown_digest(_tape_backend) -> None:
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(INBOX, COPIES5)
        await rig.send(body(), t=now_t(), delivery="d-0")
        unknown = await rig.send(
            body(code="Z2D2QX", name="Other", target_id="another-id"), t=now_t(), delivery="d-1"
        )
    assert unknown.status_code == 202 and unknown.json()["outcome"] == "printed"


async def test_the_cap_token_is_consumed_once_across_the_lost_race_loop(
    _tape_backend, monkeypatch: pytest.MonkeyPatch
) -> None:
    taken = {"n": 0}
    real_cap = kept_execute.cap_limiter.check_and_consume_with_retry_after

    def spy(*args: Any, **kw: Any) -> Any:
        taken["n"] += 1
        return real_cap(*args, **kw)

    monkeypatch.setattr(kept_execute.cap_limiter, "check_and_consume_with_retry_after", spy)
    real_reserve = once.reserve
    raced = {"n": 0}

    async def losing_reserve(session: Any, **kw: Any) -> Any:
        raced["n"] += 1
        created = await real_reserve(session, **kw)  # the racer created the delivery first
        if raced["n"] == 1:
            assert isinstance(created, once.Created)
            return once.Existing(created.d0)
        return created

    monkeypatch.setattr(once, "reserve", losing_reserve)
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(INBOX, COPIES5)
        resp = await rig.send(body(), t=now_t(), delivery="d-lost")
    assert resp.status_code == 202, resp.text
    assert taken["n"] == 1 and len(await jobs()) == 1


async def test_an_unexpected_exception_before_the_first_claim_refunds_the_token(
    _tape_backend, monkeypatch: pytest.MonkeyPatch
) -> None:
    refunds = {"n": 0}
    real_refund = kept_execute.cap_limiter.refund

    def spy(*args: Any, **kw: Any) -> None:
        refunds["n"] += 1
        real_refund(*args, **kw)

    monkeypatch.setattr(kept_execute.cap_limiter, "refund", spy)

    async def broken(*_args: Any, **_kw: Any) -> Any:
        raise RuntimeError("unexpected")

    monkeypatch.setattr(once, "reserve", broken)
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(INBOX, COPIES5)
        resp = await rig.send(body(), t=now_t(), delivery="d-boom")
    # a fixed answer, not the framework's raw 500, and the reason in the call log
    assert (resp.status_code, code_of(resp)) == (500, "kept_label_failed")
    assert (await calls())[-1].reason == "storage_failed"
    assert refunds["n"] == 1


async def test_an_unexpected_exception_for_an_existing_delivery_is_a_fixed_500_and_keeps_its_alias(
    _tape_backend, monkeypatch: pytest.MonkeyPatch
) -> None:
    s1, t1 = body(name="Cordless drill 2"), now_t()
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(INBOX, COPIES5)
        assert (await rig.send(body(), t=now_t(), delivery="d-A")).status_code == 202

        async def broken(*_args: Any, **_kw: Any) -> Any:
            raise RuntimeError("the state row vanished")

        monkeypatch.setattr(once, "settle_open", broken)
        resp = await rig.send(s1, t=t1, delivery="d-A")
        assert (resp.status_code, code_of(resp)) == (500, "kept_label_failed")
        assert await alias_exists(s1, t1)  # recorded before the failure, and it stays
    assert len(await jobs()) == 1


async def test_record_test_is_idempotent(_tape_backend) -> None:
    async with rig_with_web(_tape_backend):
        async with _factory()() as s:
            await once.record_test(s, digest="a" * 64)
        before = len(await kept_rows())
        async with _factory()() as s:
            await once.record_test(s, digest="a" * 64)
        assert len(await kept_rows()) == before == 2


# --- rules between tries, crash leftovers, completeness -------------------------------------------


def crash_finalize_delivery(monkeypatch: pytest.MonkeyPatch, exc: BaseException) -> None:
    """The first ``finalize_delivery`` raises ``exc``: every unit is final, the delivery open."""
    real = once.finalize_delivery
    seen = {"n": 0}

    async def wrapper(*args: Any, **kw: Any) -> bool:
        seen["n"] += 1
        if seen["n"] == 1:
            raise exc
        return await real(*args, **kw)

    monkeypatch.setattr(once, "finalize_delivery", wrapper)


async def default_printer_slug() -> str:
    from app.inbox.default_printer import resolve_default_printer_id
    from app.models.printer import Printer

    async with _factory()() as s:
        wanted = UUID(await resolve_default_printer_id(s))
        printer = await s.get(Printer, wanted)
    assert printer is not None
    return printer.slug


async def test_a_run_that_claims_copies_4_and_5_but_leaves_a_reserved_copy_3_answers_409_incomplete(
    _tape_backend, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(INBOX, COPIES5)
        crash_finalize(monkeypatch, 3, _Crash())
        with pytest.raises(_Crash):
            await rig.send(body(copies=5), t=now_t(), delivery="d-leftover")
        assert len(await jobs()) == 3  # copy 3's job exists, its unit row is reserved
        retry = await rig.send(body(copies=5, name="Drill"), t=now_t(), delivery="d-leftover")
        reserved = [
            r
            for r in await kept_rows()
            if r.scope_key.startswith(once.UNIT_PREFIX) and r.job_ids is None
        ]
        state = next(r for r in await kept_rows() if r.scope_key.startswith(once.STATE_PREFIX))
    # copies 4 and 5 were claimed and printed, but copy 3 is unaccounted for: not a 202
    assert (retry.status_code, code_of(retry)) == (409, "kept_delivery_incomplete")
    assert len(await jobs()) == 5 and len(reserved) == 1
    assert state.job_ids is None  # the delivery stays open
    assert (await calls())[-1].reason == "delivery_incomplete"


async def test_resumed_delivery_finding_a_reserved_unit_and_claiming_nothing_answers_409_incomplete(
    _tape_backend, frozen_cap, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(INBOX, COPIES5)
        crash_finalize(monkeypatch, 1, _Crash())
        with pytest.raises(_Crash):
            await rig.send(body(), t=now_t(), delivery="d-res")
        before = tokens_left()
        retry = await rig.send(body(name="Drill"), t=now_t(), delivery="d-res")
        after = tokens_left()
    assert (retry.status_code, code_of(retry)) == (409, "kept_delivery_incomplete")
    assert (await calls())[-1].reason == "delivery_incomplete"
    assert after == before  # no unit was claimed: the token came back


async def test_a_rules_change_between_try_and_retry_answers_409_and_reprints_nothing(
    _tape_backend, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(INBOX, MIXED)
        fail_accept(monkeypatch, 1)
        failed = await rig.send(body(), t=now_t(), delivery="d-rules")
        assert (failed.status_code, code_of(failed)) == (
            409,
            "kept_delivery_incomplete",
        )  # park final, print released
        await bump_version()  # the admin edits the rules
        retry = await rig.send(body(name="Drill"), t=now_t(), delivery="d-rules")
        again = await rig.send(body(name="Drill 3"), t=now_t(), delivery="d-rules")
    for resp in (retry, again):
        assert (resp.status_code, code_of(resp)) == (409, "kept_rules_changed")
        assert resp.json()["detail"]["error_message"].startswith("The rules changed")
    assert len(await items()) == 1 and await jobs() == []  # nothing parked or printed again
    assert [c.reason for c in (await calls())[-2:]] == ["rules_changed_partial"] * 2


async def test_a_new_print_in_kept_after_a_rules_change_starts_a_new_delivery(
    _tape_backend, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(INBOX, MIXED)
        fail_accept(monkeypatch, 1)
        assert (await rig.send(body(), t=now_t(), delivery="d-old")).status_code == 409
        await bump_version()
        fresh = await rig.send(body(), t=now_t(), delivery="d-new")
    assert fresh.status_code == 202, fresh.text
    assert fresh.json()["outcome"] == "mixed" and len(await jobs()) == 1


async def test_an_open_complete_delivery_under_another_version_is_finalised_and_answers_duplicate(
    _tape_backend, monkeypatch: pytest.MonkeyPatch
) -> None:
    rules = [([cond("tags", "contains", "tools")], outcome(print_now("tape-1")))]
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(outcome_default_roll(), rules)
        crash_finalize_delivery(monkeypatch, _Crash())
        with pytest.raises(_Crash):
            await rig.send(body(), t=now_t(), delivery="d-complete")
        await bump_version()  # another version ...
        # ... and another fingerprint: the tags moved the match to the default (the roll)
        again = await rig.send(
            body(details={"tags": []}, name="Drill"), t=now_t(), delivery="d-complete"
        )
        state = next(r for r in await kept_rows() if r.scope_key.startswith(once.STATE_PREFIX))
    assert again.status_code == 200 and again.json()["outcome"] == "duplicate"
    assert len(again.json()["job_ids"]) == 1 and len(await jobs()) == 1
    assert state.job_ids is not None  # finalised by the retry


async def test_a_default_printer_change_between_tries_counts_as_a_fingerprint_difference(
    _tape_backend, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with rig_with_web(_tape_backend) as rig:
        await set_rules({"target": "print_now", "layout": L3})  # no printer: the default one
        fail_accept(monkeypatch, 2)
        failed = await rig.send(body(copies=2), t=now_t(), delivery="d-default")
        assert (failed.status_code, code_of(failed)) == (409, "kept_delivery_incomplete")
        await set_printer_enabled(await default_printer_slug(), False)
        retry = await rig.send(body(copies=2, name="Drill"), t=now_t(), delivery="d-default")
    assert (retry.status_code, code_of(retry)) == (409, "kept_rules_changed")
    assert len(await jobs()) == 1  # nothing reprinted on the new default


async def test_a_partial_pre_accept_failure_then_a_rules_edit_answers_409_and_reprints_nothing(
    _tape_backend, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(INBOX, COPIES5)
        fail_accept(monkeypatch, 3)
        failed = await rig.send(body(copies=5), t=now_t(), delivery="d-partial")
        assert (failed.status_code, code_of(failed)) == (409, "kept_delivery_incomplete")
        rows = [r for r in await kept_rows() if r.scope_key.startswith(once.UNIT_PREFIX)]
        assert len(rows) == 2 and all(r.job_ids is not None for r in rows)  # every row is final
        await bump_version()
        retry = await rig.send(body(copies=5, name="Drill"), t=now_t(), delivery="d-partial")
    # 3 of 5 copies are missing: the delivery is not a duplicate just because its rows are final
    assert (retry.status_code, code_of(retry)) == (409, "kept_rules_changed")
    assert len(await jobs()) == 2


async def test_the_first_rule_edit_while_a_delivery_is_open_changes_the_version_from_0_to_1(
    _tape_backend, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(None, MIXED)  # rules, but no default row: never edited, version 0
        fail_accept(monkeypatch, 1)
        failed = await rig.send(body(), t=now_t(), delivery="d-v0")
        assert (failed.status_code, code_of(failed)) == (409, "kept_delivery_incomplete")
        state = next(r for r in await kept_rows() if r.scope_key.startswith(once.STATE_PREFIX))
        assert state.request_hash.startswith("v=0;")
        async with _factory()() as s:  # the first edit writes the default row with version 1
            s.add(IntegrationPrintDefault(integration="kept", decision=INBOX, version=1))
            await s.commit()
        retry = await rig.send(body(name="Drill"), t=now_t(), delivery="d-v0")
    assert (retry.status_code, code_of(retry)) == (409, "kept_rules_changed")


async def test_an_open_delivery_with_no_unit_rows_resumes_after_the_first_rule_edit(
    _tape_backend,
) -> None:
    raw, t = body(), now_t()
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(None, COPIES5)
        await seed_open_delivery(raw, t, rules_version="0", fingerprint="0" * 16)
        async with _factory()() as s:
            s.add(IntegrationPrintDefault(integration="kept", decision=INBOX, version=1))
            await s.commit()
        resumed = await rig.send(raw, t=t, delivery="d-v0-none")
    assert resumed.status_code == 202 and resumed.json()["outcome"] == "printed"


async def test_park_lines_and_their_row_commit_together(
    _tape_backend, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def broken(*_args: Any, **_kw: Any) -> None:
        raise RuntimeError("the unit row could not be finalised")

    monkeypatch.setattr(once, "finalize_unit_locked", broken)
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(INBOX)
        resp = await rig.send(body(), t=now_t(), delivery="d-atomic")
    assert (resp.status_code, code_of(resp)) == (500, "kept_label_failed")
    assert await items() == []  # neither the lines ...
    assert await kept_rows() == []  # ... nor any row of the delivery remain
    assert (await calls())[-1].reason == "storage_failed"


async def test_park_unit_is_atomic(_tape_backend, monkeypatch: pytest.MonkeyPatch) -> None:
    real = add_label_line
    seen = {"n": 0}

    async def second_fails(*args: Any, **kw: Any) -> Any:
        seen["n"] += 1
        if seen["n"] == 2:
            raise RuntimeError("the second line could not be written")
        return await real(*args, **kw)

    monkeypatch.setattr("app.inbox.kept_execute.add_label_line", second_fails)
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(INBOX, [([], outcome(INBOX, {"target": "inbox", "layout": L1}))])
        resp = await rig.send(body(), t=now_t(), delivery="d-two-lines")
    assert resp.status_code == 500
    assert await items() == [] and await kept_rows() == []  # none of the lines, the unit released


async def test_mixed_delivery_with_a_refused_print_unit_retries_only_the_print_units(
    _tape_backend, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(INBOX, MIXED)
        fail_accept(monkeypatch, 1)
        failed = await rig.send(body(), t=now_t(), delivery="d-mixed-retry")
        assert (failed.status_code, code_of(failed)) == (409, "kept_delivery_incomplete")
        park_row = next(
            r for r in await kept_rows() if r.scope_key.endswith(":park") and r.job_ids is not None
        )
        retry = await rig.send(body(name="Drill"), t=now_t(), delivery="d-mixed-retry")
    assert retry.status_code == 202
    assert len(await items()) == 1 and len(await jobs()) == 1
    assert retry.json()["item_ids"] == [i.removeprefix("i:") for i in park_row.job_ids or []]


async def test_multi_line_delivery_duplicate_returns_all_ids(_tape_backend) -> None:
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(
            INBOX,
            [([], outcome(INBOX, {"target": "inbox", "layout": L1}, print_now("tape-1")))],
        )
        first = await rig.send(body(), t=now_t(), delivery="d-multi")
        again = await rig.send(body(name="Drill"), t=now_t(), delivery="d-multi")
    assert first.status_code == 202 and again.status_code == 200
    assert len(first.json()["item_ids"]) == 2 and len(first.json()["job_ids"]) == 1
    assert again.json()["item_ids"] == first.json()["item_ids"]
    assert again.json()["job_ids"] == first.json()["job_ids"]


async def test_a_peek_does_not_consider_a_partial_delivery_a_duplicate(
    _tape_backend, monkeypatch: pytest.MonkeyPatch
) -> None:
    raw, t = body(copies=2), now_t()
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(INBOX, COPIES5)
        fail_accept(monkeypatch, 2)
        assert (await rig.send(raw, t=t, delivery="d-p")).status_code == 409
        async with _factory()() as s:
            assert await once.peek_duplicate(s, delivery_id="d-x", digest=digest_of(raw, t)) is None
        replay = await rig.send(raw, t=t, delivery="d-other")
    assert replay.status_code == 202 and len(replay.json()["job_ids"]) == 2


async def test_finalize_delivery_requires_completeness(_tape_backend) -> None:
    async with rig_with_web(_tape_backend):
        d0 = "c" * 64
        async with _factory()() as s:
            created = await once.reserve(
                s,
                delivery_id="d-c",
                binding="b" * 64,
                digest=d0,
                rules_version="1",
                expected=once.ExpectedUnits(park=False, print_copies=(5,), fingerprint="0" * 16),
            )
            assert isinstance(created, once.Created)
            for copy in (0, 1, 3, 4):  # copy 2 never claimed: every existing row is final
                unit = f"print:0:{copy}"
                assert isinstance(await once.claim_unit(s, d0=d0, unit=unit), once.Claimed)
                await once.finalize_unit(s, d0=d0, unit=unit, item_ids=[], job_ids=[uuid4()])
            assert await once.finalize_delivery(s, d0=d0, outcome="printed") is False
            assert await once.claim_unit(s, d0=d0, unit="print:0:2")
            await once.finalize_unit(s, d0=d0, unit="print:0:2", item_ids=[], job_ids=[uuid4()])
            assert await once.finalize_delivery(s, d0=d0, outcome="printed") is True


async def test_the_binding_is_computed_from_the_parsed_payload_and_passed_on(_tape_backend) -> None:
    other = "0190f3a2-5b7c-7d10-9e21-000000000099"
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(INBOX, COPIES5)
        first = await rig.send(body(), t=now_t(), delivery="d-bind")
        renamed = await rig.send(body(name="Renamed drill"), t=now_t(), delivery="d-bind")
        other_target = await rig.send(body(target_id=other), t=now_t(), delivery="d-bind")
        other_kind = await rig.send(body("place"), t=now_t(), delivery="d-bind")
    assert first.status_code == 202
    assert renamed.status_code == 200 and renamed.json()["outcome"] == "duplicate"
    assert other_target.status_code == 202 and other_kind.status_code == 202
    # the rename was a repeat; another target id and another kind are new deliveries
    assert len(await jobs()) == 3


async def test_an_exception_after_finalize_delivery_is_logged_and_swallowed_never_released(
    _tape_backend, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    released: list[str] = []
    real_release = once.release_failed

    async def spy(*args: Any, **kw: Any) -> bool:
        released.append("called")
        return await real_release(*args, **kw)

    def publish_raises(*_args: Any, **_kw: Any) -> None:
        raise RuntimeError("the event bus broke")

    monkeypatch.setattr(once, "release_failed", spy)
    monkeypatch.setattr(kept_execute, "publish_changed", publish_raises)
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(INBOX, MIXED)
        resp = await rig.send(body(), t=now_t(), delivery="d-secret-delivery-id")
        state = next(r for r in await kept_rows() if r.scope_key.startswith(once.STATE_PREFIX))
    assert resp.status_code == 202 and resp.json()["outcome"] == "mixed"
    assert released == [] and state.job_ids is not None  # final, never released
    assert "the event bus broke" not in caplog.text  # type names only
    assert "d-secret-delivery-id" not in caplog.text
    assert any("event" in r.getMessage() for r in caplog.records)


async def test_the_print_rules_view_exposes_copies_from_source(_tape_backend) -> None:
    from tests.integration.api.test_sheet_types_api import _insert_key

    async with rig_with_web(_tape_backend) as rig:
        token = await _insert_key(["admin"])
        resp = await rig.client.get("/api/v1/print-rules", headers={"X-Label-Hub-Key": token})
    assert resp.status_code == 200, resp.text
    by_key = {i["integration"]: i for i in resp.json()["integrations"]}
    assert by_key["kept"]["copies_from_source"] is True
    assert by_key["grocy"]["copies_from_source"] is False
    assert by_key["kept"]["layouts"] == [] and by_key["kept"]["layout_kind"] == "kept_style"
    assert [p["name"] for p in by_key["kept"]["properties"]] == [
        "kind",
        "type",
        "place_kind",
        "location",
        "tags",
        "copies",
        "params",
    ]


# --- review round 1 ------------------------------------------------------------------------------


async def test_parked_container_labels_fill_one_sheet_from_the_cart(_tape_backend) -> None:
    from tests.helpers.kept_rig import _cells

    async with rig_with_web(_tape_backend) as rig:
        await set_rules(INBOX)
        for i, code in enumerate(("C2D2QX", "C3D2QX")):
            resp = await rig.send(
                body("container", code=code, name=f"Box {i}", details={"brand": "Acme"}),
                t=now_t(),
                delivery=f"d-box-{i}",
            )
            assert resp.status_code == 202, resp.text
        # the parked snapshots hold no code: the sheet takes the address as it is now
        moved = "https://moved.example.invalid"
        await set_store(rig, {"integrations.kept.web_url": moved, "inbox.freshness": "snapshot"})
        lines = await items()
        printed = await rig.client.post(
            "/api/v1/inbox/sheet/print/page-1",
            json={
                "items": [{"id": str(line.id), "version": line.version} for line in lines],
                "placements": [{"new_sheet": {"type": SHEET_TYPE}}],
            },
            headers=rig.page.key,
        )
        assert printed.status_code == 202, printed.text

        async def two_cells() -> bool:
            return len([c for _code, c in await _cells() if c.source == "kept"]) == 2

        await until(two_cells)
        cells = [(code, c) for code, c in await _cells() if c.source == "kept"]
    assert len({code for code, _c in cells}) == 1  # one sheet
    dumped = json.dumps([c.label for _code, c in cells])
    assert f"{moved}/l/C2D2QX" in dumped and f"{moved}/l/C3D2QX" in dumped
    assert WEB not in dumped


async def test_a_resumed_zero_unit_delivery_that_now_skips_answers_202_skipped(
    _tape_backend,
) -> None:
    raw, t = body(), now_t()
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(INBOX, [([], {"kind": "skip"})])
        await seed_open_delivery(raw, t, rules_version="99", fingerprint="0" * 16)
        resp = await rig.send(raw, t=t, delivery="d-skip-now")
    assert resp.status_code == 202 and resp.json()["outcome"] == "skipped"


async def test_the_inbox_event_is_published_when_the_park_unit_committed_but_the_run_failed(
    _tape_backend, monkeypatch: pytest.MonkeyPatch
) -> None:
    published: list[Any] = []

    def spy(_bus: Any, **kw: Any) -> None:
        published.append(kw)

    monkeypatch.setattr(kept_execute, "publish_changed", spy)
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(INBOX, MIXED)
        fail_accept(monkeypatch, 1)
        failed = await rig.send(body(), t=now_t(), delivery="d-event")
        assert (failed.status_code, code_of(failed)) == (409, "kept_delivery_incomplete")
        (line,) = await items()
    assert [(e["reason"], e["item_ids"]) for e in published] == [("added", [line.id])]


async def test_a_failure_between_claim_and_accept_releases_the_unit(
    _tape_backend, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(INBOX, COPIES5)

        def broken(*_args: Any, **_kw: Any) -> Any:
            raise ValueError("a layout the content type does not know")

        monkeypatch.setattr(kept_execute, "decision_content_type", broken)
        resp = await rig.send(body(), t=now_t(), delivery="d-ct")
    assert (resp.status_code, code_of(resp)) == (500, "kept_label_failed")
    assert await kept_rows() == []  # no unit was claimed, so the whole delivery was released
    assert await jobs() == []


async def test_a_unit_released_before_its_effect_gives_the_cap_token_back(
    _tape_backend, monkeypatch: pytest.MonkeyPatch
) -> None:
    refunds = {"n": 0}
    real_refund = kept_execute.cap_limiter.refund

    def spy(*args: Any, **kw: Any) -> None:
        refunds["n"] += 1
        real_refund(*args, **kw)

    monkeypatch.setattr(kept_execute.cap_limiter, "refund", spy)
    async with rig_with_web(_tape_backend) as rig:
        await set_rules(INBOX)
        await set_store(rig, {"inbox.max_items": 1})
        await rig.send(body(code="A2D2QX"), t=now_t(), delivery="d-1")
        before = refunds["n"]
        full = await rig.send(body(code="B2D2QX"), t=now_t(), delivery="d-2")
    assert (full.status_code, code_of(full)) == (409, "inbox_full")
    assert refunds["n"] == before + 1  # the refused delivery accepted nothing
