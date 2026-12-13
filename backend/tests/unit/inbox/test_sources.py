# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Rule sources: the Grocy source and its property extraction (P3 spec 7.1, 7.4)."""

from __future__ import annotations

from app.inbox.layouts import LAYOUT_KINDS
from app.inbox.sources import RULE_SOURCES
from app.settings_store.registry import GROCY_LABEL_CONTENT_TYPES, GROCY_LABEL_TYPES

_GROCY = RULE_SOURCES["grocy"]


def test_grocy_extracts_type_name_entity_id() -> None:
    assert _GROCY.extract_properties({"grocycode": "grcy:p:12", "product": "Milk"}) == {
        "label_type": "product",
        "name": "Milk",
        "entity_id": 12,
    }
    assert _GROCY.extract_properties(
        {"grocycode": "grcy:p:12:63a1b2c3d4e5f", "product": "Milk", "due_date": "DD: x"}
    ) == {"label_type": "stock_entry", "name": "Milk", "entity_id": 12}
    assert _GROCY.extract_properties({"grocycode": "grcy:c:3", "chore": "Vacuum"}) == {
        "label_type": "chore",
        "name": "Vacuum",
        "entity_id": 3,
    }
    # the name comes from the field of the code's type, not from another type's field
    assert "name" not in _GROCY.extract_properties({"grocycode": "grcy:b:4", "product": "Milk"})


def test_grocy_unreadable_code_is_product_and_missing_name_is_unset() -> None:
    for document in (
        {"grocycode": "nonsense", "product": "Milk"},
        {"grocycode": 5, "product": "Milk"},
        {"product": "Milk"},
    ):
        assert _GROCY.extract_properties(document) == {"label_type": "product", "name": "Milk"}
    assert _GROCY.extract_properties({"grocycode": "grcy:r:5"}) == {
        "label_type": "recipe",
        "entity_id": 5,
    }
    assert _GROCY.extract_properties({"grocycode": "grcy:r:5", "recipe": "  "}) == {
        "label_type": "recipe",
        "entity_id": 5,
    }
    assert _GROCY.extract_properties("not a mapping") == {"label_type": "product"}
    assert _GROCY.extract_properties({"grocycode": "grcy:p:1", "product": ["x"]}) == {
        "label_type": "product",
        "entity_id": 1,
    }


def test_source_properties_and_layouts_are_declared() -> None:
    assert _GROCY.key == "grocy"
    props = {p.name: p for p in _GROCY.properties}
    assert set(props) == {"label_type", "name", "entity_id"}
    assert props["label_type"].type == "enum"
    assert props["label_type"].choices == GROCY_LABEL_TYPES
    assert props["name"].type == "text"
    assert props["entity_id"].type == "number"
    assert _GROCY.content_types == GROCY_LABEL_CONTENT_TYPES
    assert set(LAYOUT_KINDS) >= {"content_type"}
    assert _GROCY.presets == ()
    assert _GROCY.display_name
