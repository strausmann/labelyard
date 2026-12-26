# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The admin routes refuse printer targets the hub must not contact (#353).

``app.state.ipp_transport_factory`` is left unset here, so the real client with its real
guard runs; every refused target is refused before a socket is opened.
"""

from __future__ import annotations

from typing import Any

import pytest

from tests.integration.api.test_admin_printers_ipp import (
    ADMIN,
    PROBE,
    Hub,
    _created,
    _db_printer,
    _error,
    _ipp_payload,
    _key,
    _tape_payload,
    hub,
)

__all__ = ["hub"]

CODE = "printer_target_forbidden"
FORBIDDEN_URIS = [
    "ipp://127.0.0.1/ipp/print",
    "ipp://[::1]/ipp/print",
    "http://localhost:631/ipp/print",
    "ipp://169.254.169.254/latest",
    "ipp://[::ffff:127.0.0.1]/p",
    "ipp://224.0.0.251/p",
    "ipp://0.0.0.0/p",
]


def _use_the_real_network(h: Hub) -> None:
    h.app._app.state.ipp_transport_factory = None


@pytest.mark.parametrize("uri", FORBIDDEN_URIS)
async def test_probe_refuses_the_target(hub: Hub, uri: str) -> None:
    _use_the_real_network(hub)
    resp = await hub.client.post(PROBE, json={"uri": uri}, headers=await _key(["admin"]))
    assert resp.status_code == 422, resp.text
    assert _error(resp)["error_code"] == CODE
    assert uri not in resp.text


async def test_an_ipp_printer_with_such_a_target_is_not_saved(hub: Hub) -> None:
    _use_the_real_network(hub)
    payload = _ipp_payload(connection={"uri": "ipp://127.0.0.1/ipp/print"})
    resp = await hub.client.post(ADMIN, json=payload, headers=await _key(["admin"]))
    assert resp.status_code == 422, resp.text
    assert _error(resp)["error_code"] == CODE
    assert await _db_printer("office-laser") is None


async def test_an_update_to_such_a_target_keeps_the_row(hub: Hub) -> None:
    headers = await _created(hub)
    _use_the_real_network(hub)
    resp = await hub.client.put(
        f"{ADMIN}/office-laser",
        json={"connection": {"uri": "ipp://169.254.1.1/ipp/print"}},
        headers=headers,
    )
    assert resp.status_code == 422, resp.text
    assert _error(resp)["error_code"] == CODE
    row = await _db_printer("office-laser")
    assert row is not None
    assert "169.254" not in str(row.connection)


@pytest.mark.parametrize(
    "host", ["169.254.10.20", "fe80::1", "224.0.0.251", "0.0.0.0", "::ffff:169.254.169.254"]
)
async def test_a_tape_printer_with_such_a_host_is_not_saved(hub: Hub, host: str) -> None:
    payload = _tape_payload(connection={"host": host, "port": 9100})
    resp = await hub.client.post(ADMIN, json=payload, headers=await _key(["admin"]))
    assert resp.status_code == 422, resp.text
    assert _error(resp)["error_code"] == CODE
    assert await _db_printer("workshop") is None


async def test_a_tape_host_name_that_resolves_to_such_an_address_is_refused(
    hub: Hub, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def resolver(host: str) -> list[str]:
        return ["fe80::1", "169.254.169.254"]

    monkeypatch.setattr("app.net_guard.system_resolver", resolver)
    payload = _tape_payload(connection={"host": "meta.example.invalid", "port": 9100})
    resp = await hub.client.post(ADMIN, json=payload, headers=await _key(["admin"]))
    assert resp.status_code == 422, resp.text
    assert _error(resp)["error_code"] == CODE


async def test_a_tape_host_name_with_one_usable_address_is_saved(
    hub: Hub, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def resolver(host: str) -> list[str]:
        return ["fe80::21b:a9ff:fe01:203", "192.0.2.10"]

    monkeypatch.setattr("app.net_guard.system_resolver", resolver)
    payload = _tape_payload(connection={"host": "printer.example.invalid", "port": 9100})
    resp = await hub.client.post(ADMIN, json=payload, headers=await _key(["admin"]))
    assert resp.status_code == 201, resp.text


@pytest.mark.parametrize(
    "host",
    [
        "192.168.1.40",
        # The USB bridge on the machine of a host-networked hub.
        "127.0.0.1",
        "localhost",
        # A container name that does not resolve yet: saving must not depend on DNS.
        "ptouch-bridge.example.invalid",
    ],
)
async def test_the_tape_setups_of_a_home_network_are_saved(hub: Hub, host: str) -> None:
    payload = _tape_payload(connection={"host": host, "port": 9100})
    resp = await hub.client.post(ADMIN, json=payload, headers=await _key(["admin"]))
    assert resp.status_code == 201, resp.text


async def test_a_tape_update_checks_only_a_changed_host(hub: Hub) -> None:
    headers = await _key(["admin"])
    created = await hub.client.post(ADMIN, json=_tape_payload(), headers=headers)
    assert created.status_code == 201, created.text
    connection: dict[str, Any] = {"host": "169.254.1.1", "port": 9100}
    resp = await hub.client.put(
        f"{ADMIN}/workshop", json={"connection": connection}, headers=headers
    )
    assert resp.status_code == 422, resp.text
    assert _error(resp)["error_code"] == CODE
    row = await _db_printer("workshop")
    assert row is not None
    assert row.connection["host"] == "192.0.2.10"
