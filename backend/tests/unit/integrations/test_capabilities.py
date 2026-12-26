# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The capability table is the one list of integrations; every other list is checked against it.

The canonical-id and person-key tests at the end pin the protocol contract on a fake plugin
(its shape, not any real behaviour); each plugin's own task adds the tests of its real
``canonical_id``/``details``.
"""

from __future__ import annotations

import re
from typing import get_args

import pytest
from app.api.routes import info as info_module
from app.api.routes.lookup import AppLiteral
from app.inbox.sources import RULE_SOURCES
from app.integrations.base import DetailsPlugin, RecognisingPlugin, SearchablePlugin
from app.integrations.capabilities import (
    CAPABILITIES,
    LOOKUP_APPS,
    Capabilities,
    capabilities_of,
)
from app.integrations.grocy.plugin import GrocyPlugin
from app.integrations.kept.plugin import KeptPlugin
from app.integrations.snipeit.plugin import SnipeITPlugin
from app.integrations.spoolman.plugin import SpoolmanPlugin
from app.schemas.info import InfoIntegration
from app.schemas.lookup import Fact, ItemDetails, LookupHit, LookupPage, LookupResult
from app.settings_store import registry as store_registry
from pydantic import BaseModel, ValidationError

_PLUGINS = {
    "snipeit": SnipeITPlugin,
    "grocy": GrocyPlugin,
    "spoolman": SpoolmanPlugin,
    "kept": KeptPlugin,
}


def test_table_is_in_registry_order() -> None:
    assert tuple(CAPABILITIES) == ("snipeit", "grocy", "spoolman", "kept", "paperless")
    assert capabilities_of("spoolman") is CAPABILITIES["spoolman"]
    with pytest.raises(KeyError):
        capabilities_of("nope")


def test_every_lookup_app_has_a_plugin_class_to_check() -> None:
    """A new lookup app must be added to ``_PLUGINS`` and so be checked."""
    assert set(_PLUGINS) == set(LOOKUP_APPS)


@pytest.mark.parametrize("name", list(_PLUGINS))
def test_flags_match_plugin_protocols(name: str) -> None:
    plugin = _PLUGINS[name]()
    assert CAPABILITIES[name].search == isinstance(plugin, SearchablePlugin)
    # ``details`` is what the API serves (``GET /lookup/{app}/{id}/details``), not what the
    # plugin could do (Grocy and Spoolman joined with P4 Task 9, so every lookup app serves it).
    served_details = {"snipeit", "kept", "grocy", "spoolman"}
    assert CAPABILITIES[name].details == (
        isinstance(plugin, DetailsPlugin) and name in served_details
    )
    assert CAPABILITIES[name].lookup is True


def _literal_args(model: type[BaseModel], field: str) -> tuple[str, ...]:
    return get_args(model.model_fields[field].annotation)


@pytest.mark.parametrize(
    ("label", "actual", "expected"),
    [
        ("lookup route AppLiteral", get_args(AppLiteral), LOOKUP_APPS),
        ("LookupResult.app", _literal_args(LookupResult, "app"), LOOKUP_APPS),
        ("LookupPage.app", _literal_args(LookupPage, "app"), LOOKUP_APPS),
        ("info.INTEGRATIONS", info_module.INTEGRATIONS, tuple(CAPABILITIES)),
        ("settings_store.registry.INTEGRATIONS", store_registry.INTEGRATIONS, tuple(CAPABILITIES)),
        ("InfoIntegration.name", _literal_args(InfoIntegration, "name"), tuple(CAPABILITIES)),
    ],
)
def test_hardcoded_app_lists_agree_with_capabilities(
    label: str, actual: tuple[str, ...], expected: tuple[str, ...]
) -> None:
    assert actual == expected, f"{label} drifted from the capability table"


def test_rule_sources_are_lookup_apps() -> None:
    assert set(RULE_SOURCES) <= set(LOOKUP_APPS), "RULE_SOURCES names a non-lookup app"


def test_label_defaults_apps_come_from_the_table() -> None:
    from app.integrations.capabilities import LABEL_DEFAULTS_APPS

    assert {n for n, c in CAPABILITIES.items() if c.label_defaults} == LABEL_DEFAULTS_APPS
    assert {"kept"} == LABEL_DEFAULTS_APPS


def test_paperless_is_asn_only() -> None:
    assert CAPABILITIES["paperless"] == Capabilities(
        lookup=False, search=False, details=False, asn=True, label_defaults=False
    )
    assert "paperless" not in LOOKUP_APPS


# -- contract additions --------------------------------------------------------------------


def test_lookup_hit_defaults_keep_spool_rows_valid() -> None:
    hit = LookupHit(id="12", name="Spool", remaining_g=300, colors=["FF0000"])
    assert hit.facts == []
    assert hit.image is False
    assert hit.kind is None


def test_fact_and_item_details_shape() -> None:
    fact = Fact(key="status", label="Status", value=None, kind="badge")
    assert fact.person is False and fact.currency is None
    details = ItemDetails(title="T", kind="asset", fields=[fact], image=False, restricted=[])
    assert details.fields[0].key == "status"
    with pytest.raises(ValidationError):
        Fact(key="k", label="l", value="v", kind="bogus")  # type: ignore[arg-type]


class _FakeSnipe:
    """Mimics the Snipe-IT identifier forms: assets are bare ids, locations stay `loc:N`."""

    person_fact_keys = frozenset({"assigned_to"})

    _ASSET = re.compile(r"^#?(\d+)$")
    _LOC = re.compile(r"^loc:(\d+)$")

    def canonical_id(self, identifier: str) -> str | None:
        text = identifier.strip()
        if m := self._ASSET.match(text):
            return m.group(1)
        if m := self._LOC.match(text):
            return f"loc:{m.group(1)}"
        return None

    def recognises(self, identifier: str) -> bool:
        return self.canonical_id(identifier) is not None

    async def details(self, identifier: str) -> ItemDetails:
        return ItemDetails(title=identifier, kind="asset", image=False)


def test_canonical_id_forms() -> None:
    plugin = _FakeSnipe()
    assert isinstance(plugin, RecognisingPlugin)
    assert plugin.canonical_id("#12") == "12"
    assert plugin.canonical_id("12") == "12"
    assert plugin.recognises("#12") is True
    assert plugin.recognises("zzz zzz") is False
    assert plugin.canonical_id("zzz zzz") is None


def test_location_stays_kind_qualified() -> None:
    plugin = _FakeSnipe()
    assert plugin.canonical_id("loc:12") == "loc:12"
    assert plugin.canonical_id("loc:12") != plugin.canonical_id("12")


def test_details_plugin_declares_person_fact_keys() -> None:
    plugin = _FakeSnipe()
    assert isinstance(plugin, DetailsPlugin)
    assert plugin.person_fact_keys == frozenset({"assigned_to"})

    class _NoPerson:
        person_fact_keys: frozenset[str] = frozenset()

        async def details(self, identifier: str) -> ItemDetails:
            return ItemDetails(title="x", kind="x", image=False)

    assert isinstance(_NoPerson(), DetailsPlugin)
    assert _NoPerson().person_fact_keys == frozenset()

    # Without the declaration a plugin is not a DetailsPlugin.
    class _Missing:
        async def details(self, identifier: str) -> ItemDetails:
            return ItemDetails(title="x", kind="x", image=False)

    assert not isinstance(_Missing(), DetailsPlugin)
