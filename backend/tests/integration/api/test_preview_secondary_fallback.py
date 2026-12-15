# SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
# SPDX-License-Identifier: AGPL-3.0-or-later

"""The preview of an item draws the third line the lookup answers, like the print (1.9.0 P4).

Before, the preview of ``qr_three_lines`` for an item took only the title and the primary id from
the lookup and the ``secondary`` line only from the request, so Snipe-IT (address, serial) and
Spoolman ("... g remaining") previews showed an empty third line the print then drew. A line the
client sends still wins. All names are invented.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, patch
from uuid import uuid4

import app.models  # noqa: F401
import bcrypt
import pytest
from app.models.api_key import ApiKey
from app.schemas.label_data import LabelData

_URL = "/api/v1/render/preview"
_FOUND = LabelData(
    source_app="snipeit",
    title="Laptop Nine",
    primary_id="A-1",
    qr_payload="https://snipe.example.invalid/hardware/42",
    secondary=("S/N: CANARY-SERIAL-77",),
)


async def _key() -> str:
    import app.db.engine as _engine_module

    plaintext = f"lh_pat_{uuid4().hex}"
    async with _engine_module.async_session() as s:
        s.add(
            ApiKey(
                name=f"preview-secondary-{uuid4().hex[:6]}",
                key_hash=bcrypt.hashpw(plaintext.encode(), bcrypt.gensalt(rounds=4)).decode(),
                key_prefix=plaintext[:16],
                scopes=["admin"],
                allowed_printer_ids=[],
                enabled=True,
                rate_limit_per_minute=600,
            )
        )
        await s.commit()
    return plaintext


def _body(**data: object) -> dict[str, object]:
    return {
        "content_type": "qr_three_lines",
        "tape_mm": 24,
        "data": data,
        "item": {"app": "snipeit", "id": "A-1"},
    }


async def _preview(client, key: str, **data: object) -> bytes:
    with patch("app.api.routes.print._lookup_service.lookup", new=AsyncMock(return_value=_FOUND)):
        resp = await client.post(_URL, json=_body(**data), headers={"X-Label-Hub-Key": key})
    assert resp.status_code == 200, resp.text
    return resp.content


@pytest.mark.asyncio
async def test_preview_takes_the_looked_up_third_line(api_client_with_seed) -> None:
    key = await _key()
    # Without the fallback this is a 422 (the third line is missing) for Snipe-IT too.
    from_lookup = await _preview(api_client_with_seed, key)
    explicit = await _preview(api_client_with_seed, key, secondary=["S/N: CANARY-SERIAL-77"])
    assert from_lookup == explicit


@pytest.mark.asyncio
async def test_a_client_third_line_wins_over_the_looked_up_one(api_client_with_seed) -> None:
    key = await _key()
    from_lookup = await _preview(api_client_with_seed, key)
    client_line = await _preview(api_client_with_seed, key, secondary=["Sent by the client"])
    assert client_line != from_lookup
