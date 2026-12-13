# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Unit-Tests für den Batch-Dispatcher.

Phase 1k.1a Task 17: MixedTapeSizesError + tape-consistency-Check entfernt.
dispatch_batch nimmt jetzt gemischte ContentTypes entgegen und delegiert
sofort an service.submit_batch_job(items, half_cut=...).
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from app.schemas.content_type import ContentType
from app.schemas.print_request import PrintRequest, RawLabelData
from app.services.batch_dispatch import BatchItemMeta, dispatch_batch


class TestBatchDispatch:
    @pytest.mark.asyncio
    async def test_mixed_content_types_all_accepted(self) -> None:
        """Gemischte ContentTypes dürfen in einem Batch kombiniert werden."""
        service = AsyncMock()
        job_ids = [uuid4(), uuid4()]
        service.submit_batch_job = AsyncMock(return_value=job_ids)
        items = [
            PrintRequest(
                content_type=ContentType.QR_TWO_LINES,
                data=RawLabelData(
                    primary_id="A",
                    title="T",
                    qr_payload="https://example.com/a",
                ),
            ),
            PrintRequest(
                content_type=ContentType.QR_ONLY,
                data=RawLabelData(qr_payload="https://example.com/b"),
            ),
        ]
        await dispatch_batch(service=service, items=items)
        service.submit_batch_job.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_empty_items_rejected(self) -> None:
        """Leere Item-Liste löst ValueError aus."""
        service = AsyncMock()
        with pytest.raises(ValueError, match="at least one"):
            await dispatch_batch(service=service, items=[])

    @pytest.mark.asyncio
    async def test_single_item_dispatched(self) -> None:
        """Ein einzelnes Item wird korrekt an submit_batch_job weitergeleitet."""
        service = AsyncMock()
        job_ids = [uuid4()]
        service.submit_batch_job = AsyncMock(return_value=job_ids)
        items = [
            PrintRequest(
                content_type=ContentType.TEXT_ONE_LINE,
                data=RawLabelData(primary_id="X"),
            ),
        ]
        await dispatch_batch(service=service, items=items)
        service.submit_batch_job.assert_awaited_once()
        call_args = service.submit_batch_job.call_args
        # Erstes Positional-Argument sind unsere Items
        assert call_args.args[0] == items

    @pytest.mark.asyncio
    async def test_return_value_forwarded(self) -> None:
        """Rückgabe von submit_batch_job wird 1:1 weitergereicht."""
        service = AsyncMock()
        expected_job_ids = [uuid4(), uuid4(), uuid4()]
        service.submit_batch_job = AsyncMock(return_value=expected_job_ids)
        items = [
            PrintRequest(
                content_type=ContentType.QR_ONE_LINE,
                data=RawLabelData(primary_id="Y", qr_payload="https://example.com"),
            )
            for _ in range(3)
        ]
        result = await dispatch_batch(service=service, items=items)
        assert result == expected_job_ids

    @pytest.mark.asyncio
    async def test_half_cut_default_is_false(self) -> None:
        """half_cut defaults to False when not explicitly passed."""
        service = AsyncMock()
        service.submit_batch_job = AsyncMock(return_value=[uuid4()])
        items = [
            PrintRequest(
                content_type=ContentType.QR_ONLY,
                data=RawLabelData(qr_payload="https://example.com"),
            ),
        ]
        await dispatch_batch(service=service, items=items)
        _, kwargs = service.submit_batch_job.call_args
        assert kwargs["half_cut"] is False

    @pytest.mark.asyncio
    async def test_half_cut_forwarded_when_true(self) -> None:
        """half_cut=True wird an submit_batch_job weitergeleitet."""
        service = AsyncMock()
        service.submit_batch_job = AsyncMock(return_value=[uuid4()])
        items = [
            PrintRequest(
                content_type=ContentType.QR_ONLY,
                data=RawLabelData(qr_payload="https://example.com"),
            ),
        ]
        await dispatch_batch(service=service, items=items, half_cut=True)
        _, kwargs = service.submit_batch_job.call_args
        assert kwargs["half_cut"] is True


def _items(n: int) -> list[PrintRequest]:
    return [
        PrintRequest(
            content_type=ContentType.QR_ONLY,
            data=RawLabelData(qr_payload=f"https://example.com/{i}"),
        )
        for i in range(n)
    ]


class TestItemMeta:
    """P3 Task 10 (B42): per-item source facts reach ``submit_batch_job`` as a keyword."""

    @pytest.mark.asyncio
    async def test_item_meta_is_forwarded_without_a_queue(self) -> None:
        service = AsyncMock()
        service.submit_batch_job = AsyncMock(return_value=[uuid4(), uuid4()])
        meta = [
            BatchItemMeta("grocy", "grcy:p:1", "fresh"),
            BatchItemMeta("manual", None, "stored"),
        ]
        await dispatch_batch(service=service, items=_items(2), item_meta=meta)
        assert service.submit_batch_job.call_args.kwargs["item_meta"] == meta

    @pytest.mark.asyncio
    async def test_item_meta_is_forwarded_with_a_queue_slot(self) -> None:
        service = AsyncMock()
        service.submit_batch_job = AsyncMock(return_value=[uuid4()])
        queue = MagicMock()
        meta = [BatchItemMeta("grocy", "grcy:p:1", "snapshot")]
        await dispatch_batch(
            service=service, items=_items(1), queue=queue, printer_id=uuid4(), item_meta=meta
        )
        assert service.submit_batch_job.call_args.kwargs["item_meta"] == meta
        queue.release_run_slot.assert_called_once()

    @pytest.mark.asyncio
    async def test_a_public_batch_passes_no_item_meta_at_all(self) -> None:
        """The public route never names it: the call is the one it always was."""
        service = AsyncMock()
        service.submit_batch_job = AsyncMock(return_value=[uuid4()])
        await dispatch_batch(service=service, items=_items(1))
        assert "item_meta" not in service.submit_batch_job.call_args.kwargs

    @pytest.mark.asyncio
    async def test_item_meta_must_match_the_items(self) -> None:
        service = AsyncMock()
        with pytest.raises(ValueError, match="item_meta"):
            await dispatch_batch(
                service=service,
                items=_items(2),
                item_meta=[BatchItemMeta("manual", None, "stored")],
            )
        service.submit_batch_job.assert_not_called()


def test_batch_item_meta_carries_from_lookup_defaulting_to_false() -> None:
    assert BatchItemMeta("manual", None, "stored").from_lookup is False
    assert BatchItemMeta("spoolman", "12", "snapshot", from_lookup=True).from_lookup is True
