# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The source-neutral executor of the print inbox (``app.inbox.execute``, P5a Task 1).

``prepare`` takes the 503 texts of its caller, so the Grocy webhook and the Kept webhook each
answer in their own words; everything else is the former Grocy code moved unchanged.
"""

from __future__ import annotations

import logging
from types import SimpleNamespace
from typing import Any, Literal, cast
from uuid import UUID, uuid4

import pytest
from app.auth.dependencies import AuthContext
from app.inbox import execute, grocy_execute
from app.inbox.execute import PageTarget, RefusalTexts, TapeTarget, choose, combine, prepare
from app.inbox.rules import (
    Condition,
    Decision,
    PrintOutcome,
    ResolvedDecision,
    Rule,
    RuleSet,
    SkipOutcome,
)
from app.schemas.content_type import ContentType
from app.schemas.print_request import RawLabelData
from app.sheets.grocy_sheet import GrocySheetLabels
from fastapi import HTTPException

TEXTS = RefusalTexts(
    printer_code="other_printer_unavailable",
    printer_text="Another printer sentence.",
    sheet_code="other_sheet_unavailable",
    sheet_text="Another sheet sentence.",
)
SESSION: Any = None  # the stubbed repositories never touch it
LAYOUT = {"kind": "content_type", "content_type": "qr_two_lines"}


def _auth(allowed: list[str] | None = None) -> AuthContext:
    return AuthContext(
        source="api-key",
        scope="print",
        api_key_id=uuid4(),
        ip="127.0.0.1",
        allowed_printer_ids=allowed or [],
    )


def _decision(
    *,
    printer: str | None = "p1",
    sheet_type: str | None = None,
    target: Literal["print_now", "inbox"] = "print_now",
) -> ResolvedDecision:
    return ResolvedDecision(
        target=target,
        printer=printer,
        sheet_type=sheet_type,
        layout=LAYOUT,
        cut="printer_default",
        copies=1,
    )


def _printer(*, enabled: bool = True) -> Any:
    return SimpleNamespace(id=uuid4(), enabled=enabled, backend="page")


def _request(service: Any = object()) -> Any:
    runtime = SimpleNamespace(print_service_for=lambda _pid: service)
    return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(printer_runtime=runtime)))


def _refusal(exc: pytest.ExceptionInfo[HTTPException]) -> tuple[int, str, str]:
    detail: Any = exc.value.detail
    return exc.value.status_code, detail["error_code"], detail["error_message"]


def _patch_lookup(
    monkeypatch: pytest.MonkeyPatch, printers: dict[str, Any], *, page: bool = False
) -> list[str]:
    seen: list[str] = []

    async def get_by_slug(_session: Any, slug: str) -> Any:
        seen.append(slug)
        return printers.get(slug)

    monkeypatch.setattr("app.inbox.execute.printers_repo.get_by_slug", get_by_slug)
    monkeypatch.setattr(execute, "is_page_printer", lambda _p: page)
    return seen


@pytest.mark.asyncio
async def test_prepare_uses_the_refusal_texts_it_is_given(monkeypatch: pytest.MonkeyPatch) -> None:
    printer = _printer()
    _patch_lookup(monkeypatch, {"page": printer}, page=True)

    async def no_type(_session: Any, _key: str) -> None:
        return None

    monkeypatch.setattr("app.inbox.execute.types_repo.get_by_key", no_type)
    with pytest.raises(HTTPException) as unknown:
        await prepare(
            _request(), SESSION, _auth(), [_decision(printer="nope")], rule_id=None, texts=TEXTS
        )
    assert _refusal(unknown) == (503, "other_printer_unavailable", "Another printer sentence.")
    with pytest.raises(HTTPException) as no_sheet:
        await prepare(
            _request(), SESSION, _auth(), [_decision(printer="page")], rule_id=None, texts=TEXTS
        )
    assert _refusal(no_sheet) == (503, "other_sheet_unavailable", "Another sheet sentence.")


@pytest.mark.asyncio
async def test_prepare_checks_every_print_now_before_returning(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ok = _printer()
    seen = _patch_lookup(monkeypatch, {"ok": ok})
    decisions = [_decision(printer="ok"), _decision(printer="gone")]
    with pytest.raises(HTTPException) as refused:
        await prepare(_request(), SESSION, _auth(), decisions, rule_id=None, texts=TEXTS)
    assert _refusal(refused)[1] == "other_printer_unavailable"
    assert seen == ["ok", "gone"]  # the first passed, the second refused: nothing was returned
    prepared = await prepare(
        _request(),
        SESSION,
        _auth(),
        [_decision(printer="ok")],
        rule_id=None,
        texts=TEXTS,
    )
    assert isinstance(prepared[0].target, TapeTarget)


@pytest.mark.asyncio
async def test_unknown_printer_refused_before_the_access_check(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_lookup(monkeypatch, {})
    restricted = _auth([str(uuid4())])  # would be 403 for any printer it can find
    with pytest.raises(HTTPException) as refused:
        await prepare(
            _request(),
            SESSION,
            restricted,
            [_decision(printer="nope")],
            rule_id=None,
            texts=TEXTS,
        )
    assert _refusal(refused)[0] == 503
    existing = _printer()
    _patch_lookup(monkeypatch, {"p1": existing})
    with pytest.raises(HTTPException) as forbidden:
        await prepare(_request(), SESSION, restricted, [_decision()], rule_id=None, texts=TEXTS)
    assert _refusal(forbidden)[1] == "printer_not_allowed"


@pytest.mark.asyncio
async def test_a_page_printer_with_a_known_sheet_type_is_a_page_target(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    printer = _printer()
    _patch_lookup(monkeypatch, {"page": printer}, page=True)

    async def known(_session: Any, _key: str) -> Any:
        return SimpleNamespace(archived_at=None)

    monkeypatch.setattr("app.inbox.execute.types_repo.get_by_key", known)
    (prepared,) = await prepare(
        _request(),
        SESSION,
        _auth(),
        [_decision(printer="page", sheet_type="acme")],
        rule_id=None,
        texts=TEXTS,
    )
    assert prepared.target == PageTarget(printer=printer, sheet_type="acme")


@pytest.mark.parametrize(
    ("printed", "parked", "duplicate", "want"),
    [
        (True, True, False, "mixed"),
        (True, False, False, "printed"),
        (True, False, True, "printed"),
        (False, True, False, "parked"),
        (False, False, True, "duplicate"),
        (False, False, False, "rejected"),
    ],
)
def test_combine_table(printed: bool, parked: bool, duplicate: bool, want: str) -> None:
    assert combine(printed=printed, parked=parked, duplicate=duplicate) == want


def test_choose_skips_a_rule_the_engine_cannot_evaluate(caplog: pytest.LogCaptureFixture) -> None:
    # ``contains`` is no operator of an enum property: the engine raises for a stored rule like it
    broken = Rule(
        id=uuid4(),
        position=0,
        enabled=True,
        conditions=[Condition(property="label_type", op="contains", value="SECRET")],
        outcome=PrintOutcome(decisions=[Decision(target="inbox", layout=LAYOUT)]),
    )
    good = Rule(id=uuid4(), position=1, enabled=True, conditions=[], outcome=SkipOutcome())
    rule_set = RuleSet(
        integration="grocy",
        version=1,
        default=Decision(target="inbox", layout=LAYOUT),
        rules=[broken, good],
    )
    caplog.set_level(logging.WARNING)
    assert choose(rule_set, {"label_type": "chore"}) is good
    assert str(broken.id) in caplog.text
    assert "SECRET" not in caplog.text


def test_grocy_refusal_texts_are_pinned() -> None:
    sheet_text = "The sheet type for Grocy labels is not set, unknown or archived in Labelyard."
    want = RefusalTexts(
        printer_code="grocy_label_printer_unavailable",
        printer_text="The printer for this Grocy label is not available.",
        sheet_code="grocy_label_sheet_type_unavailable",
        sheet_text=sheet_text,
    )
    assert want == grocy_execute.GROCY_TEXTS


@pytest.mark.parametrize("source", ["grocy", "kept"])
@pytest.mark.asyncio
async def test_the_sheet_item_carries_the_source_hint_and_actor(
    source: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    captured: dict[str, Any] = {}

    async def fake_print_sheets(_factory: Any, **kw: Any) -> None:
        captured.update(kw)

    monkeypatch.setattr("app.sheets.grocy_sheet.print_service.print_sheets", fake_print_sheets)
    printer = SimpleNamespace(id=uuid4(), enabled=True)

    class _Session:
        async def __aenter__(self) -> _Session:
            return self

        async def __aexit__(self, *_a: Any) -> None:
            return None

        async def get(self, _model: Any, _pk: UUID) -> Any:
            return printer

        async def commit(self) -> None:
            return None

    sheets = GrocySheetLabels(
        cast(Any, lambda: _Session()),
        SimpleNamespace(is_identity_held=lambda _pid: False),
        SimpleNamespace(),
        None,
        SimpleNamespace(get=lambda _key: "en"),
    )

    async def choose_none(*_a: Any, **_kw: Any) -> None:
        return None

    monkeypatch.setattr("app.sheets.grocy_sheet.choose_grocy_sheet", choose_none)
    await sheets._complete(
        uuid4(),
        printer.id,
        sheet_type="acme",
        raw=RawLabelData(title="T", primary_id="1", qr_payload="x"),
        content_type=ContentType.QR_TWO_LINES,
        ref="r",
        api_key_id=None,
        source_ip=None,
        source=source,
    )
    assert captured["actor"] == source
    assert [h.source_app for h in captured["item_hints"]] == [source]
    assert captured["source_app"] == source


class _RecordingStore:
    def __init__(self) -> None:
        self.saved: list[Any] = []

    async def save_queued(self, job: Any) -> None:
        self.saved.append(job)


def _sheet_labels(store: _RecordingStore, monkeypatch: pytest.MonkeyPatch) -> GrocySheetLabels:
    async def no_task(*_a: Any, **_kw: Any) -> None:
        return None

    sheets = GrocySheetLabels(
        cast(Any, None), SimpleNamespace(), cast(Any, store), None, SimpleNamespace()
    )
    monkeypatch.setattr(sheets, "_complete", no_task)
    monkeypatch.setattr(sheets, "_publish_failed", lambda *_a, **_kw: None)
    return sheets


@pytest.mark.parametrize(("kwargs", "want"), [({}, "grocy"), ({"source": "kept"}, "kept")])
@pytest.mark.asyncio
async def test_accept_stores_the_source_in_the_payload(
    kwargs: dict[str, Any], want: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = _RecordingStore()
    sheets = _sheet_labels(store, monkeypatch)
    printer: Any = SimpleNamespace(id=uuid4())
    await sheets.accept(
        printer,
        sheet_type="acme",
        raw=RawLabelData(title="T", primary_id="1", qr_payload="x"),
        content_type=ContentType.QR_TWO_LINES,
        ref="r",
        api_key_id=None,
        source_ip=None,
        **kwargs,
    )
    (job,) = store.saved
    assert job.payload["source"] == want
    assert job.payload["label_data"]["source_app"] == want


@pytest.mark.parametrize(("kwargs", "want"), [({}, "grocy"), ({"source": "kept"}, "kept")])
@pytest.mark.asyncio
async def test_record_failed_stores_the_source_in_the_payload(
    kwargs: dict[str, Any], want: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = _RecordingStore()
    sheets = _sheet_labels(store, monkeypatch)
    await sheets.record_failed(
        uuid4(), "code", message="m", api_key_id=None, source_ip=None, **kwargs
    )
    (job,) = store.saved
    assert job.payload["source"] == want
    assert job.payload["label_data"] == {"source_app": want}
