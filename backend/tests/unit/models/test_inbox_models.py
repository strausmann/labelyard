# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Shape of the inbox tables and ``Job.data_source`` (P3 spec 6.1, 6.3, 6.5, 6.6)."""

from __future__ import annotations

from app.models import Job
from app.models.inbox import InboxIdempotency, InboxImage, InboxItem, InboxState
from sqlalchemy import JSON, LargeBinary

from tests.helpers.tables import table_of


def _index_columns(model: type) -> set[tuple[str, ...]]:
    return {tuple(c.name for c in idx.columns) for idx in table_of(model).indexes}


def test_inbox_item_columns_and_indexes() -> None:
    cols = table_of(InboxItem).columns
    for name in (
        "id", "kind", "source_app", "item_ref", "refreshable", "layout", "snapshot", "snapshot_at",
        "snapshot_complete", "snapshot_hash", "image_id", "medium_key", "copies", "cut", "version",
        "origin", "origin_detail", "origin_rule_id", "intended_printer_id", "claim_id",
        "claimed_until", "created_at", "updated_at", "expires_at", "expiry_warned_at",
    ):  # fmt: skip
        assert name in cols, name
    assert isinstance(cols["layout"].type, JSON)
    assert isinstance(cols["snapshot"].type, JSON)
    assert cols["layout"].nullable and cols["snapshot"].nullable
    indexed = _index_columns(InboxItem)
    assert ("created_at",) in indexed
    assert ("expires_at",) in indexed
    assert ("source_app", "item_ref") in indexed


def test_inbox_image_columns_and_cascade() -> None:
    cols = table_of(InboxImage).columns
    for name in ("id", "item_id", "data", "mime", "width_px", "height_px", "sha256", "size_bytes"):
        assert name in cols, name
    assert isinstance(cols["data"].type, LargeBinary)
    (fk,) = cols["item_id"].foreign_keys
    assert fk.column.table.name == "inbox_items"
    assert fk.ondelete == "CASCADE"


def test_inbox_idempotency_columns() -> None:
    cols = table_of(InboxIdempotency).columns
    for name in (
        "id", "scope_key", "request_hash", "item_id", "outcome", "job_ids", "created_at",
        "settled_at", "final_state",
    ):  # fmt: skip
        assert name in cols, name
    assert cols["scope_key"].unique
    assert cols["settled_at"].nullable and cols["final_state"].nullable
    assert cols["item_id"].nullable and cols["job_ids"].nullable


def test_inbox_state_is_one_row() -> None:
    assert {c.name for c in table_of(InboxState).columns} == {"id", "revision"}
    checks = {str(c.sqltext) for c in table_of(InboxState).constraints if hasattr(c, "sqltext")}
    assert any("id = 1" in c for c in checks)


def test_job_data_source_is_nullable_and_checked() -> None:
    col = table_of(Job).columns["data_source"]
    assert col.nullable
    sql = [str(c.sqltext) for c in table_of(Job).constraints if hasattr(c, "sqltext")]
    assert any("data_source" in s and "snapshot_fallback" in s for s in sql)
