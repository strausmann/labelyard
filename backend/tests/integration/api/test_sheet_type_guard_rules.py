# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""A sheet type named by a rule decision or an integration default cannot be deleted or archived.

The deprecated Grocy settings alone would leave the guard blind to the rule set (P3 plan review
I1, Task 14).
"""

from __future__ import annotations

import pytest
from app.models.rules import IntegrationPrintDefault, PrintRule

from tests.integration.api.rules_support import LAYOUT
from tests.integration.api.test_sheet_types_api import _create, _err, _factory, _insert_key

pytestmark = pytest.mark.asyncio

KEY = "acme-t1"


@pytest.fixture
async def admin() -> dict[str, str]:
    return {"X-Label-Hub-Key": await _insert_key(["admin"])}


async def _rule_naming(key: str, *, enabled: bool = True, integration: str = "grocy") -> None:
    async with _factory()() as s:
        s.add(
            PrintRule(
                integration=integration,
                position=0,
                enabled=enabled,
                conditions=[{"property": "label_type", "op": "is", "value": "chore"}],
                outcome={
                    "kind": "print",
                    "decisions": [{"target": "print_now", "printer": "page-a", "sheet_type": key}],
                },
            )
        )
        await s.commit()


async def _default_naming(key: str) -> None:
    async with _factory()() as s:
        s.add(
            IntegrationPrintDefault(
                integration="grocy",
                decision={
                    "target": "print_now",
                    "printer": "page-a",
                    "sheet_type": key,
                    "layout": LAYOUT,
                },
            )
        )
        await s.commit()


async def test_type_used_only_by_a_rule_cannot_be_deleted_or_archived(
    api_client_with_seed, admin
) -> None:
    await _create(api_client_with_seed, admin)
    await _rule_naming(KEY, enabled=False)  # a disabled rule still names it
    deleted = await api_client_with_seed.delete(f"/api/v1/sheet-types/{KEY}", headers=admin)
    assert deleted.status_code == 409, deleted.text
    assert _err(deleted)["error_detail"] == {
        "reason": "type_in_settings",
        "setting": "print_rules.grocy",
    }
    archived = await api_client_with_seed.post(f"/api/v1/sheet-types/{KEY}/archive", headers=admin)
    assert archived.status_code == 409, archived.text
    assert _err(archived)["error_detail"]["reason"] == "type_in_settings"
    shown = await api_client_with_seed.get(f"/api/v1/sheet-types/{KEY}", headers=admin)
    assert shown.status_code == 200 and shown.json()["archived_at"] is None


async def test_type_used_by_an_integration_default_cannot_be_deleted(
    api_client_with_seed, admin
) -> None:
    await _create(api_client_with_seed, admin)
    await _default_naming(KEY)
    deleted = await api_client_with_seed.delete(f"/api/v1/sheet-types/{KEY}", headers=admin)
    assert deleted.status_code == 409, deleted.text
    assert _err(deleted)["error_detail"] == {
        "reason": "type_in_settings",
        "setting": "integration_print_defaults.grocy",
    }
    archived = await api_client_with_seed.post(f"/api/v1/sheet-types/{KEY}/archive", headers=admin)
    assert archived.status_code == 409, archived.text


async def test_delete_unused_names_a_type_used_only_by_a_rule(api_client_with_seed, admin) -> None:
    await _create(api_client_with_seed, admin)
    await _rule_naming(KEY)
    resp = await api_client_with_seed.post(
        "/api/v1/sheet-types/delete-unused", json={"keys": [KEY]}, headers=admin
    )
    assert resp.status_code == 409, resp.text
    assert _err(resp)["error_detail"] == {
        "reason": "type_in_settings",
        "setting": "print_rules.grocy",
        "key": KEY,
    }


async def test_an_unrelated_type_is_still_deleted_and_archived(api_client_with_seed, admin) -> None:
    await _create(api_client_with_seed, admin)
    await _rule_naming("some-other-type")
    archived = await api_client_with_seed.post(f"/api/v1/sheet-types/{KEY}/archive", headers=admin)
    assert archived.status_code == 200, archived.text
    deleted = await api_client_with_seed.delete(f"/api/v1/sheet-types/{KEY}", headers=admin)
    assert deleted.status_code == 204, deleted.text
