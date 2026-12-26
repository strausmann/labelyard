# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Tests for AppLookupService — Registry-based dispatch."""

from collections.abc import Generator

import pytest
from app.integrations.registry import IntegrationRegistry
from app.schemas.label_data import LabelData
from app.services.lookup_service import AppLookupService, UnknownAppError
from app.settings_store import SettingsStore


class _PluginLifecycle:
    """The lifecycle half of ``IntegrationPlugin``; these doubles are always ready and ignore it."""

    def bind(self, store: SettingsStore) -> None:
        pass

    async def reconfigure(self) -> None:
        pass

    def is_configured(self) -> bool:
        return True


class _StubPlugin(_PluginLifecycle):
    def __init__(self, name: str) -> None:
        self.name = name
        self.display_name = name.title()

    async def lookup(self, identifier: str) -> LabelData:
        return LabelData(
            title=f"stub-{self.name}",
            primary_id=identifier,
            qr_payload=f"https://example/{identifier}",
            source_app=self.name,
        )


@pytest.fixture(autouse=True)
def _populate_registry() -> Generator[None, None, None]:
    IntegrationRegistry._plugins.clear()
    IntegrationRegistry.register(_StubPlugin("snipeit"))
    IntegrationRegistry.register(_StubPlugin("spoolman"))
    IntegrationRegistry.register(_StubPlugin("grocy"))
    yield
    IntegrationRegistry._plugins.clear()


@pytest.mark.asyncio
async def test_lookup_dispatches_to_registered_plugin() -> None:
    svc = AppLookupService()
    result = await svc.lookup("snipeit", "ASSET-1")
    assert result.source_app == "snipeit"
    assert result.primary_id == "ASSET-1"


@pytest.mark.asyncio
async def test_lookup_routes_grocy() -> None:
    svc = AppLookupService()
    result = await svc.lookup("grocy", "42")
    assert result.source_app == "grocy"
    assert result.primary_id == "42"


@pytest.mark.asyncio
async def test_lookup_routes_spoolman() -> None:
    svc = AppLookupService()
    result = await svc.lookup("spoolman", "7")
    assert result.source_app == "spoolman"
    assert result.primary_id == "7"


@pytest.mark.asyncio
@pytest.mark.parametrize("app", ["snipeit", "spoolman", "grocy"])
async def test_a_number_typed_with_a_hash_is_looked_up_as_that_number(app: str) -> None:
    result = await AppLookupService().lookup(app, "#12")
    assert result.primary_id == "12"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("typed", "taken"),
    [("#7KQ4MZ", "7KQ4MZ"), (" #AT-0188 ", "AT-0188"), ("#loc:12", "loc:12")],
)
async def test_the_hash_before_an_id_that_is_no_number_is_taken_away_too(
    typed: str, taken: str
) -> None:
    result = await AppLookupService().lookup("grocy", typed)
    assert result.primary_id == taken


@pytest.mark.asyncio
@pytest.mark.parametrize("typed", ["AB#12", "##12", "# 12", "#", "0012", "loc:12"])
async def test_everything_else_is_looked_up_as_typed(typed: str) -> None:
    result = await AppLookupService().lookup("grocy", typed)
    assert result.primary_id == typed


@pytest.mark.asyncio
async def test_lookup_unknown_app_raises_unknownapperror() -> None:
    svc = AppLookupService()
    with pytest.raises(UnknownAppError, match="nope"):
        await svc.lookup("nope", "x")


@pytest.mark.asyncio
async def test_lookup_propagates_app_lookup_not_found_unchanged() -> None:
    """AppLookupNotFoundError from a plugin must propagate — the service does not swallow it."""
    from app.services.errors import AppLookupNotFoundError

    class _RaisingPlugin(_PluginLifecycle):
        name = "failing"
        display_name = "Failing"

        async def lookup(self, identifier: str) -> LabelData:
            raise AppLookupNotFoundError(f"Entity {identifier!r} not found")

    IntegrationRegistry.register(_RaisingPlugin())
    svc = AppLookupService()

    with pytest.raises(AppLookupNotFoundError, match="X"):
        await svc.lookup("failing", "X")


def test_available_apps_reflects_registry() -> None:
    assert AppLookupService().available_apps == ["grocy", "snipeit", "spoolman"]


def test_unknown_app_error_does_not_inherit_from_app_lookup_not_found() -> None:
    """UnknownAppError is a configuration mismatch, NOT an entity-not-found."""
    from app.services.errors import AppLookupNotFoundError

    assert not issubclass(UnknownAppError, AppLookupNotFoundError)


# ---------------------------------------------------------------------------
# Task 1.5.3 — LookupFailedError umbrella
# ---------------------------------------------------------------------------

from app.services.lookup_service import LookupFailedError  # noqa: E402


def test_unknown_app_is_lookup_failed() -> None:
    assert issubclass(UnknownAppError, LookupFailedError)


@pytest.mark.asyncio
async def test_plugin_runtime_exception_becomes_lookup_failed(monkeypatch) -> None:
    class _Boom:
        async def lookup(self, identifier: str):
            raise RuntimeError("upstream HTTP 503")

    # lookup_service imports IntegrationRegistry from app.integrations.registry,
    # so the monkeypatch target is the registry module (not app.integrations).
    monkeypatch.setattr(
        "app.integrations.registry.IntegrationRegistry.get",
        classmethod(lambda _cls, _name: _Boom()),
    )
    svc = AppLookupService()
    with pytest.raises(LookupFailedError, match=r"failed \(RuntimeError\)") as caught:
        await svc.lookup("snipeit", "123")
    # Only the exception class is reported; the upstream message text stays out of the answer.
    assert "503" not in str(caught.value)
    assert "upstream" not in str(caught.value)
