# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The Kept facts survive every copy of a label (1.9.0 P5b, #551, Task 4).

A label is copied from raw data to ``LabelData`` in several places (the deferred job, the
request resolver, the inbox snapshot, the sheet item). One dropped ``kept`` would print the
plain label silently, so each copy site has its own assertion here.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID

import pytest
from app.inbox.snapshot import (
    normalised_json,
    snapshot_hash,
    snapshot_to_label,
    snapshot_to_sheet_data,
    to_snapshot,
)
from app.integrations.kept.label import build_kept_facts
from app.printer_backends.snmp_helper import PreflightStatus
from app.schemas.content_type import ContentType
from app.schemas.kept_style import KeptStyle
from app.schemas.label_data import KeptFacts, LabelData
from app.schemas.label_layout import LabelOrientation
from app.schemas.print_request import PrintRequest, RawLabelData
from app.services.layout_engine import LayoutEngine
from app.services.print_service import PrintService

FACTS = build_kept_facts(
    "thing",
    name="Cordless drill",
    brand=None,
    model=None,
    place_path=["UG", "Büro"],
    code="3FHT9Z",
    style=KeptStyle.TOWER,
    orientation=LabelOrientation.ACROSS,
)
RAW = RawLabelData(
    title="UG \u203a B\u00fcro",
    primary_id="Cordless drill",
    secondary=("Kept 3FH-T9Z",),
    kept=FACTS,
)


def _service() -> tuple[PrintService, MagicMock]:
    backend = AsyncMock()
    backend.half_cut_supported = False
    backend.preflight_check = AsyncMock(
        return_value=PreflightStatus(hr_printer_status="idle", loaded_tape_mm=62, error_flags=[])
    )
    queue = MagicMock()
    queue.submit_with_id = AsyncMock()
    store = MagicMock()
    store.save_queued = AsyncMock()
    store.set_queued_payload = AsyncMock(return_value=True)
    store.mark_failed_code = AsyncMock(return_value=True)
    svc = PrintService(
        printer_id=UUID("bbbbbbbb-0000-0000-0000-000000000004"),
        backend=backend,
        queue=queue,
        store=store,
        engine=MagicMock(wraps=LayoutEngine()),
    )
    return svc, store


async def test_accept_deferred_job_keeps_kept() -> None:
    svc, store = _service()
    await svc.accept_deferred_job(
        RAW,
        content_type=ContentType.QR_TWO_LINES,
        source_app="kept",
        api_key_id=None,
        source_ip=None,
    )
    stored: dict[str, Any] = store.save_queued.await_args.args[0].payload["label_data"]
    assert KeptFacts.model_validate(stored["kept"]) == FACTS
    for task in list(svc._deferred):
        await task


async def test_resolve_label_data_keeps_kept() -> None:
    svc, _store = _service()
    request = PrintRequest(content_type=ContentType.QR_TWO_LINES, data=RAW)
    label = await svc._resolve_label_data(request, source_app="kept")
    assert label.kept == FACTS


def test_kept_survives_every_copy() -> None:
    """Raw data, the inbox snapshot, back to a label, and the sheet item keep an equal object."""
    label = LabelData(source_app="kept", **RAW.model_dump())
    assert label.kept == FACTS
    snapshot = to_snapshot(label)  # a LabelData in
    assert snapshot.kept == FACTS
    assert to_snapshot(RAW).kept == FACTS  # a RawLabelData in
    assert to_snapshot(RAW.model_dump()).kept == FACTS  # a mapping in (a stored row)
    assert to_snapshot(json.loads(normalised_json(snapshot))).kept == FACTS  # the stored form
    assert snapshot_to_label(snapshot, source_app="kept").kept == FACTS
    assert snapshot_to_sheet_data(snapshot).kept == FACTS


def test_to_snapshot_bounds_and_drops_what_it_cannot_read() -> None:
    """The one bounds step clips, it never raises: a bad ``kept`` becomes none."""
    good = FACTS.model_dump()
    cut = to_snapshot({"title": "T", "kept": {**good, "place_path": ["s" * 300] * 40}})
    assert cut.kept is not None
    assert all(len(step) <= 60 for step in cut.kept.place_path)
    for bad in ({**good, "code": "nope"}, {**good, "extra": 1}, "text", 5, ["x"]):
        assert to_snapshot({"title": "T", "kept": bad}).kept is None
    assert to_snapshot({"title": "T"}).kept is None


def test_the_stored_form_keeps_kept_and_an_old_snapshot_is_unchanged() -> None:
    stored = json.loads(normalised_json(to_snapshot(RAW)))
    assert KeptFacts.model_validate(stored["kept"]) == FACTS
    old = RawLabelData(title="T", primary_id="P")
    assert "kept" not in json.loads(normalised_json(old))


def test_snapshot_hash_ignores_the_kept_object() -> None:
    """Two snapshots that differ only in ``kept`` merge, and a hash stored earlier stays valid."""
    other = FACTS.model_copy(update={"style": KeptStyle.HEADLINE, "orientation": None})
    plain = RawLabelData(title="T", primary_id="P", secondary=("Kept 3FH-T9Z",))
    with_facts = plain.model_copy(update={"kept": FACTS})
    assert snapshot_hash(with_facts) == snapshot_hash(plain)
    assert snapshot_hash(with_facts) == snapshot_hash(plain.model_copy(update={"kept": other}))
    # the hash of an old-format snapshot is the one this code always computed
    old_form = json.dumps(
        {"items": [], "primary_id": "P", "secondary": ["Kept 3FH-T9Z"], "title": "T"},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    assert snapshot_hash(plain) == hashlib.sha256(old_form.encode("utf-8")).hexdigest()
    # the value computed by the code before the facts existed (pinned, not recomputed)
    assert snapshot_hash(plain) == (
        "02c8d212813dddc89d02f1584f858f2512ec34019970fc29df8c31de81086040"
    )
    # but the content still counts
    assert snapshot_hash(with_facts) != snapshot_hash(plain.model_copy(update={"title": "U"}))


def test_the_stored_label_data_round_trips_for_print_again_and_retry() -> None:
    label = LabelData(source_app="kept", **RAW.model_dump())
    assert LabelData.model_validate(label.model_dump()) == label
    assert LabelData.model_validate(json.loads(label.model_dump_json())) == label
    assert LabelData.model_validate(label.model_dump(mode="json")).kept == FACTS


@pytest.mark.parametrize("kind", ["thing", "place", "container"])
def test_every_kind_round_trips_through_json(kind: str) -> None:
    facts = build_kept_facts(
        kind,  # type: ignore[arg-type]
        name="N",
        brand="B",
        model="M",
        place_path=["A", "B"],
        code="3FHT9Z",
        style=KeptStyle.NAME_FIRST,
        orientation=None,
    )
    assert KeptFacts.model_validate_json(facts.model_dump_json()) == facts


# -- the inbox read says whether a Kept line has facts (the style editor needs them) --------


def _line(
    snapshot: dict[str, Any] | None, source_app: str = "kept", refreshable: bool = True
) -> Any:
    from datetime import UTC, datetime, timedelta

    from app.models.inbox import InboxItem

    now = datetime(2026, 12, 17, tzinfo=UTC)
    return InboxItem(
        id=UUID("aaaaaaaa-0000-4000-8000-000000000001"),
        kind="label",
        source_app=source_app,
        item_ref="3FHT9Z",
        layout=None,
        copies=1,
        snapshot=snapshot,
        snapshot_at=now,
        snapshot_complete=True,
        refreshable=refreshable,
        version=1,
        origin="ui",
        origin_detail=None,
        intended_printer_id=None,
        created_at=now,
        expires_at=now + timedelta(days=10),
        snapshot_hash="h",
    )


@pytest.mark.parametrize("freshness", ["fresh_with_fallback", "fresh", "snapshot"])
@pytest.mark.parametrize("refreshable", [True, False])
@pytest.mark.parametrize("stored", ["facts", "pending", "rc2", "none"])
def test_the_inbox_read_says_whether_the_print_will_draw_a_kept_style(
    freshness: str, refreshable: bool, stored: str
) -> None:
    from app.schemas.inbox import item_read

    with_facts = to_snapshot(LabelData(source_app="kept", **RAW.model_dump()))
    pending = to_snapshot(
        LabelData(source_app="kept", **RAW.model_copy(update={"kept": None}).model_dump())
    )
    # An rc.2 line: the snapshot has no ``kept`` key at all.
    snapshot = {
        "facts": dict(with_facts),
        "pending": dict(pending),
        "rc2": {k: v for k, v in dict(with_facts).items() if k != "kept"},
        "none": None,
    }[stored]
    # The print looks a refreshable line up again unless the setting says "snapshot".
    gets_facts = refreshable and freshness != "snapshot"
    want = stored == "facts" or gets_facts  # stored facts alone suffice
    read = item_read(_line(snapshot, refreshable=refreshable), freshness=freshness)
    assert read.has_kept_facts is want
    # Another integration never has Kept facts (counter-test).
    other = _line(snapshot, source_app="grocy", refreshable=refreshable)
    assert item_read(other, freshness=freshness).has_kept_facts is False


def test_a_kept_line_that_is_not_a_label_never_has_kept_facts() -> None:
    from app.schemas.inbox import item_read

    facts_snapshot = dict(to_snapshot(LabelData(source_app="kept", **RAW.model_dump())))
    line = _line(facts_snapshot)
    line.kind = "image"
    assert item_read(line, freshness="fresh_with_fallback").has_kept_facts is False
    line.kind = "label"  # counter-test: the same line as a label has them
    assert item_read(line, freshness="fresh_with_fallback").has_kept_facts is True
